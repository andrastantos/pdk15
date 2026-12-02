#!/usr/bin/env python3
"""Characterize vsclib cells (cells/spice, scaled to lambda = 0.8 um) with the T6BF BSIM3 models and ngspice.

usage: characterize.py [-j N] [cell ...]      (default: every cell with a netlist and a supported template)

The cell functions, pins and timing arcs come from vsclib's own Liberty file (dl/.../synopsys/vsclib013.lib):
only the numbers are measured here. Per cell the results go to work/<cell>/result.json; make_liberty.py turns
them into lib/vsclib_abn15.lib.

Measurement conventions (also written into the Liberty file): VDD 5 V, 27 C, delays from 50% of the input to 50%
of the output, transitions 10%-90%; an input ramp of transition S is linear over S / 0.8.
- Combinational arcs: delay and output transition for every input transition in SLEWS and every load in
  LOADS x drive (drive from the cell name: v0x05 -> 0.5, v0x1 -> 1, v0x2 -> 2, ...). The side inputs are set to
  values that make the output depend on the pin; for a non-unate arc both a positive and a negative
  sensitization are measured and the slower is kept.
- Input capacitance: charge drawn from the input source over one rising and one falling transition (at the middle
  slew), divided by VDD; the larger of the two over all arcs of the pin.
- Flip-flop (dfnt1v0x2): clock-to-output tables as above (clock transition x load); setup and hold as single values
  (data and clock transitions SETUP_SLEW, middle load): the smallest data-to-clock (setup) or clock-to-data (hold)
  separation for which the flip-flop still captures the right value with at most 10% more clock-to-output delay.
"""
import json, os, re, subprocess, sys, itertools, tempfile
from multiprocessing import Pool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import liberty

# Corners: CORNER=tt (default: 5 V, 27 C) or ss (a derived slow corner: 4.5 V, 85 C; the T6BF report has no process
# corner models, so only supply and temperature are slow). Results go to work/ (tt) or work-ss/.
CORNER = os.environ.get("CORNER", "tt")
VDD, TEMP = {"tt": (5.0, 27.0), "ss": (4.5, 85.0)}[CORNER]
WORK = os.path.join(ROOT, "work" if CORNER == "tt" else "work-" + CORNER)
MODEL = os.path.join(ROOT, "models/t6bf_bsim3.lib")
SLEWS = [0.1, 0.3, 0.6, 1.2, 2.5, 5.0, 10.0]                 # ns, 10%-90%
LOADS = [0.005, 0.02, 0.05, 0.1, 0.2, 0.4, 0.8]              # pF for a x1 cell
MID = 3                                                       # index of the middle slew / load
SETUP_SLEW = 1.2                                              # ns
TEMPLATE = os.path.join(ROOT, "dl/pharosc/pharosc-8.5/synopsys/vsclib013.lib")
SKIP = set()

# ---------------------------------------------------------------- Liberty functions
def parse_function(s):
    """Liberty function -> Python callable(dict) -> bool. Operators: ' and ! (not), * & or juxtaposition (and),
    ^ (xor), + | (or)."""
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[()'!*&^+|]|[01]", s)
    pos = 0
    def peek():
        return toks[pos] if pos < len(toks) else None
    def take():
        nonlocal pos
        pos += 1
        return toks[pos - 1]
    def expr_or():
        a = expr_xor()
        while peek() in ("+", "|"):
            take(); b = expr_xor(); a = (lambda x, y: lambda e: x(e) or y(e))(a, b)
        return a
    def expr_xor():
        a = expr_and()
        while peek() == "^":
            take(); b = expr_and(); a = (lambda x, y: lambda e: x(e) != y(e))(a, b)
        return a
    def expr_and():
        a = factor()
        while peek() is not None and (peek() in ("*", "&") or peek() == "(" or peek() == "!" or re.match(r"[A-Za-z_01]", peek())):
            if peek() in ("*", "&"):
                take()
            b = factor(); a = (lambda x, y: lambda e: x(e) and y(e))(a, b)
        return a
    def factor():
        t = take()
        if t == "!":
            f = factor(); return lambda e: not f(e)
        if t == "(":
            f = expr_or(); assert take() == ")"
        elif t in ("0", "1"):
            f = (lambda v: lambda e: v)(t == "1")
        else:
            f = (lambda n: lambda e: e[n])(t)
        while peek() == "'":
            take(); f = (lambda g: lambda e: not g(e))(f)
        return f
    f = expr_or()
    assert pos == len(toks), (s, toks[pos:])
    return f

# ---------------------------------------------------------------- template
CUSTOM_TEMPLATE = os.path.join(ROOT, "cells/custom/custom.lib")    # pdk_15's own cells, same form

def load_template():
    libs = [liberty.parse(open(TEMPLATE).read())]
    if os.path.exists(CUSTOM_TEMPLATE):
        libs.append(liberty.parse(open(CUSTOM_TEMPLATE).read()))
    have = {}
    for line in open(os.path.join(ROOT, "cells/cells.txt")):
        n, ports, _ = line.split()
        have[n] = ports.split(",")
    cells = {}
    for c in [c for lib in libs for c in liberty.sub(lib, "cell")]:
        name = c["args"][0]
        if name not in have or name in SKIP:
            continue
        pins = {}
        for p in liberty.sub(c, "pin"):
            pins[p["args"][0]] = {
                "direction": p["attrs"]["direction"],
                "function": p["attrs"].get("function"),
                "three_state": p["attrs"].get("three_state"),
                "clock": p["attrs"].get("clock") == "true",
                "timing": [{"related_pin": t["attrs"].get("related_pin"),
                            "timing_type": t["attrs"].get("timing_type", "combinational"),
                            "timing_sense": t["attrs"].get("timing_sense")} for t in liberty.sub(p, "timing")],
            }
        ffs = [{"args": g["args"], "attrs": g["attrs"]} for g in liberty.sub(c, "ff")]
        latches = [{"args": g["args"], "attrs": g["attrs"]} for g in liberty.sub(c, "latch")]
        cells[name] = {"area_tracks": float(c["attrs"]["area"]), "footprint": c["attrs"].get("cell_footprint"),
                       "pins": pins, "ff": ffs, "latch": latches, "ports": have[name]}
    return cells

# Table scale of cells whose name understates the loads they see: the tri-state inverter drives a bus with the
# drains of its other drivers on it (24.5 fF each: 0.37 pF on a 16-source bus before any wire)
DRIVE_OVERRIDE = {"ivt1v0x05": 1.0}

def drive(name):
    if name in DRIVE_OVERRIDE:
        return DRIVE_OVERRIDE[name]
    m = re.search(r"v\dx(\d+)$", name)
    d = m.group(1)
    return 0.5 if d == "05" else float(d)

# ---------------------------------------------------------------- ngspice
def run_deck(deck, workdir, tag):
    path = os.path.join(workdir, tag + ".cir")
    with open(path, "w") as f:
        f.write(deck)
    p = subprocess.run(["ngspice", "-b", path], capture_output=True, text=True, timeout=600)
    out = p.stdout + p.stderr
    with open(os.path.join(workdir, tag + ".log"), "w") as f:
        f.write(out)
    res = {}
    for line in out.splitlines():
        m = re.match(r"^\s*(\w+)\s*=\s*([-+0-9.eE]+)", line)
        if m:
            try:
                res[m.group(1).lower()] = float(m.group(2))
            except ValueError:
                pass
    return res

def header(cell):
    return "* %s\n.include %s\n.include %s\n.option nomod nopage\n.temp %g\nvdd vdd 0 %g\n" % (
        cell, MODEL, os.path.join(ROOT, "cells/spice", cell + ".spi"), TEMP, VDD)

def instance(cell, ports, k, rename):
    nodes = []
    for p in ports:
        if p == "vdd":
            nodes.append("vdd")
        elif p == "vss":
            nodes.append("0")
        else:
            nodes.append(rename(p))
    return "x%d %s %s\n" % (k, " ".join(nodes), cell)

def ramp_pwl(t_edges, v0, slew):
    """PWL for a signal starting at v0 and toggling at each time in t_edges (start of each ramp)."""
    T = slew / 0.8
    pts, v = [(0, v0)], v0
    for t in t_edges:
        pts.append((t, v)); v = VDD - v; pts.append((t + T, v))
    return "pwl(" + " ".join("%.6fn %g" % pt for pt in pts) + ")"

# ---------------------------------------------------------------- functional check
def check_function(cell, info, workdir):
    """DC operating point of every input combination against the Liberty functions: each output must be within
    10% of the rail it should be at. Raises on a mismatch (some schematic netlists are wrong)."""
    inputs = [p for p, d in info["pins"].items() if d["direction"] == "input"]
    outs = [p for p, d in info["pins"].items() if d["direction"] == "output" and d["function"]]
    funcs = {o: parse_function(info["pins"][o]["function"]) for o in outs}
    combos = list(itertools.product([False, True], repeat=len(inputs)))
    deck = header(cell)
    for k, vals in enumerate(combos):
        for p, v in zip(inputs, vals):
            deck += "v_%s_%d %s_%d 0 %g\n" % (p, k, p, k, VDD if v else 0.0)
        deck += instance(cell, info["ports"], k, lambda p: "%s_%d" % (p, k))
    deck += ".control\nop\nprint " + " ".join("v(%s_%d)" % (o, k) for k in range(len(combos)) for o in outs) + "\n.endc\n.end\n"
    path = os.path.join(workdir, "func.cir")
    open(path, "w").write(deck)
    out = subprocess.run(["ngspice", "-b", path], capture_output=True, text=True, timeout=600).stdout
    open(os.path.join(workdir, "func.log"), "w").write(out)
    v = {m.group(1): float(m.group(2)) for m in re.finditer(r"^\s*v\((\w+)\)\s*=\s*([-+0-9.eE]+)", out, re.M)}
    for k, vals in enumerate(combos):
        e = dict(zip(inputs, vals))
        for o in outs:
            got = v.get("%s_%d" % (o, k))
            want = VDD if funcs[o](e) else 0.0
            if got is None or abs(got - want) > 0.1 * VDD:
                raise RuntimeError("%s: functional mismatch, %s = %s for %s (expected %g)" % (cell, o, got, e, want))

# ---------------------------------------------------------------- combinational arcs
def comb_arc(cell, info, pin, out, sense, workdir):
    inputs = [p for p, d in info["pins"].items() if d["direction"] == "input"]
    f = parse_function(info["pins"][out]["function"])
    others = [p for p in inputs if p != pin]
    sens = {}
    for vals in itertools.product([False, True], repeat=len(others)):
        e = dict(zip(others, vals))
        lo, hi = f({**e, pin: False}), f({**e, pin: True})
        if lo != hi:
            sens.setdefault("pos" if hi else "neg", e)
    assert sens, (cell, pin, out)
    loads = [l * drive(cell) for l in LOADS]
    tables = {"cell_rise": [], "cell_fall": [], "rise_transition": [], "fall_transition": []}
    caps = []
    for si, slew in enumerate(SLEWS):
        T = slew / 0.8
        win = 4 * T + 120.0
        t1, t2 = 1.0, 1.0 + T + win
        stop = t2 + T + win
        row = {k: [None] * len(loads) for k in tables}
        for kind, e in sens.items():
            deck = header(cell)
            deck += "vin %s 0 %s\n" % (pin, ramp_pwl([t1, t2], 0.0, slew))
            for o in others:
                deck += "v_%s %s 0 %g\n" % (o, o, VDD if e[o] else 0.0)
            outs = [p for p, d in info["pins"].items() if d["direction"] == "output"]
            for k, cl in enumerate(loads):
                deck += instance(cell, info["ports"], k, lambda p: ("%s_%d" % (p, k)) if p in outs else p)
                deck += "c%d %s_%d 0 %gp\n" % (k, out, k, cl)
            # edge 1: pin rises; output rises for a positive sensitization
            up1 = kind == "pos"
            meas = []
            for k in range(len(loads)):
                for edge, (t, inrise, outrise) in enumerate([(t1, True, up1), (t2, False, not up1)]):
                    ir, orr = ("RISE" if inrise else "FALL"), ("RISE" if outrise else "FALL")
                    lo, hi = (0.1 * VDD, 0.9 * VDD) if outrise else (0.9 * VDD, 0.1 * VDD)
                    meas.append(".meas tran d%d_%d TRIG v(%s) VAL=%g TD=%gn %s=1 TARG v(%s_%d) VAL=%g TD=%gn %s=1" % (
                        edge, k, pin, VDD / 2, t, ir, out, k, VDD / 2, t, orr))
                    meas.append(".meas tran s%d_%d TRIG v(%s_%d) VAL=%g TD=%gn %s=1 TARG v(%s_%d) VAL=%g TD=%gn %s=1" % (
                        edge, k, out, k, lo, t, orr, out, k, hi, t, orr))
            if si == MID:
                meas.append(".meas tran q0 INTEG i(vin) FROM=%gn TO=%gn" % (t1, t2))
                meas.append(".meas tran q1 INTEG i(vin) FROM=%gn TO=%gn" % (t2, stop))
            deck += "\n".join(meas) + "\n.tran %gn %gn\n.end\n" % (min(T / 20, 0.05), stop)
            r = run_deck(deck, workdir, "%s_%s_%s_%d" % (pin, out, kind, si))
            for k in range(len(loads)):
                for edge in (0, 1):
                    outrise = (edge == 0) == up1
                    d, s = r.get("d%d_%d" % (edge, k)), r.get("s%d_%d" % (edge, k))
                    if d is None or s is None:
                        raise RuntimeError("%s %s->%s %s slew %g load %d edge %d: measurement failed (see %s)" % (
                            cell, pin, out, kind, slew, k, edge, workdir))
                    dk, sk = ("cell_rise", "rise_transition") if outrise else ("cell_fall", "fall_transition")
                    row[dk][k] = max(row[dk][k], d * 1e9) if row[dk][k] is not None else d * 1e9
                    row[sk][k] = max(row[sk][k], s * 1e9) if row[sk][k] is not None else s * 1e9
            if si == MID:
                caps.append(max(abs(r["q0"]), abs(r["q1"])) / VDD / len(loads) * 1e12)  # pF
        for k in tables:
            tables[k].append(row[k])
    return tables, max(caps)

# ---------------------------------------------------------------- flip-flop
def ff_deck(cell, info, cp_slew, d_slew, load, d_edges, clk_edges, meas, stop, clk="cp"):
    deck = header(cell)
    deck += "vcp %s 0 %s\n" % (clk, ramp_pwl(clk_edges, 0.0, cp_slew))
    deck += "vd d 0 %s\n" % ramp_pwl(d_edges, 0.0, d_slew)
    deck += instance(cell, info["ports"], 0, lambda p: p)
    deck += "cl z 0 %gp\n" % load
    deck += "\n".join(meas) + "\n.tran %gn %gn\n.end\n" % (min(cp_slew / 0.8 / 20, 0.05), stop)
    return deck

def ff_clk_q(cell, info, workdir, clk="cp"):
    """Clock-to-output tables of the rising edge of 'clk' (a flip-flop's clock, a latch's enable: the value set up
    on d while the enable is low appears at z when it rises)."""
    loads = [l * drive(cell) for l in LOADS]
    tables = {"cell_rise": [], "cell_fall": [], "rise_transition": [], "fall_transition": []}
    P = 400.0
    for si, slew in enumerate(SLEWS):
        T = slew / 0.8
        # clock rises at tA (captures 0), tB (captures 1: z rises), tC (captures 0: z falls)
        tA = 2.0; tB = tA + P; tC = tB + P
        clk_edges = [tA, tA + P / 2, tB, tB + P / 2, tC]
        d = [tA + 3 * P / 4, tB + 3 * P / 4]
        row = {k: [] for k in tables}
        for k, cl in enumerate(loads):
            meas = []
            for name, t, orr in (("r", tB, "RISE"), ("f", tC, "FALL")):
                lo, hi = (0.1 * VDD, 0.9 * VDD) if orr == "RISE" else (0.9 * VDD, 0.1 * VDD)
                meas.append(".meas tran d%s TRIG v(%s) VAL=%g TD=%gn RISE=1 TARG v(z) VAL=%g TD=%gn %s=1" % (name, clk, VDD / 2, t, VDD / 2, t, orr))
                meas.append(".meas tran s%s TRIG v(z) VAL=%g TD=%gn %s=1 TARG v(z) VAL=%g TD=%gn %s=1" % (name, lo, t, orr, hi, t, orr))
            r = run_deck(ff_deck(cell, info, slew, 0.2, cl, d, clk_edges, meas, tC + P / 4, clk), workdir, "cpz_%d_%d" % (si, k))
            for key in ("dr", "df", "sr", "sf"):
                if key not in r:
                    raise RuntimeError("%s clock-to-output slew %g load %d: %s failed (see %s)" % (cell, slew, k, key, workdir))
            row["cell_rise"].append(r["dr"] * 1e9); row["cell_fall"].append(r["df"] * 1e9)
            row["rise_transition"].append(r["sr"] * 1e9); row["fall_transition"].append(r["sf"] * 1e9)
        for k in tables:
            tables[k].append(row[k])
    return tables

def ff_constraint(cell, info, workdir, kind, data_rises, nominal, clk="cp", falling=False):
    """Bisection for setup (kind 'setup': data changes SEP before the clock edge) or hold ('hold': data changes SEP
    after the edge, the old value must be kept). Returns the constraint in ns. falling: the capturing edge is the
    falling one (a latch closing); then setup only requires the new value to be held, a latch has no clock-to-output
    push-out to judge (its output follows d while transparent)."""
    load = LOADS[MID] * drive(cell)
    P = 400.0
    tA = 2.0; tB = tA + P
    Tc = SETUP_SLEW / 0.8
    t50 = tB + Tc / 2                       # clock edge's 50% point
    def ok(sep):
        # first capture: the value before the tested data edge
        if kind == "setup":
            d_t = t50 - sep - (SETUP_SLEW / 0.8) / 2   # data's 50% point sep before the clock's
            new = data_rises
        else:
            d_t = t50 + sep - (SETUP_SLEW / 0.8) / 2
            new = not data_rises
        # data starts at the value opposite to the one it changes to; tA captures that start value
        start_high = not data_rises
        d_edges = [d_t]
        v0 = VDD if start_high else 0.0
        meas = [".meas tran vz FIND v(z) AT=%gn" % (tB + P / 2 - 1),
                ".meas tran tz WHEN v(z)=%g TD=%gn CROSS=1" % (VDD / 2, tB - 50)]
        deck = header(cell)
        deck += "vcp %s 0 %s\n" % (clk, ramp_pwl([tA, tA + P / 2, tB, tB + P / 2], VDD if falling else 0.0, SETUP_SLEW))
        deck += "vd d 0 %s\n" % ramp_pwl(d_edges, v0, SETUP_SLEW)
        deck += instance(cell, info["ports"], 0, lambda p: p)
        deck += "cl z 0 %gp\n" % load
        deck += "\n".join(meas) + "\n.tran 0.02n %gn\n.end\n" % (tB + P / 2)
        r = run_deck(deck, workdir, "%s_%s" % (kind, "r" if data_rises else "f"))
        if kind == "setup":
            want_high = data_rises
            if (r.get("vz", 0) > VDD / 2) != want_high:
                return False
            return falling or ("tz" in r and r["tz"] * 1e9 - t50 <= 1.1 * nominal)
        want_high = start_high            # hold: the old value must be captured and no glitch to the new one
        return (r.get("vz", 0) > VDD / 2) == want_high and not ("tz" in r and r["tz"] * 1e9 > tB - 50 + 1)
    lo, hi = -20.0, 40.0                  # ok(hi) is true, ok(lo) false
    assert ok(hi) and not ok(lo), (cell, kind, data_rises)
    while hi - lo > 0.005:
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    return hi

# ---------------------------------------------------------------- per cell
def characterize(cell, info):
    workdir = os.path.join(WORK, cell)
    os.makedirs(workdir, exist_ok=True)
    res = {"cell": cell, "drive": drive(cell), "loads": [l * drive(cell) for l in LOADS], "slews": SLEWS,
           "area_tracks": info["area_tracks"], "pins": {}}
    caps = {}
    if info["latch"]:
        return characterize_latch(cell, info, workdir, res)
    if any(d.get("three_state") for d in info["pins"].values()):
        return characterize_tristate(cell, info, workdir, res)
    if not info["ff"]:
        check_function(cell, info, workdir)
    for out, d in info["pins"].items():
        if d["direction"] != "output":
            continue
        arcs = []
        for t in d["timing"]:
            if t["timing_type"] == "combinational":
                tables, cap = comb_arc(cell, info, t["related_pin"], out, t["timing_sense"], workdir)
                caps[t["related_pin"]] = max(caps.get(t["related_pin"], 0), cap)
                arcs.append({**t, "tables": tables})
            elif t["timing_type"] == "rising_edge":
                arcs.append({**t, "tables": ff_clk_q(cell, info, workdir)})
            else:
                raise RuntimeError("%s: unsupported arc %s" % (cell, t["timing_type"]))
        res["pins"][out] = {"arcs": arcs}
    if info["ff"]:
        clkq = res["pins"]["z"]["arcs"][0]["tables"]
        nom_r, nom_f = clkq["cell_rise"][MID][MID], clkq["cell_fall"][MID][MID]
        res["constraints"] = {
            "setup_rise": ff_constraint(cell, info, workdir, "setup", True, nom_r),
            "setup_fall": ff_constraint(cell, info, workdir, "setup", False, nom_f),
            "hold_rise": ff_constraint(cell, info, workdir, "hold", True, nom_r),
            "hold_fall": ff_constraint(cell, info, workdir, "hold", False, nom_f),
        }
        # pin capacitances of a flip-flop: from a small transient of each pin alone
        for p in ("cp", "d"):
            caps[p] = pin_cap(cell, info, p, workdir)
    for p, d in info["pins"].items():
        if d["direction"] == "input":
            res["pins"][p] = {"capacitance": caps.get(p)}
    json.dump(res, open(os.path.join(workdir, "result.json"), "w"), indent=1)
    return cell

def pin_cap(cell, info, pin, workdir, high=()):
    """Input capacitance of pin with the other inputs at 0, except those in high (at VDD)."""
    deck = header(cell)
    others = [p for p, d in info["pins"].items() if d["direction"] == "input" and p != pin]
    deck += "vin %s 0 %s\n" % (pin, ramp_pwl([1.0, 60.0], 0.0, SLEWS[MID]))
    for o in others:
        deck += "v_%s %s 0 %g\n" % (o, o, VDD if o in high else 0.0)
    deck += instance(cell, info["ports"], 0, lambda p: p)
    deck += ".meas tran q0 INTEG i(vin) FROM=1n TO=60n\n.meas tran q1 INTEG i(vin) FROM=60n TO=120n\n"
    deck += ".tran 0.05n 120n\n.end\n"
    r = run_deck(deck, workdir, "cap_" + pin)
    return max(abs(r["q0"]), abs(r["q1"])) / VDD * 1e12

def characterize_latch(cell, info, workdir, res):
    """A latch transparent while its enable is high (vsclib's lant1: latch(IQ, IQN) enable e, data_in d, z = IQ).
    vsclib013.lib's arcs for it are not usable (d -> z typed rising_edge), so they are measured as a
    positive-transparent latch is described: d -> z combinational (positive unate, while e is high), e -> z
    rising_edge, setup and hold of d on the falling edge of e."""
    en = info["latch"][0]["attrs"]["enable"].strip()
    din = info["latch"][0]["attrs"]["data_in"].strip()
    # DC check: transparent while the enable is high
    deck = header(cell)
    for k, v in enumerate((0.0, VDD)):
        deck += "v_e_%d %s_%d 0 %g\nv_d_%d %s_%d 0 %g\n" % (k, en, k, VDD, k, din, k, v)
        deck += instance(cell, info["ports"], k, lambda p: "%s_%d" % (p, k))
    deck += ".control\nop\nprint v(z_0) v(z_1)\n.endc\n.end\n"
    path = os.path.join(workdir, "func.cir")
    open(path, "w").write(deck)
    out = subprocess.run(["ngspice", "-b", path], capture_output=True, text=True, timeout=600).stdout
    v = {m.group(1): float(m.group(2)) for m in re.finditer(r"^\s*v\((\w+)\)\s*=\s*([-+0-9.eE]+)", out, re.M)}
    if not (v.get("z_0", VDD) < 0.1 * VDD and v.get("z_1", 0) > 0.9 * VDD):
        raise RuntimeError("%s: not transparent with %s high (%s)" % (cell, en, v))
    transparent = json.loads(json.dumps(info))
    transparent["pins"]["z"]["function"] = "(%s*%s)" % (din, en)
    d_tables, _ = comb_arc(cell, transparent, din, "z", "positive_unate", workdir)
    e_tables = ff_clk_q(cell, info, workdir, clk=en)
    res["pins"]["z"] = {"arcs": [
        {"related_pin": en, "timing_type": "rising_edge", "timing_sense": None, "tables": e_tables},
        {"related_pin": din, "timing_type": "combinational", "timing_sense": "positive_unate", "tables": d_tables}]}
    res["constraints"] = {"clock": en, "edge": "falling"}
    for kind in ("setup", "hold"):
        for rises in (True, False):
            res["constraints"]["%s_%s" % (kind, "rise" if rises else "fall")] = \
                ff_constraint(cell, info, workdir, kind, rises, None, clk=en, falling=True)
    res["pins"][en] = {"capacitance": pin_cap(cell, info, en, workdir)}
    res["pins"][din] = {"capacitance": pin_cap(cell, info, din, workdir)}
    json.dump(res, open(os.path.join(workdir, "result.json"), "w"), indent=1)
    return cell

def characterize_tristate(cell, info, workdir, res):
    """A tri-state inverter with complementary enables (pdk_15's ivt1: z = a' while e = 1 and en = 0, high impedance
    otherwise). The enables are switched together, as the cell is used (en from an inverter of e), and both get the
    same arcs:
    - a -> z: combinational, negative unate, while enabled;
    - three_state_enable (e rising / en falling): from the enable edge to z, which starts at the opposite value (a
      bus keeps its last value while undriven: the load capacitance holds it): cell_rise / cell_fall for z going
      to 1 / 0, with output transitions;
    - three_state_disable (e falling / en rising): z held by the cell against a pull resistor (R_PULL, 10 kohm) to the
      other rail; from the enable edge until z has left the level the cell held by 10% of VDD: cell_rise / cell_fall
      for a z that was 0 / 1 (Liberty's convention for 0 -> Z and 1 -> Z). This is when the cell lets go (the usual
      definition): STA times the disable arc like any other arc into the bus, so a measure dominated by the pull
      resistor's RC (as an earlier 100 kohm, 20% version was: 13.6 ns into a register-file bus) would wrongly become
      the bus's arrival time; the newly enabled driver's enable arc is what sets the bus's value.
    Input capacitances of e and en from the charge over one transition of each alone; the output's capacitance while
    disabled (written as the output pin's capacitance, so STA counts every other driver's drain on a bus net). The
    tables span drive 1's loads (DRIVE_OVERRIDE), as a bus is a heavy load."""
    out = [p for p, d in info["pins"].items() if d["direction"] == "output"][0]
    R_PULL = 10.0                                                   # kohm
    # DC check: inverting while enabled, high impedance (a 100 kohm pull to VDD/2 sets z) while disabled
    deck = header(cell)
    combos = [(a, en_on) for a in (0, 1) for en_on in (0, 1)]
    for k, (a, on) in enumerate(combos):
        deck += "va%d a_%d 0 %g\nve%d e_%d 0 %g\nven%d en_%d 0 %g\n" % (k, k, a * VDD, k, k, on * VDD, k, k, (1 - on) * VDD)
        deck += instance(cell, info["ports"], k, lambda p: "%s_%d" % (p, k))
        deck += "rp%d %s_%d mid 100k\n" % (k, out, k)
    deck += "vmid mid 0 %g\n.control\nop\nprint %s\n.endc\n.end\n" % (VDD / 2, " ".join("v(%s_%d)" % (out, k) for k in range(4)))
    path = os.path.join(workdir, "func.cir")
    open(path, "w").write(deck)
    o = subprocess.run(["ngspice", "-b", path], capture_output=True, text=True, timeout=600).stdout
    v = {m.group(1): float(m.group(2)) for m in re.finditer(r"^\s*v\((\w+)\)\s*=\s*([-+0-9.eE]+)", o, re.M)}
    for k, (a, on) in enumerate(combos):
        got = v.get("%s_%d" % (out, k))
        want = (VDD if not a else 0.0) if on else VDD / 2
        if got is None or abs(got - want) > 0.1 * VDD:
            raise RuntimeError("%s: functional mismatch, a=%d enabled=%d: z = %s (expected %g)" % (cell, a, on, got, want))
    # a -> z while enabled: the generic combinational arc with the enables as side inputs
    transparent = json.loads(json.dumps(info))
    transparent["pins"][out]["function"] = "(a' * e * en')"
    a_tables, a_cap = comb_arc(cell, transparent, "a", out, "negative_unate", workdir)
    loads = [l * drive(cell) for l in LOADS]
    en_tabs = {"cell_rise": [], "cell_fall": [], "rise_transition": [], "fall_transition": []}
    dis_tabs = {"cell_rise": [], "cell_fall": []}
    for si, slew in enumerate(SLEWS):
        T = slew / 0.8
        W = 4 * T + 120.0
        # enable: enabled with a = 1 (z = 0); disable at t1; a -> 0 while disabled; enable at t2 (z rises);
        # disable at t3; a -> 1; enable at t4 (z falls)
        t1 = 1.0; t2 = t1 + 2 * W; t3 = t2 + W; t4 = t3 + 2 * W; stop = t4 + W
        en_edges = [t1, t2, t3, t4]
        deck = header(cell)
        deck += "ve e 0 %s\nven en 0 %s\n" % (ramp_pwl(en_edges, VDD, slew), ramp_pwl(en_edges, 0.0, slew))
        deck += "va a 0 %s\n" % ramp_pwl([t1 + W, t3 + W], VDD, 0.1)
        for k, cl in enumerate(loads):
            deck += instance(cell, info["ports"], k, lambda p: ("%s_%d" % (p, k)) if p == out else p)
            deck += "c%d %s_%d 0 %gp\n" % (k, out, k, cl)
        meas = []
        for k in range(len(loads)):
            for name, t, orr in (("r", t2, "RISE"), ("f", t4, "FALL")):
                lo, hi = (0.1 * VDD, 0.9 * VDD) if orr == "RISE" else (0.9 * VDD, 0.1 * VDD)
                meas.append(".meas tran d%s_%d TRIG v(e) VAL=%g TD=%gn RISE=1 TARG v(%s_%d) VAL=%g TD=%gn %s=1" % (
                    name, k, VDD / 2, t, out, k, VDD / 2, t, orr))
                meas.append(".meas tran s%s_%d TRIG v(%s_%d) VAL=%g TD=%gn %s=1 TARG v(%s_%d) VAL=%g TD=%gn %s=1" % (
                    name, k, out, k, lo, t, orr, out, k, hi, t, orr))
        deck += "\n".join(meas) + "\n.tran %gn %gn\n.end\n" % (min(T / 20, 0.05), stop)
        r = run_deck(deck, workdir, "enable_%d" % si)
        row = {key: [] for key in en_tabs}
        for k in range(len(loads)):
            for key, m in (("cell_rise", "dr"), ("cell_fall", "df"), ("rise_transition", "sr"), ("fall_transition", "sf")):
                if "%s_%d" % (m, k) not in r:
                    raise RuntimeError("%s enable slew %g load %d: %s failed (see %s)" % (cell, slew, k, m, workdir))
                row[key].append(r["%s_%d" % (m, k)] * 1e9)
        for key in en_tabs:
            en_tabs[key].append(row[key])
        # disable: z driven to 0 (a = 1) against a pull-up, then to 1 (a = 0) against a pull-down (R_PULL); the
        # delay ends when z has left the level the cell held by 10% of VDD (that level read in a first run)
        row = {key: [] for key in dis_tabs}
        for key, a_val, pull, dirn in (("cell_rise", VDD, "vdd", "RISE"), ("cell_fall", 0.0, "0", "FALL")):
            t1 = 1.0 + W
            def disable_deck(meas):
                deck = header(cell)
                deck += "ve e 0 %s\nven en 0 %s\nva a 0 %g\n" % (ramp_pwl([t1], VDD, slew), ramp_pwl([t1], 0.0, slew), a_val)
                for k, cl in enumerate(loads):
                    deck += instance(cell, info["ports"], k, lambda p: ("%s_%d" % (p, k)) if p == out else p)
                    deck += "c%d %s_%d 0 %gp\nrp%d %s_%d %s %gk\n" % (k, out, k, cl, k, out, k, pull, R_PULL)
                deck += "\n".join(meas) + "\n"
                deck += ".tran %gn %gn\n.end\n" % (min(T / 20, 0.05), t1 + T + 10 * R_PULL * max(loads) + 20)
                return deck
            r0 = run_deck(disable_deck([".meas tran v_%d FIND v(%s_%d) AT=%gn" % (k, out, k, t1 - 1) for k in range(len(loads))]),
                          workdir, "disable0_%s_%d" % (key, si))
            meas = []
            for k in range(len(loads)):
                if "v_%d" % k not in r0:
                    raise RuntimeError("%s disable level slew %g load %d failed (see %s)" % (cell, slew, k, workdir))
                cross = r0["v_%d" % k] + (0.1 if dirn == "RISE" else -0.1) * VDD
                meas.append(".meas tran d_%d TRIG v(e) VAL=%g TD=%gn FALL=1 TARG v(%s_%d) VAL=%g TD=%gn %s=1" % (
                    k, VDD / 2, t1 - 1, out, k, cross, t1, dirn))
            r = run_deck(disable_deck(meas), workdir, "disable_%s_%d" % (key, si))
            for k in range(len(loads)):
                if "d_%d" % k not in r:
                    raise RuntimeError("%s disable slew %g load %d failed (see %s)" % (cell, slew, k, workdir))
                row[key].append(r["d_%d" % k] * 1e9)
        for key in dis_tabs:
            dis_tabs[key].append(row[key])
    arcs = [{"related_pin": "a", "timing_type": "combinational", "timing_sense": "negative_unate", "tables": a_tables}]
    for pin, sense in (("e", "positive_unate"), ("en", "negative_unate")):
        arcs.append({"related_pin": pin, "timing_type": "three_state_enable", "timing_sense": sense, "tables": en_tabs})
        arcs.append({"related_pin": pin, "timing_type": "three_state_disable", "timing_sense": sense, "tables": dis_tabs})
    # output capacitance while disabled (the drains on the bus): charge drawn by a ramp on z, both values of a
    zcap = 0.0
    for a_val in (0.0, VDD):
        deck = header(cell)
        deck += "va a 0 %g\nve e 0 0\nven en 0 %g\n" % (a_val, VDD)
        deck += "vz %s 0 %s\n" % (out, ramp_pwl([1.0, 60.0], 0.0, SLEWS[MID]))
        deck += instance(cell, info["ports"], 0, lambda p: p)
        deck += ".meas tran q0 INTEG i(vz) FROM=1n TO=60n\n.meas tran q1 INTEG i(vz) FROM=60n TO=120n\n"
        deck += ".tran 0.05n 120n\n.end\n"
        r = run_deck(deck, workdir, "zcap_%d" % (a_val > 0))
        zcap = max(zcap, abs(r["q0"]) / VDD * 1e12, abs(r["q1"]) / VDD * 1e12)
    res["pins"][out] = {"arcs": arcs, "three_state": info["pins"][out]["three_state"], "capacitance": zcap}
    res["pins"]["a"] = {"capacitance": a_cap}
    # each enable with the data input that lets its transistor's channel form (a = 1 for the n side's e, a = 0 for
    # the p side's en): the larger value, as a bus select sees it with either data
    res["pins"]["e"] = {"capacitance": pin_cap(cell, info, "e", workdir, high=("a",))}
    res["pins"]["en"] = {"capacitance": pin_cap(cell, info, "en", workdir)}
    json.dump(res, open(os.path.join(workdir, "result.json"), "w"), indent=1)
    return cell

def work(args):
    cell, info = args
    try:
        return characterize(cell, info), None
    except Exception as e:
        return cell, "%s: %s" % (type(e).__name__, e)

def main():
    argv = sys.argv[1:]
    jobs = 16
    if argv[:1] == ["-j"]:
        jobs = int(argv[1]); argv = argv[2:]
    cells = load_template()
    names = argv or sorted(cells)
    failed = []
    with Pool(jobs) as pool:
        for cell, err in pool.imap_unordered(work, [(n, cells[n]) for n in names]):
            print(cell, "FAILED " + err if err else "ok", flush=True)
            if err:
                failed.append(cell)
    print("%d cells, %d failed%s" % (len(names), len(failed), (": " + " ".join(failed)) if failed else ""))

if __name__ == "__main__":
    main()
