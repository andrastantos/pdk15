#!/bin/sh
# hier15.sh DESIGN_SV TOP OUTDIR: per-module cell area on lib/vsclib_abn15.lib with Yosys's own Verilog reader (keeps
# the hierarchy; no optimization across modules, so the total is above synth15.sh's flat area: use it for shares).
# Writes OUTDIR/area-hier.txt and area-hier.json (stat -json; a module's area includes its submodules).
set -e
export PATH=/opt/asic_tools/oss-cad-suite/bin:$PATH
K=$(cd "$(dirname "$0")/.." && pwd); LIB=$K/lib/vsclib_abn15.lib
SV=$(realpath "$1"); TOP=$2; mkdir -p "$3"; cd "$3"
yosys -q -l hier.log -p "read_liberty -lib $LIB; read_verilog -DPDK15 -sv $SV; synth -top $TOP; async2sync t:\$adff t:\$adffe t:\$aldff t:\$aldffe t:\$dffsr t:\$dffsre; dfflegalize -cell \$_DFF_P_ 01 -cell \$_DLATCH_P_ x; dfflibmap -liberty $LIB; abc -liberty $LIB -dont_use dly* -D 30000 -script \"+strash;dch;map -B 0.9;topo;stime -c;buffer -c;upsize -c;dnsize -c;stime -c\"; opt_clean; tee -q -o area-hier.txt stat -liberty $LIB; tee -q -o area-hier.json stat -json -liberty $LIB"
