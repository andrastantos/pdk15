read_liberty /home/tantos/brew_related/pdk_15/lib/vsclib_abn15_ss.lib
read_verilog netlist.v
link_design BrewV1Top
set_wire_load_model -name medium
create_clock -name clk -period 100 [get_ports clk]

puts "=== wire load: medium"
report_checks -path_delay max -group_path_count 1 -fields {fanout cap slew} -digits 2
report_wns
report_tns
report_clock_min_period
