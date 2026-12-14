"""ANEMOS's control flow as the bankside spec describes it, cycle by cycle:
the prediction the control probes compare ANEMOS's run with.

Written from the spec's ANEMOS column only (src/top/doc/programmers_guide.md),
not from ANEMOS's code:

- [TOP-ISA-3]: one loop state, `loop_active` and a counter, with the table's
  transitions, which the guide tags [ANEMOS] ("its decoder keeps the same two
  registers ... with the same transitions"); for IMM1 = 0, [TOP-ISA-13]'s
  ANEMOS sentence: the counter is loaded with IMM1 - 1, which wraps to
  2**32 - 1, and the JUMP is taken.
- [TOP-ISA-4]: every JUMP fetch takes a triggering command of its own.
- [TOP-ISA-12]: `NOP n` lasts n clock cycles from its fetch (n = 0: 256), and
  a command that arrives in those cycles is dropped.
- [TOP-ISA-5]: EXIT sets PC <- 0 only (the loop state is kept).
- [TOP-ISA-8]: PC + 1 wraps from 31 to 0; the broken-rule table of
  [TOP-ISA-14] (option (c), case C): PC - IMM0 wraps modulo 256, a CRF read at
  PC >= 32 returns 0 (`NOP 0`), after which the PC goes to 0.
- Reserved opcodes and every other word: PC + 1 ("Same in both").
"""
from __future__ import annotations

from dataclasses import dataclass

CRF_ENTRIES = 32


@dataclass
class Step:
    cycle: int
    pc: int
    word: int
    executed: bool      # False: dropped inside a NOP


def predict(crf: dict[int, int], cmd_cycles: list[int], state: dict | None = None) -> tuple[list[Step], dict]:
    """crf: entry -> word (entries not given read 0). Returns one Step per
    command, and the state after the last one (pc, loop_active, loop_cnt),
    which a later call can start from."""
    st = {"pc": 0, "active": False, "cnt": 0, "blocked_until": 0}
    if state:
        st.update(state)
    steps = []
    for cyc in cmd_cycles:
        pc = st["pc"]
        w = crf.get(pc, 0) if pc < CRF_ENTRIES else 0
        if cyc < st["blocked_until"]:
            steps.append(Step(cyc, pc, w, False))
            continue
        steps.append(Step(cyc, pc, w, True))
        op = w >> 28
        imm0 = (w >> 11) & 0xFF
        imm1 = w & 0x7FF
        nxt = (pc + 1) if pc < CRF_ENTRIES - 1 else 0
        if op == 0:                                   # NOP n
            st["blocked_until"] = cyc + (imm0 if imm0 else 256)
        elif op == 1:                                 # JUMP
            if not st["active"]:
                st["active"], st["cnt"] = True, (imm1 - 1) % 2**32
                nxt = (pc - imm0) % 256
            elif st["cnt"] != 0:
                st["cnt"] -= 1
                nxt = (pc - imm0) % 256
            else:
                st["active"] = False
        elif op == 2:                                 # EXIT: PC <- 0 only
            nxt = 0
        st["pc"] = nxt
    return steps, st
