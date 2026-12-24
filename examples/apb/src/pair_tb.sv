// Connect the two generated wrappers directly. The expected values in apb.vec
// are checked, never driven onto the bus. All data pins are 32 bits.
`timescale 1ns/1ps
`default_nettype none
module apb_pair_tb;
  reg clk, rst, valid, write_cmd, available;
  reg [31:0] address, data;
  wire ready, response, error;
  wire [31:0] result;
  wire psel, penable, pwrite, pready, pslverr;
  wire [31:0] paddr, pwdata, prdata;
  wire [1:0] phase;
  wire [31:0] saved_address, saved_data, control, scratch;
  wire saved_write;

  // The passive monitors have the same pin order as their corresponding wrappers.
  ps_ApbMaster master(clk, rst, valid, write_cmd, address, data, pready, pslverr, prdata,
      ready, response, error, result, psel, penable, pwrite, paddr, pwdata,
      phase, saved_address, saved_data, saved_write);
  ps_ApbMaster_monitor master_checks(clk, rst, valid, write_cmd, address, data, pready, pslverr, prdata,
      ready, response, error, result, psel, penable, pwrite, paddr, pwdata,
      phase, saved_address, saved_data, saved_write);
  ps_ApbSlave slave(clk, rst, psel, penable, pwrite, paddr, pwdata, available,
      pready, pslverr, prdata, control, scratch);
  ps_ApbSlave_monitor slave_checks(clk, rst, psel, penable, pwrite, paddr, pwdata, available,
      pready, pslverr, prdata, control, scratch);

  integer fd, fields, row, transfers, stalls, errors;
  integer exp_rows, exp_transfers, exp_stalls, exp_errors;
  reg exp_ready, exp_response, exp_error, exp_psel, exp_penable, exp_write, exp_pready, exp_pslverr;
  reg [31:0] exp_result, exp_addr, exp_wdata, exp_rdata, exp_control, exp_scratch;
  initial begin
    if ($test$plusargs("waves")) begin
      $dumpfile("apb_pair.rtl.vcd");
      $dumpvars(0, apb_pair_tb);
    end
    fd = $fopen("apb.vec", "r");
    if (fd == 0) $fatal(1, "Generate apb.vec first");
    fields = $fscanf(fd, "%d %d %d %d\n", exp_rows, exp_transfers, exp_stalls, exp_errors);
    if (fields != 4 || exp_transfers < 10) $fatal(1, "Invalid APB plan");
    row = 0; transfers = 0; stalls = 0; errors = 0;
    clk = 0; rst = 1; valid = 0; write_cmd = 0; address = 0; data = 0; available = 0;
    #1; clk = 1; #1; clk = 0; #1; rst = 0;
    while (!$feof(fd)) begin
      fields = $fscanf(fd, "%h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h\n",
          valid, write_cmd, address, data, available,
          exp_ready, exp_response, exp_error, exp_result,
          exp_psel, exp_penable, exp_write, exp_addr, exp_wdata,
          exp_pready, exp_pslverr, exp_rdata, exp_control, exp_scratch);
      if (fields != 19) $fatal(1, "Malformed row %0d", row);
      #1;
      if ({psel,penable,pwrite,paddr,pwdata} !== {exp_psel,exp_penable,exp_write,exp_addr,exp_wdata})
        $fatal(1, "Cycle %0d: request changed or incorrect APB phase", row);
      if ({pready,pslverr,prdata} !== {exp_pready,exp_pslverr,exp_rdata})
        $fatal(1, "Cycle %0d: wrong peripheral response", row);
      if ({ready,response,error,result} !== {exp_ready,exp_response,exp_error,exp_result})
        $fatal(1, "Cycle %0d: wrong requester response", row);
      if (psel && penable && pready) transfers = transfers + 1;
      if (psel && penable && !pready) stalls = stalls + 1;
      if (error) errors = errors + 1;
      clk = 1; #1;
      if ({control,scratch} !== {exp_control,exp_scratch})
        $fatal(1, "Cycle %0d: unexpected register change", row);
      clk = 0; #1; row = row + 1;
    end
    $fclose(fd);
    if (row != exp_rows || transfers != exp_transfers || stalls != exp_stalls || errors != exp_errors)
      $fatal(1, "Incomplete APB exercise");
    $display("APB PASS %0d cycles, %0d transfers, %0d waits, %0d errors", row, transfers, stalls, errors);
    $finish;
  end
endmodule
`default_nettype wire
