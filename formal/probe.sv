// Formal capability probe: the smallest design that needs multiclock support.
//
// A 2-bit Gray counter in clk_a crosses into clk_b through two flip-flops. It
// checks the frontend, clk2fflogic, the solver, induction, cover, and (with
// PROBE_BUG) that a false property really is refuted.
`default_nettype none

module probe (
    input wire logic clk_a,
    input wire logic clk_b,
    input wire logic rst_n
);
  (* gclk *) logic gclk;

  logic [1:0] bin, gray, meta, sync;
  logic [1:0] bin_next;
  assign bin_next = bin + 2'd1;

  always_ff @(posedge clk_a or negedge rst_n)
    if (!rst_n) begin
      bin  <= '0;
      gray <= '0;
    end else begin
      bin <= bin_next;
`ifdef PROBE_BUG
      gray <= bin_next;  // binary, not Gray: two bits change on 01->10
`else
      gray <= bin_next ^ (bin_next >> 1);
`endif
    end

  always_ff @(posedge clk_b or negedge rst_n)
    if (!rst_n) {sync, meta} <= '0;
    else {sync, meta} <= {meta, gray};

  // One gclk step is the formal timestep. The clocks are free inputs.
  logic       started = 1'b0;
  logic       p_rst_n, p_clk_a, p_clk_b;
  logic [1:0] p_gray;
  always_ff @(posedge gclk) begin
    started <= 1'b1;
    p_rst_n <= rst_n;
    p_clk_a <= clk_a;
    p_clk_b <= clk_b;
    p_gray  <= gray;
  end

  always_comb begin
`ifndef PROBE_BUG
    // Helper: induction starts from an arbitrary state, so it must be told that
    // the two registers agree. Without this line "prove" returns UNKNOWN.
    a_linked: assert (gray == (bin ^ (bin >> 1)));
`endif
    if (!started) assume (!rst_n);
    if (started && rst_n && p_rst_n) begin
      a_one_bit:    assert ((gray ^ p_gray) != 2'b11);
      a_needs_edge: assert (gray == p_gray || (clk_a && !p_clk_a));
    end
    c_coincident: cover (started && rst_n && clk_a && !p_clk_a && clk_b && !p_clk_b && sync == 2'b10);
    c_clk_b_only: cover (started && rst_n && !clk_a && clk_b && !p_clk_b && sync == 2'b11);
  end
endmodule

`default_nettype wire
