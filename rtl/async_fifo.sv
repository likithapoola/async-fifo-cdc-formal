// Dual-clock FIFO with Gray-coded pointer crossings.
//
//   write accepted: rising wr_clk with wr_active && wr_en && !wr_full
//   read accepted:  rising rd_clk with rd_active && rd_en && !rd_empty
//
// An accepted read updates rd_data and raises rd_valid after that same edge.
// wr_full and rd_empty are conservative: they may stay set for a few local
// clocks after the other side makes progress, but they are never clear when the
// FIFO is really full or really empty. See docs/SPEC.md for the full contract.
`default_nettype none

module async_fifo #(
    parameter int DATA_WIDTH = 16,  // >= 1
    parameter int DEPTH      = 8    // power of two, >= 4
) (
    input  wire logic                  rst_n,      // common, asynchronous, active low

    input  wire logic                  wr_clk,
    input  wire logic                  wr_en,
    input  wire logic [DATA_WIDTH-1:0] wr_data,
    output      logic                  wr_full,
    output      logic                  wr_active,

    input  wire logic                  rd_clk,
    input  wire logic                  rd_en,
    output      logic [DATA_WIDTH-1:0] rd_data,
    output      logic                  rd_valid,
    output      logic                  rd_empty,
    output      logic                  rd_active
`ifdef FORMAL
    // Observation only; used by the inductive helper invariants in formal/.
    ,
    output      logic [$clog2(DEPTH):0]       f_wbin, f_wgray, f_rbin, f_rgray,
    output      logic [$clog2(DEPTH):0]       f_rptr_meta, f_rptr_sync,
    output      logic [$clog2(DEPTH):0]       f_wptr_meta, f_wptr_sync,
    output      logic                         f_wr_rst_meta, f_rd_rst_meta,
    output      logic [DATA_WIDTH*DEPTH-1:0]  f_mem
`endif
);

  // --------------------------------------------------------------------------
  // Configuration checks
  // --------------------------------------------------------------------------
  if (DATA_WIDTH < 1) begin : g_bad_width
    $error("async_fifo: DATA_WIDTH must be at least 1");
  end
  if (DEPTH < 4 || (DEPTH & (DEPTH - 1)) != 0) begin : g_bad_depth
    $error("async_fifo: DEPTH must be a power of two and at least 4");
  end

  // Falling back to 2 for a rejected depth keeps the error above the only one.
  localparam int ADDR_W = (DEPTH < 4) ? 2 : $clog2(DEPTH);
  localparam int PTR_W  = ADDR_W + 1;  // one extra wrap bit

  // In Gray code, "exactly DEPTH apart" means the top two bits differ and all
  // lower bits match. As a mask this is correct for every PTR_W >= 2.
  localparam logic [PTR_W-1:0] FULL_MASK = {2'b11, {(PTR_W - 2) {1'b0}}};

  function automatic logic [PTR_W-1:0] bin2gray(input logic [PTR_W-1:0] b);
    bin2gray = b ^ (b >> 1);  // Yosys's built-in frontend has no 'return'
  endfunction

  // --------------------------------------------------------------------------
  // Reset release, one synchronizer per domain
  // --------------------------------------------------------------------------
  reset_sync u_wr_rst (
      .clk(wr_clk), .rst_n(rst_n), .active(wr_active)
`ifdef FORMAL
      , .f_meta(f_wr_rst_meta)
`endif
  );
  reset_sync u_rd_rst (
      .clk(rd_clk), .rst_n(rst_n), .active(rd_active)
`ifdef FORMAL
      , .f_meta(f_rd_rst_meta)
`endif
  );

  // --------------------------------------------------------------------------
  // Pointers and crossings
  // --------------------------------------------------------------------------
  logic [PTR_W-1:0] wbin, wgray, wbin_next, wgray_next;
  logic [PTR_W-1:0] rbin, rgray, rbin_next, rgray_next;
  logic [PTR_W-1:0] rgray_in_wr;  // read pointer as seen by the write domain
  logic [PTR_W-1:0] wgray_in_rd;  // write pointer as seen by the read domain

  gray_sync #(.WIDTH(PTR_W)) u_r2w (
      .dst_clk(wr_clk), .dst_rst_n(wr_active), .src_gray(rgray), .dst_gray(rgray_in_wr)
`ifdef FORMAL
      , .f_meta(f_rptr_meta)
`endif
  );
  gray_sync #(.WIDTH(PTR_W)) u_w2r (
      .dst_clk(rd_clk), .dst_rst_n(rd_active), .src_gray(wgray), .dst_gray(wgray_in_rd)
`ifdef FORMAL
      , .f_meta(f_wptr_meta)
`endif
  );

  // --------------------------------------------------------------------------
  // Write domain
  // --------------------------------------------------------------------------
  logic wr_accept;
  assign wr_accept  = wr_active && wr_en && !wr_full;
  assign wbin_next  = wbin + PTR_W'(wr_accept);
  assign wgray_next = bin2gray(wbin_next);

  always_ff @(posedge wr_clk or negedge wr_active) begin
    if (!wr_active) begin
      wbin    <= '0;
      wgray   <= '0;
      wr_full <= 1'b0;
    end else begin
      wbin    <= wbin_next;
      wgray   <= wgray_next;
      wr_full <= (wgray_next == (rgray_in_wr ^ FULL_MASK));
    end
  end

  // --------------------------------------------------------------------------
  // Read domain
  // --------------------------------------------------------------------------
  logic                  rd_accept;
  logic [DATA_WIDTH-1:0] mem_rdata;
  assign rd_accept  = rd_active && rd_en && !rd_empty;
  assign rbin_next  = rbin + PTR_W'(rd_accept);
  assign rgray_next = bin2gray(rbin_next);

  always_ff @(posedge rd_clk or negedge rd_active) begin
    if (!rd_active) begin
      rbin     <= '0;
      rgray    <= '0;
      rd_empty <= 1'b1;
      rd_valid <= 1'b0;
      rd_data  <= '0;
    end else begin
      rbin     <= rbin_next;
      rgray    <= rgray_next;
      rd_empty <= (rgray_next == wgray_in_rd);
      rd_valid <= rd_accept;
      if (rd_accept) rd_data <= mem_rdata;
    end
  end

  // --------------------------------------------------------------------------
  // Storage
  // --------------------------------------------------------------------------
  fifo_mem #(.DATA_WIDTH(DATA_WIDTH), .ADDR_WIDTH(ADDR_W)) u_mem (
      .wclk (wr_clk),
      .we   (wr_accept),
      .waddr(wbin[ADDR_W-1:0]),
      .wdata(wr_data),
      .raddr(rbin[ADDR_W-1:0]),
      .rdata(mem_rdata)
`ifdef FORMAL
      ,
      .f_mem(f_mem)
`endif
  );

`ifdef FORMAL
  assign f_wbin      = wbin;
  assign f_wgray     = wgray;
  assign f_rbin      = rbin;
  assign f_rgray     = rgray;
  assign f_rptr_sync = rgray_in_wr;
  assign f_wptr_sync = wgray_in_rd;
`endif

endmodule

`default_nettype wire
