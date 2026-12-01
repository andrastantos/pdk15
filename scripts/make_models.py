#!/usr/bin/env python3
"""Extract the MOSIS T6BF (AMIS SCN15, the 1.5/1.6 um "ABN" process, lambda = 0.8 um, 5 V) SPICE model cards
from the wafer acceptance report (dl/abn/t6bf.txt, pdftotext -layout of dl/abn/t6bf-16umparameters.pdf)
into models/t6bf_bsim3.lib (LEVEL 49, BSIM3v3.1) and models/t6bf_level3.lib (LEVEL 3), with the models
named n and p as vsclib's netlists use them.

The report says: "T6BF SPICE LEVEL3 parameters are available for classroom instructional purposes but not
for actual IC design work." Use these models for estimates only."""
import os, re
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
text = open(os.path.join(root, "dl/abn/t6bf.txt")).read().splitlines()

def cards(level):
    out, cur = [], None
    for line in text:
        left = line[:90].rstrip() if level == 3 else line.rstrip()  # the LEVEL 3 page has a comment column
        m = re.match(r"\s*\.MODEL\s+CMOS([NP])\s+([NP]MOS)\s*\(\s*LEVEL\s*=\s*(\d+)", left)
        if m:
            cur = [] if int(m.group(3)) == level else None
            if cur is not None:
                out.append((m.group(1).lower(), m.group(2), cur))
            continue
        if cur is not None:
            if not left.strip().startswith("+"):
                cur = None
                continue
            body = left.strip()[1:].replace(")", " ")
            cur.extend(re.findall(r"([A-Z0-9]+)\s*=\s*([-+0-9.Ee]+)", body))
            if ")" in left:
                cur = None
    return out

hdr = "* MOSIS run T6BF, vendor AMIS, technology SCN15 (1.6 um drawn gate, lambda = 0.8 um), lot average Jan 12/07\n" \
      "* Source: MOSIS wafer acceptance test report, " \
      "https://users.wpi.edu/~mcneill/handouts/16umparameters.pdf\n" \
      "* \"T6BF SPICE LEVEL3 parameters are available for classroom instructional purposes\n" \
      "*  but not for actual IC design work.\"  Estimates only.\n"
for level, name in ((49, "t6bf_bsim3.lib"), (3, "t6bf_level3.lib")):
    with open(os.path.join(root, "models", name), "w") as f:
        f.write(hdr + "* SPICE %s\n" % ("BSIM3 version 3.1 (ngspice level 49 = 8)" if level == 49 else "LEVEL 3"))
        found = cards(level)
        assert len(found) == 2, (level, len(found))
        for mname, kind, params in found:
            if level == 49:
                params = [(k, v) for k, v in params if k != "LEVEL"]
            else:
                params = [(k, v) for k, v in params if k != "LEVEL"]
            f.write(".model %s %s (level=%d\n" % (mname, kind.lower(), level))
            for i in range(0, len(params), 4):
                f.write("+ " + "  ".join("%s=%s" % kv for kv in params[i:i + 4]) + "\n")
            f.write("+ )\n")
        print(name, [(m, len(p)) for m, _, p in found])
