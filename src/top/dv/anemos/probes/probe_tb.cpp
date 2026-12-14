// DV's testbench for the ANEMOS probes that need more than pim-cores can do
// (#116; see src/top/dv/doc/anemos_probes.md). It is pim-cores with one
// change: the reset the unit sees. It instantiates ANEMOS's own pseudo-channel
// (imc_pch) and its own command-file driver (pch_driver), both unchanged and
// linked from ANEMOS's sources by anemos.mk, and puts DV's reset control
// between the driver's rst and the unit's:
//
//   probe_tb <name>                    as pim-cores: the driver's reset only
//   probe_tb <name> reset-at=<k>       also hold rst = 0 (ANEMOS resets on 0)
//                                      from a quarter into cycle k to a
//                                      quarter into cycle k + 1, so the edge
//                                      that ends cycle k is in reset
//   probe_tb <name> no-reset           rst = 1 from time 0: no reset at all
//   probe_tb <name> ports              print the ports of imc_pch and of its
//                                      imc_core, then run as pim-cores
//
// Inputs and outputs are pim-cores's: inputs/SystemC/<name>.sci0 and the
// results file, and a VCD, pch_wave.vcd, with the signal names probe_lib.py
// reads (the names pim-cores's own VCD uses).
#include <cstdio>
#include <cstdlib>
#include <string>
#include "systemc.h"
#include "cnm_base.h"
#include "imc_pch.h"
#include "pch_driver.h"

SC_MODULE(rst_ctl) {
    sc_in<bool>  drv_rst;     // the driver's reset
    sc_out<bool> dut_rst;     // the unit's reset
    sc_signal<bool> inject;
    int reset_at = -1;        // cycle, or -1
    bool no_reset = false;

    void comb() { dut_rst->write(no_reset ? true : (drv_rst->read() && !inject.read())); }
    void pulse() {
        inject.write(false);
        if (reset_at < 0) return;
        // pch_driver's cycle k runs from k * CLK_PERIOD (+1 ps) to the next edge.
        wait(sc_time(reset_at * CLK_PERIOD + CLK_PERIOD / 4, RESOLUTION));
        inject.write(true);
        wait(sc_time(CLK_PERIOD, RESOLUTION));
        inject.write(false);
    }
    SC_CTOR(rst_ctl) {
        SC_METHOD(comb);
        sensitive << drv_rst << inject;
        SC_THREAD(pulse);
    }
};

static void print_ports(sc_object *top, const std::string &indent) {
    for (sc_object *o : top->get_child_objects()) {
        std::string k = o->kind();
        if (k.find("port") != std::string::npos || k.rfind("sc_in", 0) == 0 || k.rfind("sc_out", 0) == 0)
            std::printf("PORT %s%s %s\n", indent.c_str(), o->basename(), k.c_str());
    }
}

int sc_main(int argc, char *argv[]) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: probe_tb <name> [reset-at=<k> | no-reset | ports]\n");
        return 2;
    }
    int reset_at = -1;
    bool no_reset = false, ports = false;
    for (int i = 2; i < argc; i++) {
        std::string a = argv[i];
        if (a.rfind("reset-at=", 0) == 0) reset_at = std::atoi(a.c_str() + 9);
        else if (a == "no-reset") no_reset = true;
        else if (a == "ports") ports = true;
        else { std::fprintf(stderr, "probe_tb: unknown option %s\n", a.c_str()); return 2; }
    }

    sc_clock clk("clk", CLK_PERIOD, RESOLUTION);
    sc_signal<bool> drv_rst, rst, RD, WR, ACT, AB_mode, pim_mode;
    sc_signal<sc_uint<BANK_BITS> > bank_addr;
    sc_signal<sc_uint<ROW_BITS> > row_addr;
    sc_signal<sc_uint<COL_BITS> > col_addr;
    sc_signal<sc_uint<DQ_BITS> > DQ;
    sc_signal_rv<GRF_WIDTH> even_buses[CORES_PER_PCH], odd_buses[CORES_PER_PCH];

    imc_pch dut("IMCCoreUnderTest");
    dut.clk(clk); dut.rst(rst); dut.RD(RD); dut.WR(WR); dut.ACT(ACT);
    dut.AB_mode(AB_mode); dut.pim_mode(pim_mode); dut.bank_addr(bank_addr);
    dut.row_addr(row_addr); dut.col_addr(col_addr); dut.DQ(DQ);
    for (int i = 0; i < CORES_PER_PCH; i++) {
        dut.even_buses[i](even_buses[i]);
        dut.odd_buses[i](odd_buses[i]);
    }

    pch_driver driver("Driver", std::string(argv[1]));
    driver.rst(drv_rst); driver.RD(RD); driver.WR(WR); driver.ACT(ACT);
    driver.AB_mode(AB_mode); driver.pim_mode(pim_mode); driver.bank_addr(bank_addr);
    driver.row_addr(row_addr); driver.col_addr(col_addr); driver.DQ(DQ);
    for (int i = 0; i < CORES_PER_PCH; i++) {
        driver.even_buses[i](even_buses[i]);
        driver.odd_buses[i](odd_buses[i]);
    }

    rst_ctl ctl("RstCtl");
    ctl.reset_at = reset_at;
    ctl.no_reset = no_reset;
    ctl.drv_rst(drv_rst);
    ctl.dut_rst(rst);

    if (ports) {
        print_ports(&dut, "imc_pch.");
        print_ports(dut.imc_cores[0], "imc_core.");
    }

    sc_report_handler::set_actions(SC_ID_VECTOR_CONTAINS_LOGIC_VALUE_, SC_DO_NOTHING);
    sc_report_handler::set_actions(SC_WARNING, SC_DO_NOTHING);

    // The signals probe_lib.py reads, under the names of pim-cores's VCD.
    imc_core *c = dut.imc_cores[0];
    sc_trace_file *tf = sc_create_vcd_trace_file("pch_wave");
    sc_trace(tf, clk, "clk");
    sc_trace(tf, rst, "rst");
    sc_trace(tf, RD, "RD");
    sc_trace(tf, WR, "WR");
    sc_trace(tf, c->PC, "PC");
    sc_trace(tf, c->instr, "instr");
    sc_trace(tf, c->crf_wr_en, "crf_wr_en");
    sc_trace(tf, c->crf_wr_addr, "crf_wr_addr");
    sc_trace(tf, even_buses[0], "even_bus");
    sc_trace(tf, odd_buses[0], "odd_bus");
    sc_trace(tf, c->grfa_wr_en, "grfa_wr_en");
    sc_trace(tf, c->grfa_wr_addr, "grfa_wr_addr");
    sc_trace(tf, c->grfa_wr_from, "grfa_wr_from");
    sc_trace(tf, c->grfa_rd_addr1, "grfa_rd_addr1");
    sc_trace(tf, c->grfa_rd_addr2, "grfa_rd_addr2");
    sc_trace(tf, c->grfb_wr_en, "grfb_wr_en");
    sc_trace(tf, c->grfb_wr_addr, "grfb_wr_addr");
    sc_trace(tf, c->grfb_wr_from, "grfb_wr_from");
    sc_trace(tf, c->grfb_rd_addr1, "grfb_rd_addr1");
    sc_trace(tf, c->grfb_rd_addr2, "grfb_rd_addr2");
    sc_trace(tf, c->srf_wr_en, "srf_wr_en");
    sc_trace(tf, c->srf_wr_addr, "srf_wr_addr");
    sc_trace(tf, c->srf_wr_a_nm, "srf_wr_a_nm");
    sc_trace(tf, c->srf_rd_addr, "srf_rd_addr");
    sc_trace(tf, c->srf_rd_a_nm, "srf_rd_a_nm");
    sc_trace(tf, c->fpu_mult_en, "fpu_mult_en");
    sc_trace(tf, c->fpu_add_en, "fpu_add_en");

    sc_start();
    sc_close_vcd_trace_file(tf);
    return 0;
}
