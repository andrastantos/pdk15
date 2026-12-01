read_liberty ../../lib/vsclib_abn15_ss.lib
read_verilog netlist.v
link_design BrewV1Top
set_wire_load_model -name medium
create_clock -name clk -period 125 [get_ports clk]
report_checks -path_delay max -digits 2 -fields {} -format full
report_wns
report_tns
