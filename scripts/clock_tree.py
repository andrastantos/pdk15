#!/usr/bin/env python3
"""clock_tree.py NETLIST.v LIB OUT.v [--fanout K] [--buffers CELL,...] [--load-ratio R] [--wire-load NAME]
[--nets NET_OR_PIN,...]: a minimal clock tree
insertion on a flat gate-level netlist (Yosys write_verilog), since this flow has no clock tree synthesis.

Clock nets: every net that drives more than K clock pins (a flip-flop's clock, a latch's enable: from the Liberty
file), and the nets named in --nets (a net name, or INSTANCE/PIN for the net on an instance's pin, e.g.
gate_b.u_and/z: a clock that drives only gates, such as a latch window clock into its enable ANDs). Each clock net
with more than K sinks (every input pin on it) gets a balanced buffer tree: the sinks are split into
ceil(n/K) groups of equal size, each driven by one buffer, and the buffers again, until the root drives at most K.
Every sink of a net is the same number of buffers from its root, so the tree has no structural skew (the wire-load
model makes all nets of equal fanout equally loaded). The groups follow the sinks' names (the net a sink cell drives),
which follow the design's hierarchy: a stand-in for placement locality. Each buffer is the smallest of --buffers
(default bf1v0x2/4/8/12) whose maximum output load is at least its load (input pins plus the wire-load model's
capacitance for that fanout, --wire-load, default large) divided by R (default 0.25): a fast edge, not just a legal one.

Prints one line per tree (net, sinks, levels, buffers) and the added area; exit status 0."""
import re, sys, os, math, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import liberty

ap = argparse.ArgumentParser()
ap.add_argument("netlist"); ap.add_argument("lib"); ap.add_argument("out")
ap.add_argument("--fanout", type=int, default=16)
ap.add_argument("--buffers", default="bf1v0x2,bf1v0x4,bf1v0x8,bf1v0x12")
ap.add_argument("--load-ratio", type=float, default=0.25)
ap.add_argument("--wire-load", default="large")
ap.add_argument("--nets", default="")
a = ap.parse_args()
K = a.fanout

lib = liberty.parse(open(a.lib).read())
cells = {}
for c in liberty.sub(lib, "cell"):
    pins = {p["args"][0]: p["attrs"] for p in liberty.sub(c, "pin")}
    latch = liberty.sub(c, "latch")
    clock_pins = {p for p, at in pins.items() if str(at.get("clock", "")).strip() == "true"}
    if latch:
        clock_pins.add(latch[0]["attrs"]["enable"].strip().strip('"'))
    cells[c["args"][0]] = {
        "inputs": [p for p, at in pins.items() if at.get("direction") == "input"],
        "outputs": [p for p, at in pins.items() if at.get("direction") == "output"],
        "clock": clock_pins,
        "area": float(c["attrs"].get("area", 0)),
        "cap": {p: float(at.get("capacitance", 0)) for p, at in pins.items() if at.get("direction") == "input"},
        "max_cap": max([float(at.get("max_capacitance", 0)) for p, at in pins.items()
                        if at.get("direction") == "output"] or [0]),
    }
bufs = a.buffers.split(",")
for b in bufs:
    assert b in cells and len(cells[b]["inputs"]) == 1 and len(cells[b]["outputs"]) == 1, b
bufs.sort(key=lambda b: cells[b]["max_cap"])
# the wire-load model's capacitance for a net of fanout n (pF), as OpenSTA computes it: length from the
# fanout_length table (extrapolated with the slope), times the capacitance per unit length
wl = [w for w in liberty.sub(lib, "wire_load") if w["args"][0] == a.wire_load]
assert wl, a.wire_load
wl = wl[0]
wl_cap, wl_slope = float(wl["attrs"]["capacitance"]), float(wl["attrs"]["slope"])
wl_len = {}
for name, args in wl["complex"]:
    if name == "fanout_length":
        wl_len[int(float(args[0]))] = float(args[1])
def wire_cap(n):
    if n in wl_len:
        return wl_len[n] * wl_cap
    top = max(wl_len) if wl_len else 0
    return ((wl_len[top] if top else 0) + (n - top) * wl_slope) * wl_cap
def pick(load):
    """the smallest buffer whose maximum load covers `load` by the ratio (a fast edge, not just a legal one)"""
    for b in bufs:
        if load <= a.load_ratio * cells[b]["max_cap"]:
            return b
    return bufs[-1]

text = open(a.netlist).read()
inst = []                  # (ctype, name, conns, body span)
for m in re.finditer(r"^(\s*)(\w+)\s+(\\?\S+)\s*\((.*?)\);", text, re.M | re.S):
    ctype = m.group(2)
    if ctype not in cells:
        continue
    conns = {pm.group(1): pm.group(2).strip() for pm in re.finditer(r"\.(\w+)\(([^()]*)\)", m.group(4))}
    inst.append([ctype, m.group(3), conns, m.span(4)])
alias = {}
for m in re.finditer(r"^\s*assign\s+(\S+)\s*=\s*(\S+)\s*;", text, re.M):
    alias[m.group(1)] = m.group(2)
def canon(n):
    seen = set()
    while n in alias and n not in seen:
        seen.add(n); n = alias[n]
    return n

sinks, nclock = {}, {}
for i, (ctype, name, conns, _) in enumerate(inst):
    for p in cells[ctype]["inputs"]:
        if p in conns:
            n = canon(conns[p])
            sinks.setdefault(n, []).append((i, p))
            if p in cells[ctype]["clock"]:
                nclock[n] = nclock.get(n, 0) + 1

roots = [n for n, c in nclock.items() if c > K]
for spec in filter(None, a.nets.split(",")):
    if "/" in spec:
        iname, pin = spec.rsplit("/", 1)
        hits = [x for x in inst if x[1].lstrip("\\") == iname]
        if not hits or pin not in hits[0][2]:
            sys.exit("clock_tree.py: no pin %s" % spec)
        n = canon(hits[0][2][pin])
    else:
        n = canon(spec if spec in sinks else "\\" + spec + " ")
        if n not in sinks:
            sys.exit("clock_tree.py: no net %s" % spec)
    if n not in roots:
        roots.append(n)

def key(s):
    ctype, name, conns, _ = inst[s[0]]
    outs = [conns[o] for o in cells[ctype]["outputs"] if o in conns]
    return (outs[0] if outs else name).lstrip("\\")

new_conn = {}              # (instance index, pin) -> new net
new_cells = []             # (buffer name, in net, out net)
uid = [0]
def fresh():
    uid[0] += 1
    return "cts_n%d" % uid[0], "cts_b%d" % uid[0]

report = []
for root in roots:
    ss = sorted(sinks.get(root, []), key=key)
    if len(ss) <= K:
        continue
    level, nodes = 0, [("sink", s) for s in ss]
    while len(nodes) > K:
        level += 1
        m = math.ceil(len(nodes) / K)
        groups = [nodes[len(nodes) * g // m:len(nodes) * (g + 1) // m] for g in range(m)]
        nxt = []
        for grp in groups:
            net, bname = fresh()
            for kind, x in grp:
                if kind == "sink":
                    new_conn[x] = net
                else:
                    x[1] = net          # a buffer of the level below: its input
            load = wire_cap(len(grp)) + sum(
                cells[inst[x[0]][0]]["cap"][x[1]] if kind == "sink" else cells[x[3]]["cap"][cells[x[3]]["inputs"][0]]
                for kind, x in grp)
            b = [bname, None, net, pick(load)]
            new_cells.append(b)
            nxt.append(("buf", b))
        nodes = nxt
    for kind, x in nodes:              # the top level hangs off the root
        x[1] = root
    report.append((root, len(ss), level))

# rewrite the instances' connections
out, pos = [], 0
by_inst = {}
for (i, p), n in new_conn.items():
    by_inst.setdefault(i, {})[p] = n
for i in sorted(by_inst):
    span = inst[i][3]
    body = text[span[0]:span[1]]
    for p, n in by_inst[i].items():
        body, k = re.subn(r"\.%s\(([^()]*)\)" % p, ".%s(%s)" % (p, n), body)
        assert k == 1, (inst[i][1], p)
    out.append(text[pos:span[0]]); out.append(body); pos = span[1]
out.append(text[pos:])
text2 = "".join(out)
decl = "".join("  wire %s;\n" % b[2] for b in new_cells)
def vname(n):
    return n + " " if n.startswith("\\") else n     # an escaped identifier ends at white space
insts = "".join("  %s %s (\n    .%s(%s),\n    .%s(%s)\n  );\n" % (
    b[3], b[0], cells[b[3]]["inputs"][0], vname(b[1]), cells[b[3]]["outputs"][0], b[2]) for b in new_cells)
k = text2.rindex("endmodule")
text2 = text2[:k] + decl + insts + text2[k:]
open(a.out, "w").write(text2)

children = {}
for b in new_cells:
    children.setdefault(b[1], []).append(b)
def tree(net):
    return [b for c in children.get(net, []) for b in [c] + tree(c[2])]
for root, n, level in report:
    t = tree(root)
    print("tree %-28s %5d sinks, %d level%s, %3d buffers (%s)" % (root.strip(), n, level, "" if level == 1 else "s", len(t),
          " ".join("%dx %s" % (sum(1 for b in t if b[3] == c), c) for c in bufs if any(b[3] == c for b in t))))
print("%d buffers, %.0f um^2 added" % (len(new_cells), sum(cells[b[3]]["area"] for b in new_cells)))
