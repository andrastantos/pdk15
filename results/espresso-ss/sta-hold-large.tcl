read_liberty /home/tantos/brew_related/pdk_15/lib/vsclib_abn15_ss.lib
read_verilog netlist.v
link_design BrewV1Top
set_wire_load_model -name large
create_clock -name clk -period 100 [get_ports clk]
set_propagated_clock [all_clocks]

puts "=== wire load: large"
report_checks -path_delay min -digits 2 -group_path_count 1
report_worst_slack -min -digits 2
