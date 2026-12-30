// Simple dual-port storage: synchronous write, combinational read.
//
// The FIFO registers rdata in the read clock domain, so the FIFO's read latency
// is one rd_clk edge. This style infers LUT RAM plus output flip-flops. The
// array is not reset; pointer reset alone makes old contents unreachable.
//
// wclk launches the array and rd_clk captures rdata, so this path is a clock
// domain crossing with no synchronizer of its own. It is safe because the read
// side only selects entries it owns (docs/SPEC.md, "Entry ownership").
`default_nettype none

module fifo_mem #(
    parameter int DATA_WIDTH = 16,
    parameter int ADDR_WIDTH = 3
) (
    input  wire logic                  wclk,
    input  wire logic                  we,
    input  wire logic [ADDR_WIDTH-1:0] waddr,
    input  wire logic [DATA_WIDTH-1:0] wdata,
    input  wire logic [ADDR_WIDTH-1:0] raddr,
    output      logic [DATA_WIDTH-1:0] rdata
`ifdef FORMAL
    ,
    output      logic [(DATA_WIDTH << ADDR_WIDTH)-1:0] f_mem
`endif
);

  (* ram_style = "distributed" *) logic [DATA_WIDTH-1:0] mem [0:(1 << ADDR_WIDTH)-1];

  always_ff @(posedge wclk) begin
    if (we) mem[waddr] <= wdata;
  end

  assign rdata = mem[raddr];

`ifdef FORMAL
  for (genvar i = 0; i < (1 << ADDR_WIDTH); i++) begin : g_f_mem
    assign f_mem[i*DATA_WIDTH+:DATA_WIDTH] = mem[i];
  end
`endif

endmodule

`default_nettype wire
