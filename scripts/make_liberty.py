#!/usr/bin/env python3
"""Write lib/vsclib_abn15.lib from the characterization results (work/<cell>/result.json) and vsclib's template
(functions, flip-flop group, arcs). Units: ns, pF, V, um^2. Cells whose characterization failed are left out
(listed in lib/vsclib_abn15.excluded.txt with the reason from work/characterize.log)."""
import json, os, re, sys, glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import characterize as ch

LAMBDA = 0.8
TRACK_AREA = 8 * LAMBDA * 72 * LAMBDA          # um^2 per 8-lambda track of a 72-lambda cell
CELL_HEIGHT = 72 * LAMBDA                       # um
WIRE_CAP = 1.0e-4                               # pF per um (T6BF metal 1/2 at minimum width, ~0.085-0.11 fF/um)
# Wire-load models: net length for fanout 1 in cell heights, growing linearly with fanout. An assumption, not
# measured: about right for standard-cell blocks of a few thousand (small) to ~100k (large) gates in 2 metals.
WIRE_LOADS = [("small", 1.5), ("medium", 2.5), ("large", 4.0)]

def fmt(v):
    return "%.4f" % v

def table(name, tmpl, rows):
    return '      %s(%s) {\n        values( %s );\n      }\n' % (
        name, tmpl, ", \\\n                ".join('"%s"' % ", ".join(fmt(v) for v in r) for r in rows))

def main():
    cells = ch.load_template()
    results = {}
    for path in glob.glob(os.path.join(ch.WORK, "*/result.json")):
        r = json.load(open(path))
        results[r["cell"]] = r
    excluded = {}
    log = os.path.join(ch.WORK, "characterize.log")
    if os.path.exists(log):
        for line in open(log):
            m = re.match(r"(\S+) FAILED (.*)", line)
            if m:
                excluded[m.group(1)] = m.group(2)
                results.pop(m.group(1), None)
    for n in cells:
        if n not in results and n not in excluded:
            excluded[n] = "not characterized"
    drives = sorted({r["drive"] for r in results.values()})
    o = []
    libname = "vsclib_abn15" + ("" if ch.CORNER == "tt" else "_" + ch.CORNER)
    o.append('library (%s) {\n' % libname)
    o.append('  comment : "vsclib (pharosc 8.5, Graham Petley, LGPL 2.1) characterized for MOSIS T6BF (AMIS SCN15, '
             'lambda 0.8 um, 5 V) BSIM3v3.1 models with ngspice by pdk_15/scripts. Estimates only: the models are '
             'for classroom instructional purposes but not for actual IC design work (MOSIS); netlists are schematic, '
             'without extracted wiring." ;\n')
    o.append('  delay_model : table_lookup ;\n  technology (cmos) ;\n')
    o.append('  time_unit : "1ns" ;\n  voltage_unit : "1V" ;\n  current_unit : "1mA" ;\n'
             '  pulling_resistance_unit : "1kohm" ;\n  leakage_power_unit : "1nW" ;\n  capacitive_load_unit (1, pf) ;\n')
    oc = "typical" if ch.CORNER == "tt" else "slow"
    o.append('  nom_process : 1 ;\n  nom_voltage : %g ;\n  nom_temperature : %g ;\n' % (ch.VDD, ch.TEMP))
    o.append('  operating_conditions (%s) {\n    process : 1 ;\n    voltage : %g ;\n    temperature : %g ;\n'
             '    tree_type : balanced_tree ;\n  }\n  default_operating_conditions : %s ;\n' % (oc, ch.VDD, ch.TEMP, oc))
    for k in ("rise", "fall"):
        o.append('  input_threshold_pct_%s : 50 ;\n  output_threshold_pct_%s : 50 ;\n'
                 '  slew_lower_threshold_pct_%s : 10 ;\n  slew_upper_threshold_pct_%s : 90 ;\n' % (k, k, k, k))
    o.append('  slew_derate_from_library : 1.0 ;\n  default_max_transition : %g ;\n' % ch.SLEWS[-1])
    o.append('  default_input_pin_cap : 0.05 ;\n  default_output_pin_cap : 0 ;\n  default_inout_pin_cap : 0.05 ;\n'
             '  default_fanout_load : 1 ;\n  default_cell_leakage_power : 0 ;\n')
    for name, l1 in WIRE_LOADS:
        o.append('  wire_load (%s) {\n    resistance : 0 ;\n    capacitance : %g ;\n    area : 0 ;\n    slope : %g ;\n' % (
            name, WIRE_CAP, l1 * CELL_HEIGHT))
        for f in range(1, 11):
            o.append('    fanout_length (%d, %g) ;\n' % (f, l1 * CELL_HEIGHT * f))
        o.append('  }\n')
    o.append('  default_wire_load : medium ;\n  default_wire_load_mode : top ;\n')
    for d in drives:
        o.append('  lu_table_template (t_x%s) {\n    variable_1 : input_net_transition ;\n'
                 '    variable_2 : total_output_net_capacitance ;\n    index_1 ("%s") ;\n    index_2 ("%s") ;\n  }\n' % (
                     ("%g" % d).replace(".", "p"), ", ".join(fmt(s) for s in ch.SLEWS),
                     ", ".join(fmt(l * d) for l in ch.LOADS)))
    for n in sorted(results):
        r, info = results[n], cells[n]
        tmpl = "t_x" + ("%g" % r["drive"]).replace(".", "p")
        o.append('  cell (%s) {\n    area : %.2f ;\n' % (n, r["area_tracks"] * TRACK_AREA))
        if info.get("footprint"):
            o.append('    cell_footprint : %s ;\n' % info["footprint"])
        for kind in ("ff", "latch"):
            for g in info[kind]:
                o.append('    %s (%s) {\n' % (kind, ", ".join(g["args"])))
                for k, v in g["attrs"].items():
                    o.append('      %s : "%s" ;\n' % (k, v.strip()))
                o.append('    }\n')
        # setup/hold: a flip-flop's d against the rising edge of cp, a latch's d against the falling edge of e
        if info["ff"]:
            seq_clock, seq_edge, seq_data = "cp", "rising", "d"
        elif info["latch"]:
            seq_clock, seq_edge, seq_data = (info["latch"][0]["attrs"]["enable"].strip(), "falling",
                                             info["latch"][0]["attrs"]["data_in"].strip())
        else:
            seq_clock = seq_data = None
        for p, pd in info["pins"].items():
            o.append('    pin (%s) {\n      direction : %s ;\n' % (p, pd["direction"]))
            if pd["direction"] == "input":
                o.append('      capacitance : %s ;\n' % fmt(r["pins"][p]["capacitance"]))
                if pd["clock"]:
                    o.append('      clock : true ;\n')
                o.append('      max_transition : %g ;\n' % ch.SLEWS[-1])
                if p == seq_data:
                    c = r["constraints"]
                    for kind in ("setup", "hold"):
                        o.append('      timing () {\n        related_pin : "%s" ;\n        timing_type : %s_%s ;\n' % (
                            seq_clock, kind, seq_edge))
                        o.append('        rise_constraint (scalar) {\n          values ("%s") ;\n        }\n' % fmt(c[kind + "_rise"]))
                        o.append('        fall_constraint (scalar) {\n          values ("%s") ;\n        }\n      }\n' % fmt(c[kind + "_fall"]))
            else:
                func = pd["function"]
                if func and func.strip().startswith("ff(") and info["ff"]:
                    func = info["ff"][0]["args"][0]     # vsclib013.lib writes "ff(cp,d)"; Liberty wants the state IQ
                if func:
                    o.append('      function : "%s" ;\n' % func.strip())
                if pd.get("three_state"):
                    o.append('      three_state : "%s" ;\n' % pd["three_state"].strip())
                if r["pins"][p].get("capacitance") is not None:
                    o.append('      capacitance : %s ;\n' % fmt(r["pins"][p]["capacitance"]))    # a tri-state output's drains
                o.append('      max_capacitance : %s ;\n' % fmt(r["loads"][-1]))
                # merge duplicate arcs (vsclib has two conditional groups per pin for non-unate cells): worst case
                merged = {}
                for a in r["pins"][p]["arcs"]:
                    key = (a["related_pin"], a["timing_type"], a.get("timing_sense"))
                    if key in merged:
                        for t in merged[key]:
                            merged[key][t] = [[max(x, y) for x, y in zip(ra, rb)] for ra, rb in zip(merged[key][t], a["tables"][t])]
                    else:
                        merged[key] = {t: [list(row) for row in v] for t, v in a["tables"].items()}
                for (rp, tt, sense), tabs in merged.items():
                    o.append('      timing () {\n        related_pin : "%s" ;\n' % rp)
                    if tt == "combinational":
                        o.append('        timing_sense : %s ;\n' % sense)
                    else:
                        o.append('        timing_type : %s ;\n' % tt)
                        if tt.startswith("three_state"):
                            o.append('        timing_sense : %s ;\n' % sense)
                    if tt == "three_state_disable":
                        # the output stops being driven rather than transitioning: zero transitions (never the worst
                        # slew; OpenSTA warns when they are missing)
                        tabs = dict(tabs, rise_transition=[[0.0] * len(r) for r in tabs["cell_rise"]],
                                    fall_transition=[[0.0] * len(r) for r in tabs["cell_fall"]])
                    for t in ("cell_rise", "rise_transition", "cell_fall", "fall_transition"):
                        o.append(table(t, tmpl, tabs[t]).replace("\n      ", "\n        ").replace("      " + t, "        " + t, 1))
                    o.append('      }\n')
            o.append('    }\n')
        o.append('  }\n')
    o.append('}\n')
    os.makedirs(os.path.join(ROOT, "lib"), exist_ok=True)
    open(os.path.join(ROOT, "lib", libname + ".lib"), "w").write("".join(o))
    with open(os.path.join(ROOT, "lib", libname + ".excluded.txt"), "w") as f:
        for n in sorted(excluded):
            f.write("%s: %s\n" % (n, excluded[n]))
    print("%d cells written, %d excluded" % (len(results), len(excluded)))

if __name__ == "__main__":
    main()
