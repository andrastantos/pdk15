#!/usr/bin/env python3
"""Scale vsclib's schematic netlists (pharosc 8.5, xcircuit/subckt/vsclib: Mead-Conway lambda = 1 um, L = 2 lambda,
diffusion areas and perimeters estimated from 5-lambda source/drain regions) to the ABN process, lambda = 0.8 um:
lengths and perimeters (numbers with a u suffix) x 0.8, areas (the p constant in ad/as, um^2) x 0.64. The netlists
have no extracted wiring capacitance. Also copies pdk_15's own cells (cells/custom/*.spi). Writes cells/spice/<cell>.spi and cells/cells.txt (cell, ports, transistors)."""
import os, re, glob
LAMBDA = 0.8
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = os.path.join(root, "dl/pharosc/pharosc-8.5/xcircuit/subckt/vsclib")
out = os.path.join(root, "cells/spice")
os.makedirs(out, exist_ok=True)

def scale(m):
    v, unit = float(m.group(1)), m.group(2)
    f = LAMBDA if unit == "u" else LAMBDA * LAMBDA
    return "%g%s" % (v * f, unit)

index = []
for path in sorted(glob.glob(os.path.join(src, "*.spi"))):
    name = os.path.basename(path)[:-4]
    lines, ports, ntr = [], None, 0
    for line in open(path):
        s = line.rstrip("\n")
        if s.lower().startswith(".subckt"):
            ports = s.split()[2:]
        elif re.match(r"^\s*m", s, re.I):
            ntr += 1
            s = re.sub(r"(?<![A-Za-z_])([0-9]*\.?[0-9]+)([up])(?![A-Za-z])", scale, s)
        lines.append(s)
    assert ports, path
    with open(os.path.join(out, name + ".spi"), "w") as f:
        f.write("* %s: vsclib (pharosc 8.5, LGPL 2.1) scaled to lambda = %g um\n" % (name, LAMBDA))
        f.write("\n".join(lines) + "\n")
    index.append("%s %s %d" % (name, ",".join(ports), ntr))
# pdk_15's own cells (cells/custom/<cell>.spi: already at lambda = 0.8 um, see cells/custom/custom.lib)
for path in sorted(glob.glob(os.path.join(root, "cells/custom/*.spi"))):
    name = os.path.basename(path)[:-4]
    text = open(path).read()
    ports = re.search(r"^\.subckt\s+\S+\s+(.*)$", text, re.M | re.I).group(1).split()
    ntr = len(re.findall(r"^\s*m", text, re.M | re.I))
    open(os.path.join(out, name + ".spi"), "w").write(text)
    index.append("%s %s %d" % (name, ",".join(ports), ntr))
open(os.path.join(root, "cells/cells.txt"), "w").write("\n".join(index) + "\n")
print(len(index), "cells")
