// Self-checking SystemVerilog. Run from the directory containing the .mem file.
`timescale 1ns/1ps
`default_nettype none
module ps_ApbSlave_tb;
  localparam integer COUNT = 29;
  reg [167:0] vectors [0:COUNT-1];
  reg clk, rst, restart, failed;
  integer row;
  reg i_psel;
  reg i_penable;
  reg i_pwrite;
  reg [31:0] i_paddr;
  reg [31:0] i_pwdata;
  reg i_peripheral_is_ready;
  wire o_pready;
  reg expected_o_pready;
  wire o_pslverr;
  reg expected_o_pslverr;
  wire [31:0] o_prdata;
  reg [31:0] expected_o_prdata;
  wire [31:0] s_control_register;
  reg [31:0] expected_s_control_register;
  wire [31:0] s_scratch_register;
  reg [31:0] expected_s_scratch_register;
  ps_ApbSlave dut(
    .clk(clk),
    .rst(rst),
    .i_psel(i_psel),
    .i_penable(i_penable),
    .i_pwrite(i_pwrite),
    .i_paddr(i_paddr),
    .i_pwdata(i_pwdata),
    .i_peripheral_is_ready(i_peripheral_is_ready),
    .o_pready(o_pready),
    .o_pslverr(o_pslverr),
    .o_prdata(o_prdata),
    .s_control_register(s_control_register),
    .s_scratch_register(s_scratch_register)
  );
  ps_ApbSlave_monitor monitor(
    .clk(clk),
    .rst(rst),
    .i_psel(i_psel),
    .i_penable(i_penable),
    .i_pwrite(i_pwrite),
    .i_paddr(i_paddr),
    .i_pwdata(i_pwdata),
    .i_peripheral_is_ready(i_peripheral_is_ready),
    .o_pready(o_pready),
    .o_pslverr(o_pslverr),
    .o_prdata(o_prdata),
    .s_control_register(s_control_register),
    .s_scratch_register(s_scratch_register)
  );
  initial begin
    clk = 0; rst = 1;
    if ($test$plusargs("waves")) begin
      $dumpfile("ApbSlave.rtl.vcd");
      $dumpvars(0, ps_ApbSlave_tb);
    end
    $readmemb("ApbSlave.mem", vectors);
    for (row = 0; row < COUNT; row = row + 1) begin
      if (^vectors[row] === 1'bx)
        $fatal(1, "Missing or unknown vector %0d", row);
      {restart, failed, i_psel, i_penable, i_pwrite, i_paddr, i_pwdata, i_peripheral_is_ready, expected_o_pready, expected_o_pslverr, expected_o_prdata, expected_s_control_register, expected_s_scratch_register} = vectors[row];
      if (row == 0 && !restart) $fatal(1, "Missing reset marker");
      if (restart) begin
        rst = 1; #1; clk = 1; #1;
        if (s_control_register !== 32'd0)
          $fatal(1, "FAIL vector %0d s_control_register expected %h, got %h", row, 32'd0, s_control_register);
        if (s_scratch_register !== 32'd0)
          $fatal(1, "FAIL vector %0d s_scratch_register expected %h, got %h", row, 32'd0, s_scratch_register);
        clk = 0; #1;
      end
      rst = 0; #1;
      // Combinational outputs use the old state.
      if (o_pready !== expected_o_pready)
        $fatal(1, "FAIL vector %0d o_pready expected %h, got %h", row, expected_o_pready, o_pready);
      if (o_pslverr !== expected_o_pslverr)
        $fatal(1, "FAIL vector %0d o_pslverr expected %h, got %h", row, expected_o_pslverr, o_pslverr);
      if (o_prdata !== expected_o_prdata)
        $fatal(1, "FAIL vector %0d o_prdata expected %h, got %h", row, expected_o_prdata, o_prdata);
      clk = 1; #1;
      if (s_control_register !== expected_s_control_register)
        $fatal(1, "FAIL vector %0d s_control_register expected %h, got %h", row, expected_s_control_register, s_control_register);
      if (s_scratch_register !== expected_s_scratch_register)
        $fatal(1, "FAIL vector %0d s_scratch_register expected %h, got %h", row, expected_s_scratch_register, s_scratch_register);
      clk = 0; #1;
      if (failed) $fatal(1, "Reference requirement failed at vector %0d", row);
    end
    $display("PLAINSTEP PASS ApbSlave %0d", row);
    $finish;
  end
endmodule
`default_nettype wire
