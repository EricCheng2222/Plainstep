// SystemC scoreboard. Run from the directory containing the .mem file.
#include "ApbSlave.hpp"
#include <fstream>
#include <iostream>
#include <string>

int sc_main(int argc, char** argv) {
  using namespace sc_core;
  sc_signal<bool> clk("clk"), rst("rst");
  ps_ApbSlave dut("dut");
  dut.clk(clk); dut.rst(rst);
  sc_signal<bool> i_psel("i_psel");
  dut.i_psel(i_psel);
  sc_signal<bool> i_penable("i_penable");
  dut.i_penable(i_penable);
  sc_signal<bool> i_pwrite("i_pwrite");
  dut.i_pwrite(i_pwrite);
  sc_signal<sc_dt::sc_biguint<32>> i_paddr("i_paddr");
  dut.i_paddr(i_paddr);
  sc_signal<sc_dt::sc_biguint<32>> i_pwdata("i_pwdata");
  dut.i_pwdata(i_pwdata);
  sc_signal<bool> i_peripheral_is_ready("i_peripheral_is_ready");
  dut.i_peripheral_is_ready(i_peripheral_is_ready);
  sc_signal<bool> o_pready("o_pready");
  dut.o_pready(o_pready);
  sc_signal<bool> o_pslverr("o_pslverr");
  dut.o_pslverr(o_pslverr);
  sc_signal<sc_dt::sc_biguint<32>> o_prdata("o_prdata");
  dut.o_prdata(o_prdata);
  sc_signal<sc_dt::sc_biguint<32>> s_control_register("s_control_register");
  dut.s_control_register(s_control_register);
  sc_signal<sc_dt::sc_biguint<32>> s_scratch_register("s_scratch_register");
  dut.s_scratch_register(s_scratch_register);
  sc_trace_file* waves = nullptr;
  if (argc > 1 && std::string(argv[1]) == "--waves") {
    waves = sc_create_vcd_trace_file("ApbSlave.systemc");
    sc_trace(waves, clk, "clk");
    sc_trace(waves, rst, "rst");
    sc_trace(waves, i_psel, "i_psel");
    sc_trace(waves, i_penable, "i_penable");
    sc_trace(waves, i_pwrite, "i_pwrite");
    sc_trace(waves, i_paddr, "i_paddr");
    sc_trace(waves, i_pwdata, "i_pwdata");
    sc_trace(waves, i_peripheral_is_ready, "i_peripheral_is_ready");
    sc_trace(waves, o_pready, "o_pready");
    sc_trace(waves, o_pslverr, "o_pslverr");
    sc_trace(waves, o_prdata, "o_prdata");
    sc_trace(waves, s_control_register, "s_control_register");
    sc_trace(waves, s_scratch_register, "s_scratch_register");
  }
  auto done = [&](int status) {
    if (waves) sc_close_vcd_trace_file(waves);
    return status;
  };
  std::ifstream data("ApbSlave.mem");
  std::string bits;
  unsigned row = 0;
  auto settle = []() { sc_start(1, SC_NS); };
  while (data >> bits) {
    if (bits.size() != 168 || bits.find_first_not_of("01") != std::string::npos
        || (!row && bits[0] != '1')) {
      std::cerr << "Invalid vector " << row << "\n"; return done(1);
    }
    i_psel.write((bits[2] == '1'));
    i_penable.write((bits[3] == '1'));
    i_pwrite.write((bits[4] == '1'));
    i_paddr.write(sc_dt::sc_biguint<32>(("0b0" + bits.substr(5, 32)).c_str()));
    i_pwdata.write(sc_dt::sc_biguint<32>(("0b0" + bits.substr(37, 32)).c_str()));
    i_peripheral_is_ready.write((bits[69] == '1'));
    const auto expected_o_pready = (bits[70] == '1');
    const auto expected_o_pslverr = (bits[71] == '1');
    const auto expected_o_prdata = sc_dt::sc_biguint<32>(("0b0" + bits.substr(72, 32)).c_str());
    const auto expected_s_control_register = sc_dt::sc_biguint<32>(("0b0" + bits.substr(104, 32)).c_str());
    const auto expected_s_scratch_register = sc_dt::sc_biguint<32>(("0b0" + bits.substr(136, 32)).c_str());
    if (bits[0] == '1') {
      rst.write(true); settle(); clk.write(true); settle();
      if (s_control_register.read() != sc_dt::sc_biguint<32>("0b00")) {
        std::cerr << "FAIL vector " << row << " s_control_register expected " << sc_dt::sc_biguint<32>("0b00")
                  << ", got " << s_control_register.read() << "\n";
        return done(1);
      }
      if (s_scratch_register.read() != sc_dt::sc_biguint<32>("0b00")) {
        std::cerr << "FAIL vector " << row << " s_scratch_register expected " << sc_dt::sc_biguint<32>("0b00")
                  << ", got " << s_scratch_register.read() << "\n";
        return done(1);
      }
      clk.write(false); settle();
    }
    rst.write(false); settle();
    if (o_pready.read() != expected_o_pready) {
      std::cerr << "FAIL vector " << row << " o_pready expected " << expected_o_pready
                << ", got " << o_pready.read() << "\n";
      return done(1);
    }
    if (o_pslverr.read() != expected_o_pslverr) {
      std::cerr << "FAIL vector " << row << " o_pslverr expected " << expected_o_pslverr
                << ", got " << o_pslverr.read() << "\n";
      return done(1);
    }
    if (o_prdata.read() != expected_o_prdata) {
      std::cerr << "FAIL vector " << row << " o_prdata expected " << expected_o_prdata
                << ", got " << o_prdata.read() << "\n";
      return done(1);
    }
    clk.write(true); settle();
    if (s_control_register.read() != expected_s_control_register) {
      std::cerr << "FAIL vector " << row << " s_control_register expected " << expected_s_control_register
                << ", got " << s_control_register.read() << "\n";
      return done(1);
    }
    if (s_scratch_register.read() != expected_s_scratch_register) {
      std::cerr << "FAIL vector " << row << " s_scratch_register expected " << expected_s_scratch_register
                << ", got " << s_scratch_register.read() << "\n";
      return done(1);
    }
    clk.write(false); settle();
    if (bits[1] == '1') {
      std::cerr << "Reference requirement failed at vector " << row << "\n";
      return done(1);
    }
    ++row;
  }
  if (row != 29 || !data.eof()) {
    std::cerr << "Missing or incomplete vectors\n"; return done(1);
  }
  std::cout << "PLAINSTEP PASS ApbSlave " << row << "\n";
  return done(0);
}
