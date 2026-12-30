# EXAMPLE ONLY. Vivado was not available, so this file has never been run.
# No Vivado synthesis, placement, timing or CDC report exists for this design.
#
# Assumes the FIFO is instance u_fifo, wr_clk is 100 MHz and rd_clk is 71.4 MHz.
# Edit the names and periods, then confirm every get_* matches what you expect.
# The "_reg" suffix is Vivado's usual register naming.

set WR_PERIOD 10.000
set RD_PERIOD 14.000
set MIN_PERIOD [expr {min($WR_PERIOD, $RD_PERIOD)}]

create_clock -name wr_clk -period $WR_PERIOD [get_ports wr_clk]
create_clock -name rd_clk -period $RD_PERIOD [get_ports rd_clk]

# Do NOT add set_clock_groups -asynchronous between these clocks. It takes
# precedence over set_max_delay, so the bounds below would be silently ignored.

# ---- Gray pointers: bounded delay and bounded skew between bits ------------
# Skew below one source period means one capture edge can never mix bits from
# two different pointer updates. The smaller of the two periods is conservative.
set w2r_src [get_cells u_fifo/wgray_reg[*]]
set w2r_dst [get_cells u_fifo/u_w2r/meta_reg[*]]
set r2w_src [get_cells u_fifo/rgray_reg[*]]
set r2w_dst [get_cells u_fifo/u_r2w/meta_reg[*]]

set_max_delay -datapath_only -from $w2r_src -to $w2r_dst $WR_PERIOD
set_max_delay -datapath_only -from $r2w_src -to $r2w_dst $RD_PERIOD
set_bus_skew  -from $w2r_src -to $w2r_dst $MIN_PERIOD
set_bus_skew  -from $r2w_src -to $r2w_dst $MIN_PERIOD

# ---- Storage read: written in wr_clk, captured in rd_clk --------------------
# Functionally stable long before it is read (docs/SPEC.md, "Entry ownership"),
# but the delay still needs a bound. One read period is conservative.
set_max_delay -datapath_only -from [get_clocks wr_clk] \
    -to [get_cells u_fifo/rd_data_reg[*]] $RD_PERIOD

# ---- Reset: asynchronous assertion into the reset synchronizers only --------
# Release into the pointer flops comes from the synchronizer output and stays
# timed as an ordinary recovery/removal path.
set_false_path -to [get_pins {u_fifo/u_wr_rst/*_reg/CLR u_fifo/u_rd_rst/*_reg/CLR}]

# ASYNC_REG is set in the RTL on every synchronizer stage.

# After implementation, review:
#   report_cdc -details
#   report_bus_skew          (not included in report_timing_summary)
#   report_timing_summary
#   report_exceptions -ignored
#   report_synchronizer_mtbf (UltraScale and later)
