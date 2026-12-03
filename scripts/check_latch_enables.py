#!/usr/bin/env python3
"""check_latch_enables.py NETLIST.v LIB [CLOCK[,CLOCK...]]: check that every latch's enable is glitch-free by construction.

For each latch cell (a Liberty cell with a latch group) in the flat gate-level netlist, its enable must be held at the
closed level (0) by the clock for one clock level: traced back gate by gate, each gate must have an input that is
itself held by the clock (the clock through buffers and inverters is the base case) at a value that makes the gate's
output constant over all combinations of its other inputs (checked with the cells' Liberty functions). A gate with a
held controlling input can't glitch whatever its other inputs do, so the enable can't open in that phase, whatever
the decode does. The latch can then be open only in the other phase.
CLOCK (default clk) may name several clock nets, comma-separated (a design with several clocks, e.g. gated ones:
each latch's enable must be held closed by one of them).
Prints one line per distinct enable structure and the violations; exit status 1 if any."""
import re, sys, os, itertools, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import liberty
import characterize as ch          # for parse_function

netlist, libpath = sys.argv[1:3]
clocks = set((sys.argv[3] if len(sys.argv) > 3 else "clk").split(","))

lib = liberty.parse(open(libpath).read())
cells = {}
for c in liberty.sub(lib, "cell"):
    pins = {p["args"][0]: p["attrs"] for p in liberty.sub(c, "pin")}
    latch = liberty.sub(c, "latch")
    cells[c["args"][0]] = {
        "inputs": [p for p, a in pins.items() if a.get("direction") == "input"],
        "outputs": {p: a.get("function") for p, a in pins.items() if a.get("direction") == "output"},
        "latch_enable": latch[0]["attrs"]["enable"].strip() if latch else None,
    }

text = open(netlist).read()
inst = []
for m in re.finditer(r"^\s*(\w+)\s+(\\?\S+)\s*\((.*?)\);", text, re.M | re.S):
    ctype, name, body = m.group(1), m.group(2), m.group(3)
    if ctype not in cells:
        continue
    conns = {pm.group(1): pm.group(2).strip() for pm in re.finditer(r"\.(\w+)\(([^()]*)\)", body)}
    inst.append((ctype, name, conns))
# Yosys writes plain 'assign a = b;' aliases for nets
alias = {}
for m in re.finditer(r"^\s*assign\s+(\S+)\s*=\s*(\S+)\s*;", text, re.M):
    alias[m.group(1)] = m.group(2)
def canon(n):
    seen = set()
    while n in alias and n not in seen:
        seen.add(n); n = alias[n]
    return n

driver = {}
for ctype, name, conns in inst:
    for o in cells[ctype]["outputs"]:
        if o in conns:
            driver[canon(conns[o])] = (ctype, name, conns)

def is_buf_or_inv(ctype):
    c = cells[ctype]
    if len(c["inputs"]) != 1 or len(c["outputs"]) != 1:
        return None
    f = list(c["outputs"].values())[0] or ""
    fn = ch.parse_function(f)
    a = c["inputs"][0]
    v0, v1 = fn({a: False}), fn({a: True})
    if (v0, v1) == (False, True):
        return "buf"
    if (v0, v1) == (True, False):
        return "inv"
    return None

clock_chain = {}            # net -> True if the net equals the clock, False if it is its inverse
def chain(net):
    net = canon(net)
    if net in clock_chain:
        return clock_chain[net]
    if net in clocks:
        clock_chain[net] = True
        return True
    d = driver.get(net)
    r = None
    if d:
        ctype, _, conns = d
        kind = is_buf_or_inv(ctype)
        if kind:
            src = chain(conns[cells[ctype]["inputs"][0]])
            if src is not None:
                r = src if kind == "buf" else not src
    clock_chain[net] = r
    return r

cone_memo = {}
def cone_has_clock(net, depth=0):
    net = canon(net)
    if net in cone_memo:
        return cone_memo[net]
    if net in clocks:
        return True
    d = driver.get(net)
    if not d or cells[d[0]]["latch_enable"] or depth > 200 or not re.search(r"Y|X|Z|z|y", "".join(cells[d[0]]["outputs"])):
        cone_memo[net] = False
        return False
    ctype, _, conns = d
    if ctype.startswith("dfnt"):          # flip-flop outputs are clean
        cone_memo[net] = False
        return False
    cone_memo[net] = False               # break cycles
    r = any(cone_has_clock(conns[i], depth + 1) for i in cells[ctype]["inputs"] if i in conns)
    cone_memo[net] = r
    return r

# forced(net) -> (clock level, value): while the clock is at that level, the net is held at that value by a
# controlling input, whatever the other inputs do, and so can't glitch. The clock (and buffer/inverter chains of it)
# is the base case; a gate is forced if one of its inputs is forced (for that clock level) to a value that makes the
# gate's output constant over all combinations of its other inputs. Returns {level: value} for the levels it holds.
forced_memo = {}
def forced(net, depth=0):
    net = canon(net)
    if net in forced_memo:
        return forced_memo[net]
    forced_memo[net] = {}                                  # break cycles
    pol = chain(net)
    if pol is not None:
        r = {True: pol, False: not pol}                    # the clock itself: held at its level in each phase
    else:
        r = {}
        d = driver.get(net)
        if d and not cells[d[0]]["latch_enable"] and not d[0].startswith("dfnt") and depth < 50:
            gtype, _, gconns = d
            ins = [i for i in cells[gtype]["inputs"] if i in gconns]
            fn = ch.parse_function(list(cells[gtype]["outputs"].values())[0])
            for level in (True, False):
                for i in ins:
                    fi = forced(gconns[i], depth + 1)
                    if level not in fi:
                        continue
                    others = [j for j in ins if j != i]
                    outs = {fn({**dict(zip(others, vals)), i: fi[level]})
                            for vals in itertools.product([False, True], repeat=len(others))}
                    if len(outs) == 1:
                        r[level] = outs.pop()
                        break
    forced_memo[net] = r
    return r

violations, kinds = [], collections.Counter()
n_latches = 0
for ctype, name, conns in inst:
    en = cells[ctype]["latch_enable"]
    if not en:
        continue
    n_latches += 1
    f = forced(conns[en])
    closed_levels = [lvl for lvl, v in f.items() if v is False]   # enable active high: closed at 0
    if not closed_levels:
        d = driver.get(canon(conns[en]))
        violations.append("%s %s: enable (driver %s %s) is not held closed by the clock in either phase" % (
            ctype, name, d[0] if d else "-", d[1] if d else "-"))
        continue
    lvl = closed_levels[0]
    opens = f.get(not lvl)
    kinds["%s: held closed while the clock is %s%s" % (ctype, "high" if lvl else "low",
          "" if opens is None else " (and held %s while it is %s)" % ("open" if opens else "closed", "low" if lvl else "high"))] += 1

print("%d latches checked" % n_latches)
for k, v in kinds.items():
    print("  %4d  %s" % (v, k))
for v in violations[:40]:
    print("VIOLATION " + v)
print("%d violations" % len(violations))
sys.exit(1 if violations else 0)
