#!/usr/bin/env python3
"""hier_report.py AREA_HIER_JSON [LIB]: a hierarchical resource breakdown from hier15.sh's area-hier.json.

For every module instance in the tree (from the top module down): cell area, share of the total, cells,
flip-flops, latches and transistors, each including the submodules, plus the module's own part (without the
submodules) where it has submodules. Transistors are each cell's netlist count (cells/cells.txt) times its instances.
Cell kinds: storage (flip-flops, latches), buffers/inverters, logic."""
import json, os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import liberty

K = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
js = json.load(open(sys.argv[1]))
libpath = sys.argv[2] if len(sys.argv) > 2 else os.path.join(K, "lib", "vsclib_abn15.lib")
lib = liberty.parse(open(libpath).read())
area = {c["args"][0]: float(c["attrs"]["area"]) for c in liberty.sub(lib, "cell")}
trans = {}
for line in open(os.path.join(K, "cells", "cells.txt")):
    f = line.split()
    if len(f) >= 3 and f[2].isdigit():
        trans[f[0]] = int(f[2])

mods = {k.lstrip("\\"): v.get("num_cells_by_type", {}) for k, v in js["modules"].items()}
top = js["design"].get("top") or [m for m in mods if not m.startswith(("espresso_", "ristretto_"))][0]
top = top.lstrip("\\")

def kind(c):
    if c.startswith("dfnt"): return "ff"
    if c.startswith("lant"): return "latch"
    if re.match(r"(bf1|iv1)", c): return "buf"
    return "logic"

memo = {}
def totals(m, own_only=False):
    key = (m, own_only)
    if key in memo: return memo[key]
    t = dict(area=0.0, cells=0, ff=0, latch=0, trans=0, buf=0.0, logic=0.0, store=0.0)
    for c, n in mods[m].items():
        c = c.lstrip("\\")
        if c.startswith("$"):            # $scopeinfo and other markers left by flatten: no cells
            continue
        if c in mods:
            if own_only: continue
            s = totals(c)
            for k in t: t[k] += n * s[k]
            continue
        a = area[c] * n
        t["area"] += a; t["cells"] += n; t["trans"] += trans.get(c, 0) * n
        k = kind(c)
        if k == "ff": t["ff"] += n; t["store"] += a
        elif k == "latch": t["latch"] += n; t["store"] += a
        elif k == "buf": t["buf"] += a
        else: t["logic"] += a
    memo[key] = t
    return t

total = totals(top)["area"]
rows = []
def walk(m, depth, label, count=1):
    t = totals(m)
    rows.append((depth, label, count, t))
    subs = [(c.lstrip("\\"), n) for c, n in mods[m].items() if c.lstrip("\\") in mods]
    if subs:
        rows.append((depth + 1, "(own logic)", 1, totals(m, True)))
        for c, n in sorted(subs, key=lambda x: -totals(x[0])["area"] * x[1]):
            walk(c, depth + 1, c.replace("espresso_", "").replace("ristretto_", ""), n)

walk(top, 0, top)
hdr = "%-30s %9s %6s %7s %6s %6s %8s   %s" % ("module", "mm²", "share", "cells", "ff", "latch", "transist", "storage / buf+inv / logic (mm²)")
print(hdr); print("-" * len(hdr))
for depth, label, n, t in rows:
    m = n
    name = "  " * depth + label + (" ×%d" % n if n > 1 else "")
    print("%-30s %9.3f %5.1f%% %7d %6d %6d %8d   %.2f / %.2f / %.2f" % (
        name, m * t["area"] / 1e6, 100 * m * t["area"] / total, m * t["cells"], m * t["ff"], m * t["latch"],
        m * t["trans"], m * t["store"] / 1e6, m * t["buf"] / 1e6, m * t["logic"] / 1e6))
