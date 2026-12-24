// Generated passive monitor. Supply a sampling clock and a synchronous reset.
// Rising edge: sample the old state, inputs and outputs. Falling edge: check the update.
`default_nettype none
module ps_ApbSlave_monitor(
  input wire clk,
  input wire rst,
  input wire i_psel,
  input wire i_penable,
  input wire i_pwrite,
  input wire [31:0] i_paddr,
  input wire [31:0] i_pwdata,
  input wire i_peripheral_is_ready,
  input wire o_pready,
  input wire o_pslverr,
  input wire [31:0] o_prdata,
  input wire [31:0] s_control_register,
  input wire [31:0] s_scratch_register
);
  reg sampled = 0;
  reg initialized = 0;
  reg reset_seen;
  integer step = 0;
  reg sample_i_psel;
  reg sample_i_penable;
  reg sample_i_pwrite;
  reg [31:0] sample_i_paddr;
  reg [31:0] sample_i_pwdata;
  reg sample_i_peripheral_is_ready;
  reg sample_o_pready;
  reg sample_o_pslverr;
  reg [31:0] sample_o_prdata;
  reg [31:0] sample_s_control_register;
  reg [31:0] sample_s_scratch_register;
  always @(posedge clk) begin
    sampled <= 1'b1;
    reset_seen <= rst;
    sample_i_psel <= i_psel;
    sample_i_penable <= i_penable;
    sample_i_pwrite <= i_pwrite;
    sample_i_paddr <= i_paddr;
    sample_i_pwdata <= i_pwdata;
    sample_i_peripheral_is_ready <= i_peripheral_is_ready;
    sample_o_pready <= o_pready;
    sample_o_pslverr <= o_pslverr;
    sample_o_prdata <= o_prdata;
    sample_s_control_register <= s_control_register;
    sample_s_scratch_register <= s_scratch_register;
  end
  integer hits_3 = 0;
  integer hits_4 = 0;
  integer hits_5 = 0;
  integer hits_6 = 0;
  integer hits_7 = 0;
  integer hits_8 = 0;
  integer hits_9 = 0;
  integer hits_10 = 0;
  integer hits_11 = 0;
  integer hits_12 = 0;
  integer hits_13 = 0;
  wire t_0 = sample_i_psel & sample_i_penable;
  wire t_1 = sample_i_paddr == 32'd0;
  wire t_2 = sample_i_paddr == 32'd4;
  wire t_3 = t_1 | t_2;
  wire t_4 = sample_o_pready & sample_i_pwrite;
  wire t_5 = t_4 & t_3;
  wire t_6 = ~sample_i_pwrite;
  wire t_7 = sample_o_pready & t_6;
  wire t_8 = t_7 & t_3;
  wire t_9 = sample_i_psel & sample_i_penable;
  wire t_10 = t_9 & sample_i_peripheral_is_ready;
  wire t_11 = sample_o_pready == t_10;
  wire t_12 = sample_i_psel & sample_i_penable;
  wire t_13 = t_12 & sample_o_pready;
  wire t_14 = sample_i_paddr != 32'd0;
  wire t_15 = t_13 & t_14;
  wire t_16 = sample_i_paddr != 32'd4;
  wire t_17 = t_15 & t_16;
  wire t_18 = sample_o_pslverr == t_17;
  wire t_19 = s_control_register == sample_i_pwdata;
  wire t_20 = sample_i_psel & sample_i_penable;
  wire t_21 = t_20 & sample_o_pready;
  wire t_22 = t_21 & sample_i_pwrite;
  wire t_23 = sample_i_paddr == 32'd0;
  wire t_24 = t_22 & t_23;
  wire t_25 = s_scratch_register == sample_i_pwdata;
  wire t_26 = sample_i_psel & sample_i_penable;
  wire t_27 = t_26 & sample_o_pready;
  wire t_28 = t_27 & sample_i_pwrite;
  wire t_29 = sample_i_paddr == 32'd4;
  wire t_30 = t_28 & t_29;
  wire t_31 = s_control_register == sample_s_control_register;
  wire t_32 = sample_o_pready & sample_i_pwrite;
  wire t_33 = sample_i_paddr == 32'd0;
  wire t_34 = t_32 & t_33;
  wire t_35 = ~t_34;
  wire t_36 = s_scratch_register == sample_s_scratch_register;
  wire t_37 = sample_o_pready & sample_i_pwrite;
  wire t_38 = sample_i_paddr == 32'd4;
  wire t_39 = t_37 & t_38;
  wire t_40 = ~t_39;
  wire t_41 = sample_o_prdata == sample_s_control_register;
  wire t_42 = ~sample_i_pwrite;
  wire t_43 = sample_o_pready & t_42;
  wire t_44 = sample_i_paddr == 32'd0;
  wire t_45 = t_43 & t_44;
  wire t_46 = sample_o_prdata == sample_s_scratch_register;
  wire t_47 = ~sample_i_pwrite;
  wire t_48 = sample_o_pready & t_47;
  wire t_49 = sample_i_paddr == 32'd4;
  wire t_50 = t_48 & t_49;
  wire t_51 = sample_o_prdata == 32'd0;
  wire t_52 = ~t_8;
  wire t_53 = ~sample_o_pready;
  wire t_54 = t_0 & t_53;
  wire t_55 = t_54 & sample_i_pwrite;
  wire t_56 = sample_o_prdata != 32'd0;
  wire t_57 = t_8 & t_56;
  wire t_58 = sample_o_pslverr & sample_i_pwrite;
  wire t_59 = ~sample_i_pwrite;
  wire t_60 = sample_o_pslverr & t_59;
  always @(negedge clk) begin
    if (sampled) begin
      if (reset_seen === 1'b1) begin
        initialized = 1'b1;
        step = 0;
        if ((s_control_register == 32'd0) !== 1'b1) $fatal(1, "ApbSlave step %0d reset s_control_register", step);
        if ((s_scratch_register == 32'd0) !== 1'b1) $fatal(1, "ApbSlave step %0d reset s_scratch_register", step);
      end else begin
        if (reset_seen !== 1'b0 || !initialized) $fatal(1, "ApbSlave invalid or missing reset");
        if ((^sample_i_psel !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_i_psel", step);
        if ((^sample_i_penable !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_i_penable", step);
        if ((^sample_i_pwrite !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_i_pwrite", step);
        if ((^sample_i_paddr !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_i_paddr", step);
        if ((^sample_i_pwdata !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_i_pwdata", step);
        if ((^sample_i_peripheral_is_ready !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_i_peripheral_is_ready", step);
        if ((^sample_o_pready !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_o_pready", step);
        if ((^sample_o_pslverr !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_o_pslverr", step);
        if ((^sample_o_prdata !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_o_prdata", step);
        if ((^s_control_register !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on s_control_register", step);
        if ((^sample_s_control_register !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_s_control_register", step);
        if ((^s_scratch_register !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on s_scratch_register", step);
        if ((^sample_s_scratch_register !== 1'bx) !== 1'b1) $fatal(1, "ApbSlave step %0d unknown X/Z on sample_s_scratch_register", step);
        if ((!(1'b1) || (t_11)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 1 at source line 37", step);
        if ((!(1'b1) || (t_18)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 2 at source line 38", step);
        if (t_24) hits_3 = hits_3 + 1;
        if ((!(t_24) || (t_19)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 3 at source line 39", step);
        if (t_30) hits_4 = hits_4 + 1;
        if ((!(t_30) || (t_25)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 4 at source line 40", step);
        if (t_35) hits_5 = hits_5 + 1;
        if ((!(t_35) || (t_31)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 5 at source line 41", step);
        if (t_40) hits_6 = hits_6 + 1;
        if ((!(t_40) || (t_36)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 6 at source line 42", step);
        if (t_45) hits_7 = hits_7 + 1;
        if ((!(t_45) || (t_41)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 7 at source line 43", step);
        if (t_50) hits_8 = hits_8 + 1;
        if ((!(t_50) || (t_46)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 8 at source line 44", step);
        if (t_52) hits_9 = hits_9 + 1;
        if ((!(t_52) || (t_51)) !== 1'b1) $fatal(1, "ApbSlave step %0d require 9 at source line 45", step);
        if (t_55) hits_10 = hits_10 + 1;
        if (t_57) hits_11 = hits_11 + 1;
        if (t_58) hits_12 = hits_12 + 1;
        if (t_60) hits_13 = hits_13 + 1;
        step = step + 1;
      end
    end
  end
  final begin
    $display("PLAINSTEP HIT ApbSlave 3 %0d", hits_3);
    $display("PLAINSTEP HIT ApbSlave 4 %0d", hits_4);
    $display("PLAINSTEP HIT ApbSlave 5 %0d", hits_5);
    $display("PLAINSTEP HIT ApbSlave 6 %0d", hits_6);
    $display("PLAINSTEP HIT ApbSlave 7 %0d", hits_7);
    $display("PLAINSTEP HIT ApbSlave 8 %0d", hits_8);
    $display("PLAINSTEP HIT ApbSlave 9 %0d", hits_9);
    $display("PLAINSTEP HIT ApbSlave 10 %0d", hits_10);
    $display("PLAINSTEP HIT ApbSlave 11 %0d", hits_11);
    $display("PLAINSTEP HIT ApbSlave 12 %0d", hits_12);
    $display("PLAINSTEP HIT ApbSlave 13 %0d", hits_13);
  end
endmodule
`default_nettype wire
