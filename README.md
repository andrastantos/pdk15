# pdk_15: a 1.5 µm estimation kit (vsclib + MOSIS T6BF / AMI ABN)

A standard-cell Liberty library for an AMI ABN-class 1.5 µm n-well CMOS process (λ = 0.8 µm, 1.6 µm drawn gate,
5 V), assembled from public pieces to estimate area and timing of Brew cores at that node with the Yosys/OpenSTA
flow in `../scratch-asic/`. **Estimates only**: no foundry stands behind this, and the transistor models are
explicitly not for design work (see below).

## Layout

| Path | Contents |
|---|---|
| `dl/pharosc/` | pharosc 8.5 (vsclib and related libraries), from https://vlsitechnology.org/pharosc-8.5.tar.gz, unpacked; untouched |
| `dl/abn/` | MOSIS wafer acceptance report for run T6BF (AMIS SCN15), from https://users.wpi.edu/~mcneill/handouts/16umparameters.pdf, and its `pdftotext -layout` text |
| `dl/ngspice/` | ngspice 45.2 source (git tag `ngspice-45.2`); unused: the system's ngspice 45.2 (`/usr/bin/ngspice`, distribution package) is used instead |
| `models/` | `t6bf_bsim3.lib` (BSIM3v3.1, ngspice level 49) and `t6bf_level3.lib` (LEVEL 3), devices `n` and `p`; made by `scripts/make_models.py` |
| `cells/spice/` | 287 vsclib cells' transistor netlists scaled to λ = 0.8 µm; `cells/cells.txt` lists cell, ports, transistor count; made by `scripts/make_netlists.py` |
| `cells/custom/` | pdk_15's own cells: `custom.lib` (functions, pins, arcs and area in tracks, in vsclib013.lib's form) and hand-written netlists `<cell>.spi` (copied into `cells/spice/` and `cells.txt` by `make_netlists.py`) |
| `cells/magic/` | their layouts (Magic, pharosc's `magic/etc/pharosc.tech`, vsclib's rules): checked with DRC and extraction |
| `lib/` | `vsclib_abn15.lib` (282 cells incl. the custom one, units ns / pF / V / µm²) and `vsclib_abn15.excluded.txt` (cells left out, with the reason) |
| `scripts/` | `make_models.py`, `make_netlists.py`, `liberty.py` (a small Liberty reader), `characterize.py`, `make_liberty.py`, `synth15.sh` |
| `work/` | characterization runs: `work/<cell>/` (decks, logs, `result.json`), `work/characterize.log`, `work/check/` (model checks) |
| `results/` | synthesis of Espresso (`espresso/`) and Bica v2 (`bica-v2/`): `area.txt`, `netlist.v`, `sta-<wire load>.log` |

Git: this directory is a repository (since 2026-12-01); `BUILDING.md` gives the tools, downloads and build steps. `dl/` (third-party downloads), `work*/` (characterization
runs) and synthesis netlists and Yosys logs are not tracked (`.gitignore`); restore `dl/` from the URLs above before
rerunning `make_models.py`, `make_netlists.py` or `characterize.py`.

## Sources and licences

- **vsclib** (Graham Petley, pharosc 8.5, 2008): LGPL 2.1 (`dl/pharosc/pharosc-8.5/licence.txt`). A lambda-based
  library, 72λ tall, 8λ track pitch. The netlists used here are the schematic ones
  (`xcircuit/subckt/vsclib`, drawn at the 2 µm Mead–Conway rules, λ = 1 µm, L = 2λ): transistor sizes from the
  schematic, diffusion area and perimeter estimated from 5λ source/drain regions, no extracted wiring capacitance.
  Cell area = tracks × 8λ × 72λ = tracks × 368.64 µm² at λ = 0.8 µm (the abutment boxes in
  `alliance/cif/vsclib200` agree with the track counts in `synopsys/vsclib013.lib`).
- **T6BF models**: MOSIS lot-average measurements, January 2007, process SCN15 on AMIS (the MOSIS 1.5 µm "ABN"
  process: SCN rules with λ = 0.8 µm, XL = 0). The report states: *"T6BF SPICE LEVEL3 parameters are available for
  classroom instructional purposes but not for actual IC design work."* The report also gives a 31-stage ring
  oscillator at 5 V of 37.70 MHz (428 ps per stage), inverter thresholds, and layer capacitances (M1 to substrate
  21 aF/µm² + 31 aF/µm fringe, M2 13 aF/µm² + 27 aF/µm), used to check the models and build the wire-load model.

## Model checks (`work/check/`)

- 31-stage ring oscillator of `iv1v0x1` at 5 V, no wiring: 264 ps per stage with BSIM3 (272 before the nrd/nrs fix), 295 ps with LEVEL 3; the
  report measured 428 ps on its (unknown) test structure, which about 43 fF of wiring per stage would explain. The
  transistor model is in the right range, not optimistic.
- Inverter threshold, Wp/Wn = 2: 2.32 V with BSIM3, 2.19 V with LEVEL 3; the report: 2.31 V. The library uses BSIM3.

## Characterization (`scripts/characterize.py`, then `scripts/make_liberty.py`)

- Cell functions, pins and arcs come from vsclib's own `synopsys/vsclib013.lib`; only the numbers are measured.
- Every combinational cell is first checked functionally (DC operating point of every input combination against its
  Liberty function). Six schematic netlists are wrong and are left out: `ha2v0x2` (an internal node named `vss`),
  `or2v7x2`, `xnr2v8x05`, `xor2v8x05/x1/x2` (other drive strengths of OR2/XOR2/XNOR2 remain).
- Latches `lant1v0x05`, `lant1v0x1` (added 2026-11-29): transparent while `e` is high, 14 transistors, 10 tracks
  (3,686 µm², against 6,636 µm² for the flip-flop). vsclib013.lib's arcs for them are unusable (`d` -> `z` typed
  `rising_edge`), so they are measured and written as a positive-transparent latch: `latch (IQ, IQN)` with
  `enable : "e"`, `data_in : "d"`; `d` -> `z` combinational positive unate (while `e` is high), `e` -> `z`
  `rising_edge`, setup and hold of `d` on the falling edge of `e` (bisection; setup needs only the new value to be
  held). Typical: `e` -> `z` 1.4-2.1 ns, `d` -> `z` 1.6-2.0 ns, setup 1.15-1.39 ns, hold -1.14 to -1.39 ns (the
  closing point is ~1.3 ns before `e`'s 50% point), `e` 38 fF, `d` 23 fF. Yosys's `dfflibmap` maps `$_DLATCH_P_`
  onto them and OpenSTA times through them (its `report_clock_min_period` ignores latch paths: read the path
  reports). Both corners have them.
- **Custom cell `ivt1v0x05`** (2026-12-01): a tri-state inverter with complementary enables, z = a' while `e` = 1
  and `en` = 0, high impedance otherwise (`three_state : "e' + en"`), for bus-style multiplexers. 4 transistors
  (series stacks vdd-[a]-[en]-z and vss-[a]-[e]-z, mxi2v0x05's sizes: p 16λ, n 7λ, L 2λ), **4 tracks (32 × 72λ,
  1,474.56 µm²)**, the footprint of `nd2v0x05`. Layout `cells/magic/ivt1v0x05.mag`, drawn after `mxi2v0x05`'s split
  poly column (`en` on the p transistor, `e` on the n transistor of one column); DRC clean under vsclib's rules
  (style `pharosc200(1um-vsclib)`; run `drc check` with the cell selected: unselected, Magic checks nothing, which a
  planted violation confirmed), extraction gives the netlist's four transistors; no well or substrate taps (as in
  several vsclib cells: a row needs taps elsewhere). Characterized by `characterize_tristate` (`a` -> `z` while
  enabled; enable arcs from `e`/`en` switching together, the output starting at the opposite value as a bus holds
  it; disable arcs against a 10 kΩ pull to the other rail, until z has left its driven level by 10% of VDD, i.e. when
  the cell lets go: zero output transitions. A first version measured the pull's RC to 20% through 100 kΩ, which
  STA then timed as the bus's arrival, 13.6 ns into a register-file bus). Tables span drive 1's loads (to 0.8 pF,
  `DRIVE_OVERRIDE`), and the output pin has a capacitance, 24.5 fF (25.0 slow): the drains a disabled cell puts on
  the bus, which STA then counts for every other driver on the net. Typical, input slew 1.2 ns, 50 fF: `a` -> `z`
  0.92 / 0.83 ns (rise / fall), enable 0.72 / 0.60 ns; into 0.8 pF, enable 5.0 / 4.6 ns typical, 7.0 / 5.9 slow;
  disable 0-1.6 ns. Inputs `a` 32.7 fF, `e` 8.5 fF (measured with `a` = 1, so its channel forms), `en` 22.0 fF. A
  15-driver bus (one enabled, 86 fF of wire, an `iv1v0x1` receiver), data to receiver output 3.8 / 3.5 ns typical,
  5.1 / 4.9 ns slow; select to receiver output 3.7 ns typical, 4.2 ns slow. Yosys (slang) accepts several cells
  driving one net (a "multiple conflicting drivers" warning) and OpenSTA times through both arc kinds. Tried on
  Ristretto's register file and fetch window and reverted (Ristretto is the core named Espresso since 2026-12-09; the
  code is anachron `rtl/espresso/doc/experiments/tristate-muxes.diff.txt`, `TriBus`).
- 5 V, 27 °C; delays 50%–50%; transitions 10%–90% (declared in the file); 7 input transitions
  (0.1–10 ns) × 7 loads (5 fF–0.8 pF times the drive strength from the cell name). Non-unate arcs: both
  sensitizations, the slower kept; duplicate conditional arcs merged (worst case).
- Input capacitance from the charge drawn over a transition. Flip-flop `dfnt1v0x2`: clock-to-output tables; setup
  and hold as single values, by bisection with a 10% clock-to-output push-out criterion (setup 0.87 / 0.74 ns,
  hold −0.73 / −0.64 ns for data rising / falling; clock-to-output about 2.1 ns).
- Area: tracks × 368.64 µm². Wire-load models `small` / `medium` (default) / `large`: 0.1 fF/µm (T6BF metal 1/2 at
  minimum width) over a net length of 1.5 / 2.5 / 4 cell heights (57.6 µm) for fanout 1, linear in fanout:
  **an assumption**, not measured.
- Transistors have `nrd`/`nrs` (`scripts/make_netlists.py`): the diffusion squares from the gate to the contact, 2λ
  over the width. The models' RSH (52 / 76 Ω per square, n / p) applies to them; until 2026-12-04 the netlists had
  none, and ngspice's BSIM3 then takes one square each, about 100 Ω in series with every transistor whatever its
  width: a 400 µm NMOS carried 19.5 mA instead of 78 mA at Vgs = 5 V, Vds = 2.5 V. Small devices were barely
  affected (x1 cells 2-4% faster now), the strong cells a lot (x8/x12 buffers, AND2s and NAND2s 20-28% faster into
  their largest loads). The ring oscillator went from 272 to 264 ps per stage.
- No power or leakage data. Rerun: `scripts/characterize.py -j 16` (about 30 min; `characterize.py CELL...` for
  some cells), then `scripts/make_liberty.py`.

## Slow corner (`lib/vsclib_abn15_ss.lib`)

`CORNER=ss scripts/characterize.py` then `CORNER=ss scripts/make_liberty.py` (results in `work-ss/`): 4.5 V, 85 °C with
the same models (the T6BF report has no process-corner models, so only supply and temperature are slow; a derived
corner, not a foundry one). 280 cells (also excluded: `xor2v1x05`, `xor2v1x1`, which fail at 4.5 V / 85 °C). Gates
are 1.24-1.41× slower than typical (10th to 90th percentile of the arcs' middle table entries, median 1.31; with
nrd/nrs, 2026-12-04), the flip-flop's clock-to-output 1.35×. Synthesize against it with
`LIB=$PWD/lib/vsclib_abn15_ss.lib scripts/synth15.sh ...`.

## Synthesis (`scripts/synth15.sh DESIGN_SV TOP OUTDIR [PERIOD_NS] [ABC_TARGET_NS]`)

Yosys (slang front end, flattened; the library is read first with `read_liberty -lib`, so a design may instantiate its cells directly: they stay as black boxes that ABC leaves alone, and slang predefines `SYNTHESIS` to select them), `async2sync` on the cells with asynchronous resets only (the only flip-flop has
no reset: resets become logic in front of it; on latches the pass would make combinational loops of them),
`dfflegalize` to `$_DFF_P_` and `$_DLATCH_P_` (latches map onto `lant1`), `dfflegalize` / `dfflibmap`, ABC with buffering and sizing (delay cells `dly*` not used), OpenSTA with no wire
load and each wire-load model, clock only (register-to-register; no I/O constraints) plus `EXTRA_SDC` (a file of further constraints) if set. With
latches, OpenSTA's minimum-period report ignores the paths through them: read the slack at the clock period. Also:
hold with propagated clocks (`sta-hold-none.log`, `sta-hold-large.log`: the clock's own path delays count, which the
ideal-clock runs don't), and for designs with latches `latch-enables.txt` from `scripts/check_latch_enables.py`
(every latch enable traced back gate by gate must be held closed by the clock in one phase, each gate having an input
pinned by the clock at its controlling value; it rejects an XOR-gated and an ungated enable in a negative test; its
third argument names the clock net, or several comma-separated for a design with gated clocks, run that way by
the Espresso core's own `synth15.sh`, anachron `rtl/espresso/scripts`). `CTS=1` adds clock trees after synthesis (`scripts/clock_tree.py`, since 2026-12-04;
Yosys builds none, and a gate driving hundreds of clock pins has tens of ns of delay into them): every net driving
more than `CTS_FANOUT` (default 16) clock pins (flip-flop clocks, latch enables, from the Liberty file) and the nets
named in `CTS_NETS` (a net, or `INSTANCE/PIN`: a clock that drives only gates) get a balanced buffer tree, at most
`CTS_FANOUT` loads per buffer, every sink the same number of buffers from the root (no structural skew under a
wire-load model); each buffer is the smallest `bf1v0x*` whose maximum load is four times its load under the large wire
load; sinks are grouped by the name of the net each drives (the design's hierarchy, standing in for placement).
`netlist.v` then has the trees (`netlist-pre-cts.v` without), `area.txt` counts the buffers, `cts.txt` lists the
trees. Time such a netlist with propagated clocks. The design sources are the
cleaned `design.sv` files of `../scratch-asic/` (`espresso/`, `bica-v2-8x16/`).

Results (2026-12-04, library with nrd/nrs, 100 ns clock, ABC target 30 ns, about 4 minutes per core):

| | Espresso | Bica v2 (8 × 16 B cache) |
|---|---|---|
| Cell area | 56.1 mm² | 75.5 mm² (+34%) |
| flip-flops | 19.6 mm² (2,947) | 28.4 mm² (4,282) |
| min period, no wire load | 45.7 ns (21.9 MHz) | 47.8 ns (20.9 MHz) |
| small / medium / large | 49.9 / 52.6 / 56.8 ns | 52.0 / 54.8 / 59.1 ns |
| cells | 22,386 | 29,327 |
| transistors | 179,710 | 243,519 (+36%) |
| in flip-flops | 70,728 (39%; 24 per flip-flop) | 102,768 (42%) |

With the library before the nrd/nrs fix (2026-11-28; the same flow reproduces it exactly): Espresso 55.1 mm²,
178,649 transistors, 49.3 / 53.4 / 56.6 / 61.9 ns; Bica v2 74.4 mm², 243,291 transistors, 50.2 / 55.4 / 59.5 /
65.7 ns. The fix makes the netlists 7-9% faster and 1.5-2% larger: ABC has no delay target in this flow (see above),
so with stronger cells cheaper per ns it upsizes more (Espresso: fewer x05 gates, more x1-x4).

Transistor counts are each cell's netlist count (`cells/cells.txt`) times its instances in `area.txt`: standard-cell
counts, so storage is all 24-transistor flip-flops (register file, instruction queue, Bica's line data) and resets
are logic in front of them; with RAM or latch arrays for the storage the counts would be lower (a rough guess:
Espresso 110k-130k). Against sky130 (same sources): area about 340× (0.162 → 55.1 mm²), period about 8× (7.2 → 56.6 ns). The worst path
ends at a falling-edge flip-flop (DDR half-cycle capture). Caveats: schematic cell netlists (no wiring inside the
cells), assumed wire loads, one flip-flop size without reset, no placement or routing (with 2 metals the core will
be much larger than the cell area, perhaps 2×), typical corner only.

## Pad delays (`scripts/pad_delays.py`)

The library has no pad cells. `scripts/pad_delays.py [--fn UM] [--config worst|light] [--corner tt|ss]` estimates the
pad and board delays of a DRAM interface by simulating plausible pads with the same models: an output pad (four
tapered inverters, final stage n FN / p 2·FN µm, default 400, a 24 mA-class driver; 2 pF of pad and ESD, 8 nH of
package, 10 nH of board trace) into the DRAM inputs' load, and an input pad (ESD, a receiver). Delays are to the
DRAM pin crossing its TTL thresholds (0.8 / 2.4 V), earliest and latest, per signal group (CAS, RAS, address, write
data, `n_nren` for the board's row latch); it flags ringing (a second threshold crossing). Loads for two banks of
16 × 1-bit or of 4 × 4-bit 256-kbit DRAMs; `n_nren` 25 pF in both. Output: per corner a
line of Tcl assignments for the Espresso core's `scripts/espresso_io.sdc` (`scripts/dram_margins.sh` there runs both).
Worst configuration, 400 µm, slow corner: CAS (143 pF) falling 8.7-13.8 ns, address (180 pF) 6.5-16.5 ns, write data
(34 pF) 4.0-6.0 ns, input 1.4 ns; a 100 µm driver doesn't reach 2.4 V on the address within half a cycle.

## Place and route: not yet (assessed 2026-11-29, deferred)

The kit has timing (Liberty) but no physical views. What exists and what is missing:

- Cell layouts exist in pharosc (`magic/cells/vsclib`: 336 Magic cells in lambda units, tech `scmos`; also CIF/GDS at
  2 µm). Magic (installed: Ubuntu package `magic`, 8.3.105) could scale them to λ = 0.8 µm and write GDS and cell
  LEF. Use pharosc's own technology file (`magic -dnull -noconsole -T .../magic/etc/pharosc.tech`): its layer names
  (`alu1`, `ndifct0`, ...) are unknown to Magic's `scmos`, which loads the cells with warnings and then checks
  nothing. Checked 2026-12-01: `mxi2v0x05` loads, DRC finds 0 errors, extraction gives its 10 transistors, abutment
  box 56 × 72λ (7 tracks, as in the library).
- Missing: a technology LEF (layers, pitches, vias, spacings from the MOSIS SCMOS rules at λ = 0.8 µm, written by
  hand), an RC file for extraction (capacitances and sheet resistances are in the T6BF report), tie cells, fill cells,
  I/O pads, DRC/LVS (Magic's SCMOS rules, netgen).
- **The real obstacle is routing**: the cells use metal 1 (`alu0` = tight metal 1, `alu1` = metal 1, in
  `magic/etc/pharosc.tech`) for their wiring and pins, and ABN has two metals, so only metal 2 is free above the
  cells. OpenROAD routes over the cells with several layers; with one free layer a ~21k-cell core would most likely
  fail on congestion. ABN-era designs used routing channels between rows, which OpenROAD doesn't do.
- Options, all after the LEF/GDS conversion: (1) placement-level estimates in OpenROAD (placement, global-routing
  congestion, estimated parasitics instead of the assumed wire loads); (2) a what-if 3-metal process (same cells and
  transistors) that OpenROAD can route to completion, for realistic core area and post-route timing; (3) a
  channel-routing flow such as Alliance's (vsclib's home tool chain; its 2-metal support unchecked). Suggested order:
  conversion, then (1), then (2) or (3) depending on the congestion.
