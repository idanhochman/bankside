// Why ANEMOS's model doesn't finish with a NaN on its SRF read port (#165).
//
// Links ANEMOS's own SRF, unchanged (github.com/gem5-X/cnm_framework at commit
// f2d4018: src/srf.cpp, src/srf.h, src/rf_twoport.h, src/half.hpp), and wires
// it as src/imc_core.h does in the non-synthesis build:
//
//   scalarrf->rd_port(srf_out);      // imc_core.h line 468
//   scalarrf->srf_in(srf_out);       // imc_core.h line 474: the read port fed back
//
// srf::comb_method (src/srf.cpp) writes rd_port and is sensitive to srf_in, so
// it is a zero-delay loop through srf_out. SystemC 2.3's sc_signal::write and
// update count a write as a change when !(new == current); half's operator==
// (src/half.hpp line 2878) is false whenever either side is a NaN. So once
// srf_out carries a NaN, every write of it is a change, notifies srf_in, runs
// comb_method again, and writes the NaN again: the delta cycles never end and
// simulation time never advances. With any other value the second write
// compares equal and the loop stops.
//
// Each case runs in its own process (SystemC can't elaborate twice). A watch
// method counts srf_out's changes within one time step; more than LIMIT means
// the loop. The control cases bind srf_in to a separate signal (no feedback),
// or keep the feedback with a non-NaN value.
//
// Run from the repo root (SystemC 2.3.4 was used):
//
//   A=src/top/dv/anemos/sim/cnm_framework   # after src/top/dv/anemos/fetch_build.sh
//   g++ -std=c++17 -I $A/src src/top/doc/examples/anemos_srf_nan.cpp $A/src/srf.cpp -lsystemc -o <scratch>/anemos_srf_nan
//   SYSTEMC_DISABLE_COPYRIGHT_MESSAGE=1 <scratch>/anemos_srf_nan > src/top/doc/examples/anemos_srf_nan.out
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <unistd.h>
#include <sys/wait.h>

#include "systemc.h"
#include "srf.h"

using half_float::half;

static half from_bits(uint16_t b) { half h; std::memcpy(&h, &b, 2); return h; }
static uint16_t to_bits(half h) { uint16_t b; std::memcpy(&b, &h, 2); return b; }

static const int LIMIT = 10000;   // srf_out changes in one time step

struct Case {
    const char *name;
    bool wr_a;           // the host load: SRF_A (true) or SRF_M (false)
    unsigned wr_idx;
    uint16_t value;
    bool rd_a;           // the read port's select after the load (idle: SRF_M)
    unsigned rd_idx;     // ... and index (idle: 0)
    bool feedback;       // srf_in bound to srf_out, as in imc_core.h
};

SC_MODULE(watch) {
    sc_in<half> in;
    long changes = 0;
    sc_time when;
    void on_change() {
        if (sc_time_stamp() != when) { when = sc_time_stamp(); changes = 0; }
        if (++changes > LIMIT) {
            std::printf("    loop: srf_out changed more than %d times at %s, value 0x%04X\n",
                        LIMIT, sc_time_stamp().to_string().c_str(), to_bits(in.read()));
            std::fflush(stdout);
            _exit(3);
        }
    }
    SC_CTOR(watch) { SC_METHOD(on_change); sensitive << in; dont_initialize(); }
};

static int run_case(const Case &c) {
    sc_clock clk("clk", 1, SC_NS);
    sc_signal<bool> rst, rd_a_nm, wr_en, wr_a_nm;
    sc_signal<uint> rd_addr, wr_addr;
    sc_signal<uint8_t> wr_from;
    sc_signal<half> srf_out, ext_in, other_srf, grfa_in, grfb_in;

    srf s("SRF");
    s.clk(clk); s.rst(rst);
    s.rd_addr(rd_addr); s.rd_a_nm(rd_a_nm); s.rd_port(srf_out);
    s.wr_en(wr_en); s.wr_addr(wr_addr); s.wr_a_nm(wr_a_nm); s.wr_from(wr_from);
    s.ext_in(ext_in); s.grfa_in(grfa_in); s.grfb_in(grfb_in);
    if (c.feedback) s.srf_in(srf_out); else s.srf_in(other_srf);
    watch w("watch");
    w.in(srf_out);

    rst = false;                       // rf_twoport: reset active low
    sc_start(1.5, SC_NS);
    rst = true;
    sc_start(1, SC_NS);
    // host load: one cycle with wr_en, from the external input (MUX_EXT)
    wr_en = true; wr_a_nm = c.wr_a; wr_addr = c.wr_idx; wr_from = MUX_EXT;
    ext_in = from_bits(c.value);
    sc_start(1, SC_NS);
    wr_en = false;
    rd_a_nm = c.rd_a; rd_addr = c.rd_idx;
    sc_start(5, SC_NS);
    std::printf("    finished: %s, srf_out = 0x%04X\n", sc_time_stamp().to_string().c_str(),
                to_bits(srf_out.read()));
    std::fflush(stdout);
    return 0;
}

int sc_main(int, char **) {
    std::printf("half operator==: 0x7E00 == 0x7E00 is %s, 0x7C00 == 0x7C00 is %s, 0x3C00 == 0x3C00 is %s\n",
                from_bits(0x7E00) == from_bits(0x7E00) ? "true" : "false",
                from_bits(0x7C00) == from_bits(0x7C00) ? "true" : "false",
                from_bits(0x3C00) == from_bits(0x3C00) ? "true" : "false");
    const Case cases[] = {
        {"NaN 0x7E00 loaded into SRF_M[0], port idle (SRF_M, index 0)",  false, 0, 0x7E00, false, 0, true},
        {"NaN 0xFE00 loaded into SRF_M[0], port idle",                    false, 0, 0xFE00, false, 0, true},
        {"NaN 0x7C01 (signalling) loaded into SRF_M[0], port idle",       false, 0, 0x7C01, false, 0, true},
        {"NaN loaded into SRF_M[3], port idle",                           false, 3, 0x7E00, false, 0, true},
        {"NaN loaded into SRF_A[0], port idle",                           true,  0, 0x7E00, false, 0, true},
        {"NaN loaded into SRF_M[3], port reads SRF_M[3]",                 false, 3, 0x7E00, false, 3, true},
        {"NaN loaded into SRF_A[3], port reads SRF_A[3]",                 true,  3, 0x7E00, true,  3, true},
        {"NaN loaded into SRF_A[0], port reads SRF_A[0]",                 true,  0, 0x7E00, true,  0, true},
        {"+Inf loaded into SRF_M[0], port idle",                          false, 0, 0x7C00, false, 0, true},
        {"control: NaN in SRF_M[0], port idle, srf_in not fed back",      false, 0, 0x7E00, false, 0, false},
        {"control: NaN in SRF_A[3], port reads it, srf_in not fed back",  true,  3, 0x7E00, true,  3, false},
    };
    for (const Case &c : cases) {
        std::printf("%s\n", c.name);
        std::fflush(stdout);
        pid_t pid = fork();
        if (pid == 0) _exit(run_case(c));
        int st = 0;
        waitpid(pid, &st, 0);
        int code = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
        std::printf("  -> %s\n", code == 0 ? "finishes" : code == 3 ? "doesn't finish (endless delta cycles)"
                                                                     : "error");
        std::fflush(stdout);
    }
    return 0;
}
