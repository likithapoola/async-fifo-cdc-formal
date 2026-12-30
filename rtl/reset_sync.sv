// Reset synchronizer: asynchronous assertion, synchronous release.
//
// active goes low as soon as rst_n goes low, with or without a clock. It goes
// high on the second rising clk edge after rst_n is released.
//
// ASYNC_REG is a Vivado attribute; other tools ignore it.
`default_nettype none

module reset_sync (
    input  wire logic clk,
    input  wire logic rst_n,   // asynchronous, active low
    output      logic active   // also serves as the domain's active-low reset
`ifdef FORMAL
    ,
    output      logic f_meta
`endif
);

  (* ASYNC_REG = "TRUE" *) logic meta;
  (* ASYNC_REG = "TRUE" *) logic sync;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      meta <= 1'b0;
      sync <= 1'b0;
    end else begin
      meta <= 1'b1;
      sync <= meta;
    end
  end

  assign active = sync;
`ifdef FORMAL
  assign f_meta = meta;
`endif

endmodule

`default_nettype wire
