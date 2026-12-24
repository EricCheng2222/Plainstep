// Independent pin expectations come from transactions.py. DUT outputs alone
// drive the APB wires between the two generated SystemC modules.
#include "ApbMaster.hpp"
#include "ApbSlave.hpp"
#include <array>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <string>

using namespace sc_core;
using word = sc_dt::sc_biguint<32>;

int sc_main(int argc, char** argv) {
    sc_signal<bool> clk, rst, valid, write_cmd, available, ready, response, error;
    sc_signal<bool> psel, penable, pwrite, pready, pslverr, saved_write;
    sc_signal<word> address, data, result, paddr, pwdata, prdata;
    sc_signal<word> saved_address, saved_data, control, scratch;
    sc_signal<sc_dt::sc_biguint<2>> phase;
    ps_ApbMaster master("master");
    ps_ApbSlave slave("slave");
    master.clk(clk); master.rst(rst);
    master.i_request_is_valid(valid); master.i_request_is_a_write(write_cmd);
    master.i_requested_address(address); master.i_requested_data(data);
    master.o_master_is_ready(ready); master.o_response_is_valid(response);
    master.o_response_is_an_error(error); master.o_read_result(result);
    master.o_psel(psel); master.o_penable(penable); master.o_pwrite(pwrite);
    master.o_paddr(paddr); master.o_pwdata(pwdata);
    master.i_pready(pready); master.i_pslverr(pslverr); master.i_prdata(prdata);
    master.s_phase(phase); master.s_address(saved_address); master.s_data(saved_data);
    master.s_operation_is_a_write(saved_write);

    slave.clk(clk); slave.rst(rst); slave.i_peripheral_is_ready(available);
    slave.i_psel(psel); slave.i_penable(penable); slave.i_pwrite(pwrite);
    slave.i_paddr(paddr); slave.i_pwdata(pwdata);
    slave.o_pready(pready); slave.o_pslverr(pslverr); slave.o_prdata(prdata);
    slave.s_control_register(control); slave.s_scratch_register(scratch);

    sc_trace_file* waves = nullptr;
    if (argc > 1 && std::string(argv[1]) == "--waves") {
        waves = sc_create_vcd_trace_file("apb_pair.systemc");
        sc_trace(waves, clk, "PCLK"); sc_trace(waves, rst, "reset");
        sc_trace(waves, psel, "PSEL"); sc_trace(waves, penable, "PENABLE");
        sc_trace(waves, pwrite, "PWRITE"); sc_trace(waves, paddr, "PADDR");
        sc_trace(waves, pwdata, "PWDATA"); sc_trace(waves, prdata, "PRDATA");
        sc_trace(waves, pready, "PREADY"); sc_trace(waves, pslverr, "PSLVERR");
        sc_trace(waves, control, "control"); sc_trace(waves, scratch, "scratch");
    }
    auto settle = [] { sc_start(1, SC_NS); };
    rst = true; settle(); clk = true; settle(); clk = false; settle(); rst = false;
    unsigned row = 0, transfers = 0, stalls = 0, errors = 0;
    std::ifstream input("apb.vec");
    unsigned exp_rows, exp_transfers, exp_stalls, exp_errors;
    if (!(input >> exp_rows >> exp_transfers >> exp_stalls >> exp_errors) || exp_transfers < 10)
        return 2;
    std::array<std::uint32_t, 19> v{};
    while (input >> std::hex >> v[0]) {
        for (unsigned n = 1; n < v.size(); ++n)
            if (!(input >> v[n])) return 2;
        valid = v[0]; write_cmd = v[1]; address = v[2]; data = v[3]; available = v[4];
        settle();
        const std::array<std::uint32_t, 12> observed = {
            ready.read(), response.read(), error.read(), result.read().to_uint(),
            psel.read(), penable.read(), pwrite.read(), paddr.read().to_uint(),
            pwdata.read().to_uint(), pready.read(), pslverr.read(), prdata.read().to_uint()
        };
        for (unsigned n = 0; n < observed.size(); ++n) {
            if (observed[n] != v[5+n]) {
                std::cerr << "Cycle " << row << " response field " << n << " expected "
                          << v[5+n] << ", got " << observed[n] << "\n";
                return 1;
            }
        }
        transfers += psel.read() && penable.read() && pready.read();
        stalls += psel.read() && penable.read() && !pready.read();
        errors += error.read();
        clk = true; settle();
        if (control.read() != v[17] || scratch.read() != v[18]) {
            std::cerr << "Unexpected register update at cycle " << row << "\n";
            return 1;
        }
        clk = false; settle(); ++row;
    }
    if (waves) sc_close_vcd_trace_file(waves);
    if (!input.eof() || row != exp_rows || transfers != exp_transfers ||
        stalls != exp_stalls || errors != exp_errors)
        return 1;
    std::cout << "APB PASS " << row << " cycles, " << transfers << " transfers, "
              << stalls << " waits, " << errors << " errors\n";
    return 0;
}
