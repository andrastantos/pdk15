#!/bin/sh
# synth15.sh DESIGN_SV TOP OUTDIR [PERIOD_NS] [ABC_TARGET_NS]
# Synthesize onto lib/vsclib_abn15.lib (1.5 um, 5 V) and time it with OpenSTA. DESIGN_SV is a cleaned design.sv as
# written by scratch-asic/synth.sh (no initial statements). The library's only flip-flop has no reset, so
# async2sync turns asynchronous resets into logic in front of it (dfflegalize adds the enable muxes). Delay cells
# (dly*) are not used; latches ($_DLATCH_P_) map onto lant1. Clock only (no I/O constraints): reports register-to-register timing.
# Library cells may be instantiated directly in the design (read as black boxes), selected by the macro PDK15.
# Also writes sta-hold-<wire load>.log (hold with propagated clocks) and, for designs with latches,
# latch-enables.txt (scripts/check_latch_enables.py).
# CTS=1: buffer the clock nets (scripts/clock_tree.py: every net driving more than CTS_FANOUT, default 16, clock pins,
# and the nets or INSTANCE/PIN outputs listed in CTS_NETS, comma-separated) after synthesis; netlist.v is then the
# netlist with the trees (netlist-pre-cts.v without), area.txt counts the buffers, and cts.txt lists the trees.
# EXTRA_SDC: a file of further constraints (multicycle paths, ...), added after create_clock. With latches, OpenSTA's
# report_clock_min_period ignores the paths through them: read the slack (report_wns, report_checks) at PERIOD_NS.
# ABC_TARGET_NS is passed to abc as -D (default: the period), but it has no effect: Yosys hands -D to ABC only
# through a {D} in the script, and the script below has none (checked 2026-12-01: 25, 30 and 40 ns give the same
# netlist; with `map {D}` the netlists didn't change either, as ABC's own delay estimates already meet the target). OUTDIR gets yosys.log, area.txt, netlist.v, sta-<wire load>.log.
set -e
export PATH=/opt/asic_tools/oss-cad-suite/bin:/opt/asic_tools/opensta/bin:$PATH
K=$(cd "$(dirname "$0")/.." && pwd)
LIB=${LIB:-$K/lib/vsclib_abn15.lib}      # LIB=...vsclib_abn15_ss.lib for the slow corner
SV=$(realpath "$1"); TOP=$2; OUT=$3; PERIOD=${4:-100}; TARGET=${5:-$PERIOD}
mkdir -p "$OUT"; cd "$OUT"
TPS=$(python3 -c "print(int(float('$TARGET') * 1000))")
yosys -q -m slang -l yosys.log -p "
  read_liberty -lib $LIB                # library cells instantiated in the design are black boxes (ABC leaves them alone)
  read_slang -D PDK15 $SV --top $TOP     # PDK15 selects the library cells in designs that instantiate them
  synth -top $TOP -flatten
  async2sync t:\$adff t:\$adffe t:\$aldff t:\$aldffe t:\$dffsr t:\$dffsre     # not latches: it would turn them into loops
  dfflegalize -cell \$_DFF_P_ 01 -cell \$_DLATCH_P_ x
  dfflibmap -liberty $LIB
  abc -liberty $LIB -dont_use dly* -D $TPS -script \"+strash;dch;map -B 0.9;topo;stime -c;buffer -c;upsize -c;dnsize -c;stime -c\"
  opt_clean
  setundef -zero
  splitnets
  opt_clean
  tee -o area.txt stat -liberty $LIB
  write_verilog -noattr -noexpr -nohex -nodec netlist.v
"
if [ -n "$CTS" ]; then
  mv netlist.v netlist-pre-cts.v
  python3 $K/scripts/clock_tree.py netlist-pre-cts.v $LIB netlist.v --fanout ${CTS_FANOUT:-16} --nets "$CTS_NETS" > cts.txt
  tail -1 cts.txt | sed 's/^/clock trees: /'
  yosys -q -p "read_liberty -lib $LIB; read_verilog netlist.v; hierarchy -top $TOP; tee -o area.txt stat -liberty $LIB" > /dev/null
fi
for wl in none small medium large; do
  cat > sta-$wl.tcl <<TCL
read_liberty $LIB
read_verilog netlist.v
link_design $TOP
$( [ "$wl" != none ] && echo "set_wire_load_model -name $wl" )
create_clock -name clk -period $PERIOD [get_ports clk]
$( [ -n "$EXTRA_SDC" ] && cat "$EXTRA_SDC" )
puts "=== wire load: $wl"
report_checks -path_delay max -group_path_count 1 -fields {fanout cap slew} -digits 2
report_wns
report_tns
report_clock_min_period
TCL
  timeout 1200 sta -no_init -no_splash -exit sta-$wl.tcl < /dev/null > sta-$wl.log 2>&1 || true
done
# Hold with propagated clocks (the clock's own path delays count: latch closing through gating and buffers)
for wl in none large; do
  sed -e 's/^\(create_clock .*\)$/\1\nset_propagated_clock [all_clocks]/' -e '/^report_/d' sta-$wl.tcl > sta-hold-$wl.tcl
  printf 'report_checks -path_delay min -digits 2 -group_path_count 1\nreport_worst_slack -min -digits 2\n' >> sta-hold-$wl.tcl
  timeout 1200 sta -no_init -no_splash -exit sta-hold-$wl.tcl < /dev/null > sta-hold-$wl.log 2>&1 || true
done
# Latch enables: held closed by the clock in one phase (glitch-free by construction)?
if grep -q 'lant1' netlist.v; then
  python3 $K/scripts/check_latch_enables.py netlist.v $LIB > latch-enables.txt || true
  tail -1 latch-enables.txt | sed 's/^/latch enables: /'
fi
grep -h 'worst slack' sta-hold-*.log | sed 's/^/hold (propagated clocks): /'
grep -h 'Chip area' area.txt | tail -1
grep -h 'wire load\|period_min' sta-*.log
