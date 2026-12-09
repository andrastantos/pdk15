#!/usr/bin/env python3
"""pad_delays.py [--fn UM] [--config worst|light] [--corner tt|ss]: estimated pad and board delays of a DRAM interface
(ngspice, the T6BF BSIM3 models), for designs timed at their core pins, e.g. the Espresso core's scripts/io_timing.sh (anachron rtl/espresso).

The library has no pad cells, so this simulates plausible ones:
- output pad: the core's signal (1 ns edge) into four tapered inverters (taper 5, final stage n FN / p 2*FN um,
  L 1.6 um; default FN 400, a 24 mA-class driver of the period), 2 pF of bond pad and ESD, the package (8 nH,
  0.3 ohm), 10 nH of board trace, then the load as one capacitor (the DRAM inputs and the trace);
- input pad: the DRAM's output (30 ohm, 3 ns edge, its pin loaded by the other bank and the trace) through the trace
  and the package into 2 pF, an ESD resistor (200 ohm, 1 pF) and a receiver (two inverters) into 0.1 pF.
The transistors have nrd/nrs (2 lambda over the width), as the library's netlists do.

Delays are from the core-side 50% point to the DRAM pin crossing a TTL input threshold: a rising edge is seen from
V_IL = 0.8 V (earliest) to V_IH = 2.4 V (latest), a falling one from 2.4 V to 0.8 V. Each output also reports a
second crossing of a threshold within the same half cycle (ringing), which would be a double edge at the DRAM.

Loads (pF), for 256-kbit DRAMs with KM41256-class input capacitance (address and data in 5 pF, RAS/CAS/WE 8 pF,
data out 7 pF; 4-bit parts 7 pF per common I/O):
  worst: two banks of 16 x 1-bit chips: CAS of a byte lane 16 chips, RAS 16, address 32, a data bit 2 x (in + out)
  light: two banks of 4 x 4-bit chips: CAS of a byte lane 4 chips, RAS 4, address 8, a data bit 2
plus 10-20 pF of trace each; n_nren (the board's row latch, the address decoder, a trace) 25 pF in both.

Prints the edges per signal group and, per corner, a line `<corner> IO_PARAMS='set espresso_... ...'` with the
earliest and latest delays in the form scripts/espresso_io.sdc takes them."""
import argparse, os, re, subprocess, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, "models/t6bf_bsim3.lib")
CORNERS = {"tt": (5.0, 27.0), "ss": (4.5, 85.0)}
LOADS = {
    "worst": {"cas": 16 * 8 + 15, "ras": 16 * 8 + 15, "addr": 32 * 5 + 20, "dout": 2 * (5 + 7) + 10, "nren": 25},
    "light": {"cas": 4 * 8 + 10, "ras": 4 * 8 + 10, "addr": 8 * 5 + 15, "dout": 2 * 7 + 10, "nren": 25},
}
LPKG, LBRD = 8, 10          # nH
VIL, VIH = 0.8, 2.4

def mos(name, d, g, s, b, typ, w, l=1.6):
    sq = 1.6 / w            # 2 lambda of diffusion from the gate to the contact, over the width
    return "%s %s %s %s %s %s w=%gu l=%gu ad=%gp as=%gp pd=%gu ps=%gu nrd=%g nrs=%g\n" % (
        name, d, g, s, b, typ, w, l, w * 4, w * 4, 2 * w + 8, 2 * w + 8, sq, sq)

def inv(k, a, z, wn):
    return mos("mn%d" % k, z, a, "0", "0", "n", wn) + mos("mp%d" % k, z, a, "vdd", "vdd", "p", 2 * wn)

def header(corner):
    vdd, temp = CORNERS[corner]
    return "* pad\n.include %s\n.option nomod nopage\n.temp %g\nvdd vdd 0 %g\n" % (MODEL, temp, vdd), vdd

def run(deck):
    with tempfile.TemporaryDirectory() as tmp:       # ngspice writes b3v3_1check.log into its working directory
        p = subprocess.run(["ngspice", "-b", "/dev/stdin"], input=deck, capture_output=True, text=True, timeout=300,
                           cwd=tmp)
    return {k: float(v) * 1e9 for k, v in re.findall(r"^(\w+)\s*=\s*([-\d.e+]+)", p.stdout, re.M)}

def out_pad(corner, cload, fn):
    """(rise earliest, rise latest, fall earliest, fall latest, ringing) in ns at the DRAM pin"""
    d, vdd = header(corner)
    d += "vin in 0 pwl(0 0 10n 0 11n %g 70n %g 71n 0)\n" % (vdd, vdd)
    nodes = ["in", "s1", "s2", "s3", "pad"]
    for k, w in enumerate([fn / 125, fn / 25, fn / 5, fn]):
        d += inv(k, nodes[k], nodes[k + 1], w)
    d += "cpad pad 0 2p\nlpkg pad pk %gn\nrpkg pk pk2 0.3\nlbrd pk2 far %gn\ncl far 0 %gp\n" % (LPKG, LBRD, cload)
    d += ".tran 0.02n 130n\n.control\nrun\n"
    for name, edge, v in (("rlo", "rise", VIL), ("rhi", "rise", VIH), ("fhi", "fall", VIH), ("flo", "fall", VIL)):
        d += "meas tran %s trig v(in) val=%g %s=1 targ v(far) val=%g %s=1\n" % (name, vdd / 2, edge, v, edge)
    for name, edge, v, t0, t1 in (("ring_r", "fall", VIH, 10, 70), ("ring_f", "rise", VIL, 70, 130)):
        d += "meas tran %s when v(far)=%g %s=1 from=%gn to=%gn\n" % (name, v, edge, t0, t1)
    d += ".endc\n.end\n"
    r = run(d)
    missing = [k for k in ("rlo", "rhi", "fhi", "flo") if k not in r]
    if missing:
        raise SystemExit("pad_delays.py: %s, %g pF, fn %g: the pin never crosses a threshold within half a cycle "
                         "(driver too weak)" % (corner, cload, fn))
    return r["rlo"], r["rhi"], r["fhi"], r["flo"], "ring_r" in r or "ring_f" in r

def in_pad(corner, cpin):
    d, vdd = header(corner)
    d += "vin dr 0 pwl(0 0 10n 0 13n %g 70n %g 73n 0)\nrsrc dr src 30\ncsrc src 0 %gp\n" % (vdd, vdd, cpin)
    d += "lbrd src pk %gn\nlpkg pk pad %gn\ncpad pad 0 2p\nresd pad rx 200\ncesd rx 0 1p\n" % (LBRD, LPKG)
    d += inv(0, "rx", "o1", 24) + inv(1, "o1", "core", 8) + "ccore core 0 0.1p\n"
    d += ".tran 0.02n 130n\n.control\nrun\n"
    for name, edge in (("tr", "rise"), ("tf", "fall")):
        d += "meas tran %s trig v(src) val=%g %s=1 targ v(core) val=%g %s=1\n" % (name, vdd / 2, edge, vdd / 2, edge)
    d += ".endc\n.end\n"
    r = run(d)
    return max(r["tr"], r["tf"])

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fn", type=float, default=400, help="final stage NMOS width, um (PMOS twice)")
    ap.add_argument("--config", choices=sorted(LOADS), default="worst")
    ap.add_argument("--corner", choices=sorted(CORNERS), action="append")
    a = ap.parse_args()
    loads = LOADS[a.config]
    for corner in a.corner or ["tt", "ss"]:
        m = {}
        for k, c in loads.items():
            m[k] = out_pad(corner, c, a.fn)
            rlo, rhi, fhi, flo, ring = m[k]
            print("# %s %-4s %3d pF: rise %5.2f-%5.2f  fall %5.2f-%5.2f ns%s" % (
                corner, k, c, rlo, rhi, fhi, flo, "  RINGING (a second threshold crossing)" if ring else ""))
        tin = in_pad(corner, loads["dout"])
        print("# %s data in: %.2f ns" % (corner, tin))
        prm = {"cas_fall_min": m["cas"][2], "cas_fall_max": m["cas"][3], "cas_rise_min": m["cas"][0],
               "ras_fall_min": m["ras"][2], "ras_fall_max": m["ras"][3],
               "nren_fall_min": m["nren"][2], "nren_fall_max": m["nren"][3],
               "addr_min": min(m["addr"][0], m["addr"][2]), "addr_max": max(m["addr"][1], m["addr"][3]),
               "dout_min": min(m["dout"][0], m["dout"][2]), "dout_max": max(m["dout"][1], m["dout"][3]),
               "pad_in": tin}
        print("%s IO_PARAMS='%s'" % (corner, "; ".join("set espresso_%s %.2f" % kv for kv in prm.items())))

if __name__ == "__main__":
    main()
