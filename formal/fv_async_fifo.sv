// Formal harness for async_fifo.
//
// Clock model: one gclk step is the formal timestep. wr_clk and rd_clk are free
// inputs, so in each step either clock may rise, fall or hold. That covers every
// ordering of edges: any frequency ratio, phase or pause, and coincident edges.
//
// Reset model: rst_n is low in step 0 and completely free afterwards.
//
// The step 0 reset is the ONLY assumption in this file. Nothing is assumed
// about the enables, the data, the clocks or any DUT output.
//
// Sampling: clk2fflogic updates a flop in the step where its clock is first
// high, using input values from the step before. So for a rising edge in the
// current step, p_* values are pre-edge and plain values are post-edge.
`default_nettype none

module fv_async_fifo #(
    parameter int DATA_WIDTH = 2,
    parameter int DEPTH      = 4
) (
    input wire logic                  rst_n,
    input wire logic                  wr_clk,
    input wire logic                  wr_en,
    input wire logic [DATA_WIDTH-1:0] wr_data,
    input wire logic                  rd_clk,
    input wire logic                  rd_en
);
  localparam int PW = $clog2(DEPTH) + 1;  // DUT pointer width
  localparam int CW = PW + 1;             // ghost count: wide enough to see overflow
  localparam int TW = PW + 2;             // traffic totals for covers

  (* gclk *) logic gclk;

  // ---------------------------------------------------------------- DUT
  logic                        wr_full, wr_active, rd_valid, rd_empty, rd_active;
  logic [DATA_WIDTH-1:0]       rd_data;
  logic [PW-1:0]               f_wbin, f_wgray, f_rbin, f_rgray;
  logic [PW-1:0]               f_rptr_meta, f_rptr_sync, f_wptr_meta, f_wptr_sync;
  logic                        f_wr_rst_meta, f_rd_rst_meta;
  logic [DATA_WIDTH*DEPTH-1:0] f_mem;

  async_fifo #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) dut (
      .rst_n(rst_n),
      .wr_clk(wr_clk), .wr_en(wr_en), .wr_data(wr_data),
      .wr_full(wr_full), .wr_active(wr_active),
      .rd_clk(rd_clk), .rd_en(rd_en), .rd_data(rd_data), .rd_valid(rd_valid),
      .rd_empty(rd_empty), .rd_active(rd_active),
      .f_wbin(f_wbin), .f_wgray(f_wgray), .f_rbin(f_rbin), .f_rgray(f_rgray),
      .f_rptr_meta(f_rptr_meta), .f_rptr_sync(f_rptr_sync),
      .f_wptr_meta(f_wptr_meta), .f_wptr_sync(f_wptr_sync),
      .f_wr_rst_meta(f_wr_rst_meta), .f_rd_rst_meta(f_rd_rst_meta),
      .f_mem(f_mem)
  );

  // ---------------------------------------------------------------- history
  logic started = 1'b0;
  logic p_rst_n, p_wr_clk, p_rd_clk, p_wr_active, p_rd_active, p_wr_acc, p_rd_acc, p_rd_valid;
  logic [DATA_WIDTH-1:0]       p_wr_data, p_rd_data;
  logic [PW-1:0]               p_wbin, p_wgray, p_rbin, p_rgray, p_wptr_sync, p_rptr_sync;
  logic [DATA_WIDTH*DEPTH-1:0] p_mem;

  always_ff @(posedge gclk) begin
    started     <= 1'b1;
    p_rst_n     <= rst_n;
    p_wr_clk    <= wr_clk;
    p_rd_clk    <= rd_clk;
    p_wr_active <= wr_active;
    p_rd_active <= rd_active;
    p_wr_acc    <= wr_active && wr_en && !wr_full;   // the documented acceptance rule
    p_rd_acc    <= rd_active && rd_en && !rd_empty;
    p_wr_data   <= wr_data;
    p_rd_data   <= rd_data;
    p_rd_valid  <= rd_valid;
    p_wbin      <= f_wbin;
    p_wgray     <= f_wgray;
    p_rbin      <= f_rbin;
    p_rgray     <= f_rgray;
    p_wptr_sync <= f_wptr_sync;
    p_rptr_sync <= f_rptr_sync;
    p_mem       <= f_mem;
  end

  logic wr_edge, rd_edge, push, pop;
  assign wr_edge = started && wr_clk && !p_wr_clk;
  assign rd_edge = started && rd_clk && !p_rd_clk;
  assign push    = wr_edge && rst_n && p_wr_acc;
  assign pop     = rd_edge && rst_n && p_rd_acc;

  // ---------------------------------------------------------------- ghost queue
  // A shift register with a count. Entry 0 is always the oldest. It shares no
  // structure with the DUT: no pointers, no wrap bit, no Gray code. On a shared
  // edge the pop is taken from the OLD queue before the push is added.
  logic [DATA_WIDTH*DEPTH-1:0] q_r, q_pop, q;
  logic [CW-1:0]               cnt_r, cnt_pop, cnt;

  always_comb begin
    q_pop   = pop ? (q_r >> DATA_WIDTH) : q_r;
    cnt_pop = cnt_r - CW'(pop);
    q       = q_pop;
    cnt     = cnt_pop + CW'(push);
    for (int i = 0; i < DEPTH; i++)
      if (push && cnt_pop == CW'(i)) q[i*DATA_WIDTH+:DATA_WIDTH] = p_wr_data;
    if (!rst_n) begin
      q   = '0;
      cnt = '0;
    end
  end

  // Accepted-operation counters, activation counters and "local edges since the
  // other side last moved" counters (saturating at 3).
  logic [TW-1:0] nw_r, nw, nr_r, nr;
  logic [1:0]    rel_w_r, rel_w, rel_r_r, rel_r;
  logic [1:0]    since_pop_r, since_pop, since_push_r, since_push;

  always_comb begin
    nw    = nw_r + TW'(push);
    nr    = nr_r + TW'(pop);
    rel_w = rel_w_r + 2'(wr_edge && p_rst_n && rel_w_r != 2'd2);
    rel_r = rel_r_r + 2'(rd_edge && p_rst_n && rel_r_r != 2'd2);
    since_pop  = pop  ? 2'd0 : since_pop_r  + 2'(wr_edge && p_wr_active && since_pop_r  != 2'd3);
    since_push = push ? 2'd0 : since_push_r + 2'(rd_edge && p_rd_active && since_push_r != 2'd3);
    if (!rst_n) begin
      nw         = '0;
      nr         = '0;
      rel_w      = '0;
      rel_r      = '0;
      since_pop  = 2'd3;
      since_push = 2'd3;
    end
  end

  always_ff @(posedge gclk) begin
    q_r          <= q;
    cnt_r        <= cnt;
    nw_r         <= nw;
    nr_r         <= nr;
    rel_w_r      <= rel_w;
    rel_r_r      <= rel_r;
    since_pop_r  <= since_pop;
    since_push_r <= since_push;
  end

  function automatic logic onehot0(input logic [PW-1:0] x);
    onehot0 = (x & (x - 1'b1)) == '0;
  endfunction

  function automatic logic [PW-1:0] gray(input logic [PW-1:0] b);
    gray = b ^ (b >> 1);
  endfunction

  // ---------------------------------------------------------------- assumption
  always_comb if (!started) assume (!rst_n);

  // ---------------------------------------------------------------- properties
  always_comb begin
    if (started) begin
      // Reset contract
      if (!rst_n)
        a_reset_clears: assert (!wr_active && !rd_active && !wr_full && rd_empty && !rd_valid
                                && rd_data == '0 && f_wbin == '0 && f_rbin == '0
                                && f_wgray == '0 && f_rgray == '0);
      a_wr_release: assert (wr_active == (rel_w == 2'd2));
      a_rd_release: assert (rd_active == (rel_r == 2'd2));

      // Occupancy
      a_no_overflow:  assert (!push || cnt_r < CW'(DEPTH));
      a_no_underflow: assert (!pop || cnt_r != '0);
      a_count_range:  assert (cnt <= CW'(DEPTH));

      // End-to-end data and read timing
      a_data_order:  assert (!pop || (rd_valid && rd_data == q_r[DATA_WIDTH-1:0]));
      a_valid_clear: assert (!(rd_edge && !pop) || !rd_valid);
      a_valid_hold:  assert (rd_edge || !rst_n || rd_valid == p_rd_valid);
      a_data_hold:   assert (pop || !rst_n || rd_data == p_rd_data);

      // Flags are never clear when they must be set, and stale for at most
      // three local edges after the other side last moved
      a_full_safe:   assert (cnt != CW'(DEPTH) || wr_full);
      a_empty_safe:  assert (cnt != '0 || rd_empty);
      a_full_fresh:  assert (!(wr_full && since_pop == 2'd3) || cnt == CW'(DEPTH));
      a_empty_fresh: assert (!(rd_empty && since_push == 2'd3) || cnt == '0);

      // Pointers follow accepted operations and nothing else
      a_wptr_count:   assert (f_wbin == nw[PW-1:0] && f_wgray == gray(nw[PW-1:0]));
      a_rptr_count:   assert (f_rbin == nr[PW-1:0] && f_rgray == gray(nr[PW-1:0]));
      a_wr_inhibit:   assert (push || !rst_n || (f_wbin == p_wbin && f_wgray == p_wgray && f_mem == p_mem));
      a_rd_inhibit:   assert (pop || !rst_n || (f_rbin == p_rbin && f_rgray == p_rgray));
      a_wgray_onebit: assert (!rst_n || onehot0(f_wgray ^ p_wgray));
      a_rgray_onebit: assert (!rst_n || onehot0(f_rgray ^ p_rgray));
    end
  end

`ifdef HELPERS
  // ---------------------------------------------------------------- helpers
  // Extra facts that make the properties above inductive. They are asserted,
  // never assumed, so they are proved together with everything else.
  function automatic logic [PW-1:0] bin(input logic [PW-1:0] g);
    bin[PW-1] = g[PW-1];
    for (int i = PW - 2; i >= 0; i--) bin[i] = bin[i+1] ^ g[i];
  endfunction

  logic [PW-1:0] d0, d1, d2, d3, d4;
  logic [PW+2:0] span;
  always_comb begin
    // Walk forward: r-in-w(sync) -> r-in-w(meta) -> rbin -> w-in-r(sync)
    // -> w-in-r(meta) -> wbin. The whole walk must fit in DEPTH.
    d0   = bin(f_rptr_meta) - bin(f_rptr_sync);
    d1   = f_rbin - bin(f_rptr_meta);
    d2   = bin(f_wptr_sync) - f_rbin;
    d3   = bin(f_wptr_meta) - bin(f_wptr_sync);
    d4   = f_wbin - bin(f_wptr_meta);
    span = (PW+3)'(d0) + (PW+3)'(d1) + (PW+3)'(d2) + (PW+3)'(d3) + (PW+3)'(d4);

    if (started) begin
      h_chain: assert (span <= (PW+3)'(DEPTH));
      h_count: assert (cnt[PW-1:0] == f_wbin - f_rbin);
      h_full:  assert (f_wbin - bin(f_rptr_sync) != PW'(DEPTH) || wr_full);
      h_empty: assert (f_rbin != bin(f_wptr_sync) || rd_empty);
      h_wr_inactive: assert (wr_active || (f_wbin == '0 && f_rptr_meta == '0 && f_rptr_sync == '0 && !wr_full));
      h_rd_inactive: assert (rd_active || (f_rbin == '0 && f_wptr_meta == '0 && f_wptr_sync == '0
                                           && rd_empty && !rd_valid && rd_data == '0));
      h_rel_range: assert (rel_w <= 2'd2 && rel_r <= 2'd2);
      h_wr_rst: assert (f_wr_rst_meta == (rel_w != 2'd0));
      h_rd_rst: assert (f_rd_rst_meta == (rel_r != 2'd0));
      h_r2w_1:  assert (since_pop == 2'd0 || f_rptr_meta == f_rgray);
      h_r2w_2:  assert (since_pop < 2'd2 || f_rptr_sync == f_rgray);
      h_w2r_1:  assert (since_push == 2'd0 || f_wptr_meta == f_wgray);
      h_w2r_2:  assert (since_push < 2'd2 || f_wptr_sync == f_wgray);
    end
  end

  // Each occupied ghost entry equals the storage slot the DUT will read for it.
  for (genvar i = 0; i < DEPTH; i++) begin : g_entry
    logic [PW-2:0] slot;
    assign slot = f_rbin[PW-2:0] + (PW-1)'(i);
    always_comb
      if (started && CW'(i) < cnt)
        h_entry: assert (q[i*DATA_WIDTH+:DATA_WIDTH] == f_mem[slot*DATA_WIDTH+:DATA_WIDTH]);
  end
`endif

  // ---------------------------------------------------------------- covers
  // These show the harness allows real traffic, so the proofs are not vacuous.
  logic seen_full_r, seen_flush_r;  // full since reset; reset hit a nonempty FIFO
  initial seen_flush_r = 1'b0;
  always_ff @(posedge gclk) begin
    seen_full_r <= rst_n && (seen_full_r || (wr_full && cnt == CW'(DEPTH)));
    if (started && !rst_n && p_rst_n && cnt_r != '0) seen_flush_r <= 1'b1;
  end

  logic [PW-1:0] w_jump, r_jump;
  assign w_jump = f_wptr_sync ^ p_wptr_sync;
  assign r_jump = f_rptr_sync ^ p_rptr_sync;

  always_comb begin
    if (started && rst_n) begin
      c_full:          cover (wr_full && cnt == CW'(DEPTH));
      c_full_to_empty: cover (seen_full_r && rd_active && rd_empty && cnt == '0);
      c_wrap_both:     cover (nw > TW'(2*DEPTH) && nr >= TW'(2*DEPTH));
      c_same_edge:     cover (push && pop);
      c_wr_blocked:    cover (wr_edge && p_wr_active && !p_wr_acc && cnt_r == CW'(DEPTH));
      c_rd_blocked:    cover (rd_edge && p_rd_active && !p_rd_acc && cnt_r == '0);
      c_full_stale:    cover (wr_full && cnt == CW'(DEPTH - 1));
      c_empty_stale:   cover (rd_active && rd_empty && since_push == 2'd2);
      c_wr_first:      cover (wr_active && !rd_active && cnt != '0);
      c_rd_first:      cover (rd_active && !wr_active);
      c_view_skips_w:  cover (p_rd_active && !onehot0(w_jump));
      c_view_skips_r:  cover (p_wr_active && !onehot0(r_jump));
      c_flush_restart: cover (seen_flush_r && pop);
      c_back_to_back:  cover (pop && p_rd_valid);
    end
  end
endmodule

`default_nettype wire
