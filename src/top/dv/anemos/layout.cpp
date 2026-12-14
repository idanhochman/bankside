// DV's layout probe for ANEMOS (github.com/gem5-X/cnm_framework). Built by
// anemos.mk against the unchanged ANEMOS headers; prints, one "NAME value" per
// line, the constants DV's command streams are built from, so that no ANEMOS
// number is copied into bankside by hand. See src/top/dv/doc/anemos_build.md.
//
// The address fields (RO_, BA_, CO_) are the bit ranges of the address column
// of a .sci0 command file, as ANEMOS's pch_driver slices it. The instruction
// fields, opcodes and operand codes are printed so the smoke kernel and the
// probes (probes/) can check the words they take from the programmer's guide
// against ANEMOS's own opcodes.h.
#include <cstdio>
#include "cnm_base.h"

#define P(x) std::printf("%-16s %ld\n", #x, static_cast<long>(x))

int sc_main(int, char **) {
    P(ADDR_TOTAL_BITS);
    P(RO_STA); P(RO_END);
    P(BA_STA); P(BA_END);
    P(CO_STA); P(CO_END);
    P(RF_CRF);
    P(CRF_ENTRIES);
    P(OPCODE_STA); P(OPCODE_END);
    P(IMM0_STA); P(IMM0_END);
    P(IMM1_STA); P(IMM1_END);
    P(OP_NOP); P(OP_JUMP); P(OP_EXIT);
    // For the probes (#116): every field and code the probe words are built
    // from, so that probe_lib.py can check the guide's values against them.
    P(DST_END); P(SRC0_END); P(SRC1_END); P(SRC2_END);
    P(RELU_BIT); P(AAM_BIT);
    P(DST_N_STA); P(DST_N_END); P(SRC0_N_STA); P(SRC0_N_END); P(SRC1_N_STA); P(SRC1_N_END);
    P(OP_MOV); P(OP_FILL); P(OP_ADD); P(OP_MUL); P(OP_MAD); P(OP_MAC);
    P(OPC_GRF_A); P(OPC_GRF_B); P(OPC_SRF_M); P(OPC_SRF_A); P(OPC_EVEN_BANK); P(OPC_ODD_BANK);
    P(RF_SRF_M); P(RF_SRF_A); P(RF_GRF_A); P(RF_GRF_B);
    P(GRF_ENTRIES); P(SRF_A_ENTRIES); P(SRF_M_ENTRIES);
    P(SIMD_WIDTH); P(WORD_BITS);
    P(DQ_BITS); P(INSTR_CLK); P(DQ_CLK);
    P(CLK_PERIOD);
    P(MULT_STAGES); P(ADD_STAGES);
    return 0;
}
