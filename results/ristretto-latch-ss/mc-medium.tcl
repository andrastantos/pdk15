read_liberty ../../lib/vsclib_abn15_ss.lib
read_verilog netlist.v
link_design BrewV1Top
set_wire_load_model -name medium
create_clock -name clk -period 125 [get_ports clk]
# register-file latches: a latch changes only while written, and a read in that cycle takes the bypass,
# so its new value is first used one cycle later
set_multicycle_path 2 -setup -from [all_registers -level_sensitive]
set_multicycle_path 1 -hold -from [all_registers -level_sensitive]
report_checks -path_delay max -digits 2 -fields {} -format full
report_wns
report_tns
