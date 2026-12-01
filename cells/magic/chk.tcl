# DRC and extraction of a custom cell, in cells/magic:
#   magic -dnull -noconsole -T ../../dl/pharosc/pharosc-8.5/magic/etc/pharosc.tech chk.tcl
# (vsclib's rules, DRC style pharosc200(1um-vsclib); the cell must be selected, or drc check checks nothing).
# Writes <cell>.ext and <cell>.spice; compare the transistors with cells/custom/<cell>.spi.
load ivt1v0x05
select top cell
puts "bbox: [box values]"
drc check
drc catchup
puts "DRC total: [drc list count total]"
foreach e [drc listall why] { puts "DRC: $e" }
extract all
ext2spice lvs
ext2spice
quit -noprompt
