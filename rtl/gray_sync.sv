// Two-stage synchronizer for a Gray-coded pointer bus.
//
// Safe only because src_gray comes straight from flip-flops and changes in at
// most one bit per source clock. The implementation must also bound the skew
// between bits (see constraints/async_fifo_example.xdc).
//
// ASYNC_REG is a Vivado attribute; other tools ignore it.
`default_nettype none

module gray_sync #(
    parameter int WIDTH = 4
) (
    input  wire logic             dst_clk,
    input  wire logic             dst_rst_n,
    input  wire logic [WIDTH-1:0] src_gray,
    output      logic [WIDTH-1:0] dst_gray
`ifdef FORMAL
    ,
    output      logic [WIDTH-1:0] f_meta
`endif
);

  (* ASYNC_REG = "TRUE" *) logic [WIDTH-1:0] meta;
  (* ASYNC_REG = "TRUE" *) logic [WIDTH-1:0] sync;

  always_ff @(posedge dst_clk or negedge dst_rst_n) begin
    if (!dst_rst_n) begin
      meta <= '0;
      sync <= '0;
    end else begin
      meta <= src_gray;
      sync <= meta;
    end
  end

  assign dst_gray = sync;
`ifdef FORMAL
  assign f_meta = meta;
`endif

endmodule

`default_nettype wire
