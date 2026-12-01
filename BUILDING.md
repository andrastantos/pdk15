# Building pdk_15 from scratch (Ubuntu)

How to install the tools, download the third-party pieces that the repository doesn't track (`dl/`), rebuild the
library and use it. You only need the full rebuild (steps 3–5) to change the cells, the models or the
characterization: the Liberty files in `lib/` are committed, so synthesizing a design only needs the tools of step 1
(OSS CAD Suite and OpenSTA).

Written for Ubuntu 26.04, with the versions in use here: Python 3.14, ngspice 45.2, poppler-utils 26.01
(`pdftotext`), Magic 8.3.105, OSS CAD Suite 2026-11-28 (Yosys 0.71 with the slang front end), OpenSTA 3.2.0
(commit `28d7a0b5`), CUDD 3.0.0. Older Ubuntu releases should work with their packaged versions; the
characterization results were checked to reproduce byte for byte with these.

## 1. Tools

### Distribution packages

```sh
sudo apt update
sudo apt install python3 ngspice poppler-utils magic git curl \
                 build-essential cmake tcl-dev swig bison flex libeigen3-dev zlib1g-dev
```

- `python3`: every script (standard library only, no extra modules).
- `ngspice`: characterization (`scripts/characterize.py`); the distribution build is the one used (the ngspice
  source in `dl/ngspice/` is unused).
- `poppler-utils`: `pdftotext`, to turn the MOSIS report into text for `scripts/make_models.py`.
- `magic`: layout of the custom cells (`cells/magic/`), DRC and extraction.
- The rest (compiler, CMake, Tcl, SWIG, Bison, Flex, Eigen, zlib) builds CUDD and OpenSTA below.

### OSS CAD Suite (Yosys with the slang front end)

The scripts expect it in `/opt/asic_tools/oss-cad-suite` (`scripts/synth15.sh` and `hier15.sh` put
`/opt/asic_tools/oss-cad-suite/bin` on `PATH` themselves). Releases are at
https://github.com/YosysHQ/oss-cad-suite-build/releases, named by date:

```sh
sudo mkdir -p /opt/asic_tools && sudo chown $USER /opt/asic_tools
cd /opt/asic_tools
curl -LO https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-28/oss-cad-suite-linux-x64-20261128.tgz
tar xzf oss-cad-suite-linux-x64-20261128.tgz          # creates oss-cad-suite/
rm oss-cad-suite-linux-x64-20261128.tgz
/opt/asic_tools/oss-cad-suite/bin/yosys -V             # Yosys 0.71+...
ls /opt/asic_tools/oss-cad-suite/share/yosys/plugins/slang.so
```

A later release should work too; the flow needs the `slang` plugin (`yosys -m slang`).

### CUDD 3.0.0 (needed by OpenSTA)

```sh
mkdir -p ~/asic_flow && cd ~/asic_flow
git clone https://github.com/cuddorg/cudd.git        # (the copy used here came from github.com/ivmai/cudd, same 3.0.0)
cd cudd
git checkout 3.0.0
./configure --prefix=/opt/asic_tools/cudd
make -j$(nproc) && make install
```

### OpenSTA

The scripts expect `sta` in `/opt/asic_tools/opensta/bin`:

```sh
cd ~/asic_flow
git clone https://github.com/parallaxsw/OpenSTA.git
cd OpenSTA
git checkout 28d7a0b5                                  # the version in use; a newer one should work
mkdir build && cd build
cmake -DCUDD_DIR=/opt/asic_tools/cudd -DCMAKE_INSTALL_PREFIX=/opt/asic_tools/opensta ..
make -j$(nproc) && make install
/opt/asic_tools/opensta/bin/sta -version               # 3.2.0
```

CUDD is linked in statically, so `/opt/asic_tools/cudd` is only needed to rebuild OpenSTA.

### PATH

For using the tools by hand (the scripts don't need it), add to `~/.bashrc`:

```sh
export PATH=/opt/asic_tools/oss-cad-suite/bin:$PATH
export PATH=/opt/asic_tools/opensta/bin:$PATH
```

## 2. The repository

```sh
git clone <this repository> pdk_15        # or: it is already checked out
cd pdk_15
```

All commands below run from this directory.

## 3. Third-party downloads (`dl/`)

Not tracked in git (544 MB, other people's work under their own licences). The checksums are those of the copies
used here.

```sh
mkdir -p dl/pharosc dl/abn

# vsclib (pharosc 8.5, Graham Petley, LGPL 2.1): netlists, layouts, Liberty template, Magic technology file
curl -L -o dl/pharosc/pharosc-8.5.tar.gz https://vlsitechnology.org/pharosc-8.5.tar.gz
sha256sum dl/pharosc/pharosc-8.5.tar.gz
#   dafe3be42a954371317629b8628ec438bd1a85416216438d547158a2efb6f3f8
tar xzf dl/pharosc/pharosc-8.5.tar.gz -C dl/pharosc   # creates dl/pharosc/pharosc-8.5/

# MOSIS wafer acceptance report of run T6BF (AMIS SCN15, the 1.5 um "ABN" process): SPICE models
curl -L -o dl/abn/t6bf-16umparameters.pdf https://users.wpi.edu/~mcneill/handouts/16umparameters.pdf
sha256sum dl/abn/t6bf-16umparameters.pdf
#   a448e3b1d8ffb26b2f8d764367a2c9fbd3700adf49cb23648d7d0f0ba41235d2
pdftotext -layout dl/abn/t6bf-16umparameters.pdf dl/abn/t6bf.txt
```

If a download's checksum differs, the file has changed upstream: the build may still work, but the results will
not match the committed ones exactly. (The ngspice source, `dl/ngspice/` here, and pharosc's web pages, `dl/web/`,
aren't needed.)

## 4. Build the library

Each step writes tracked files, so `git status` / `git diff` after it shows whether anything changed.

```sh
# 4a. Transistor models from the report: models/t6bf_bsim3.lib (used), models/t6bf_level3.lib
python3 scripts/make_models.py

# 4b. Cell netlists: vsclib's schematic netlists scaled to lambda = 0.8 um, plus the custom cells in cells/custom/
#     -> cells/spice/*.spi, cells/cells.txt
python3 scripts/make_netlists.py

# 4c. Characterization, typical corner (5 V, 27 C): about 30 minutes with 16 jobs. Per cell: work/<cell>/
#     (decks, logs, result.json). The log lists the cells that fail; make_liberty.py reads it to exclude them.
mkdir -p work
python3 scripts/characterize.py -j $(nproc) | tee work/characterize.log
python3 scripts/make_liberty.py                       # -> lib/vsclib_abn15.lib, lib/vsclib_abn15.excluded.txt

# 4d. Slow corner (4.5 V, 85 C; derived: the report has no process corners): about 30 minutes
mkdir -p work-ss
CORNER=ss python3 scripts/characterize.py -j $(nproc) | tee work-ss/characterize.log
CORNER=ss python3 scripts/make_liberty.py             # -> lib/vsclib_abn15_ss.lib, lib/vsclib_abn15_ss.excluded.txt
```

Expected: 282 cells written and 6 excluded at the typical corner, 280 and 8 at the slow one (README.md,
"Characterization", says why), and `git status` clean. Checked here on 2026-12-01: `make_models.py`,
`make_netlists.py` and `pdftotext` reproduce the tracked files byte for byte, as does a re-characterization of
`nd2v0x05` followed by `make_liberty.py`; a full re-characterization from scratch was not rerun. `characterize.py CELL...`
re-characterizes some cells only (then rerun `make_liberty.py`; don't redirect that run's output into the log, which
must list every cell's result).

## 5. Check the custom cells' layouts (optional)

```sh
cd cells/magic
magic -dnull -noconsole -T ../../dl/pharosc/pharosc-8.5/magic/etc/pharosc.tech chk.tcl
cd ../..
```

It runs DRC under vsclib's rules (expect `DRC total: 0`) and extracts the cell into `ivt1v0x05.spice` (untracked):
compare its four transistors with `cells/custom/ivt1v0x05.spi`. Use pharosc's technology file, not Magic's built-in
`scmos`, whose layer names differ (it then loads the cell with warnings and checks nothing). Interactively:
`magic -T ../../dl/pharosc/pharosc-8.5/magic/etc/pharosc.tech ivt1v0x05`.

## 6. Use it

Synthesize a SystemVerilog design onto the library and time it (README.md, "Synthesis"):

```sh
scripts/synth15.sh DESIGN.sv TOP OUTDIR [PERIOD_NS] [ABC_TARGET_NS]           # typical corner
LIB=$PWD/lib/vsclib_abn15_ss.lib scripts/synth15.sh DESIGN.sv TOP OUTDIR ...  # slow corner
scripts/hier15.sh DESIGN.sv TOP OUTDIR && python3 scripts/hier_report.py OUTDIR/area-hier.json   # per module
```

`OUTDIR` gets `area.txt` (cells and area), `netlist.v`, `sta-<wire load>.log` (setup), `sta-hold-*.log` (hold with
propagated clocks) and, with latches, `latch-enables.txt`. Remove `initial` statements from generated designs
first (the anachron RTL's `scripts/synth15.sh` wrappers do this).
