"""Turn a slice into a z3 expression, checking every step against the recording.

usage: mini_lift.py TRACE REGISTER [FIRST-STEP]
"""

import sys

from iced_x86 import Mnemonic as M, OpKind, Register, RegisterExt
from z3 import BitVec, BitVecVal, simplify, substitute

import mini_slice as m

COPY = {M.MOV, M.PUSH, M.POP}
ALU = {M.ADD: lambda a, b: a + b, M.SUB: lambda a, b: a - b, M.IMUL: lambda a, b: a * b,
       M.AND: lambda a, b: a & b, M.OR: lambda a, b: a | b, M.XOR: lambda a, b: a ^ b}


def lift(trace, register, first=0):
    kept, _ = m.backward(trace, len(trace) // m.RECORD.size - 1, m.lanes(register))
    state, seen = {}, {}           # location -> expression, symbol -> recorded value

    def place(ins, i, regs):
        """Where an operand lives: a register name or an absolute address."""
        if ins.op_kind(i) == OpKind.REGISTER:
            return RegisterExt.full_register(ins.op_register(i))
        value = lambda r: regs[1 + RegisterExt.full_register(r) - Register.RAX] if r else 0
        return hex((ins.memory_displacement + value(ins.memory_base)
                    + ins.memory_index_scale * value(ins.memory_index)) % 2**64)

    def recorded(where, regs):
        return regs[1 + where - Register.RAX]

    for step, ins in reversed(kept):
        if step < first:
            continue
        regs = m.RECORD.unpack_from(trace, step * m.RECORD.size)
        after = m.RECORD.unpack_from(trace, (step + 1) * m.RECORD.size)
        if ins.mnemonic == M.PUSH:
            target, sources = hex(after[5]), [place(ins, 0, regs)]
        elif ins.mnemonic == M.POP:
            target, sources = place(ins, 0, regs), [hex(regs[5])]
        elif ins.mnemonic in COPY:
            target, sources = place(ins, 0, regs), [place(ins, 1, regs)]
        elif ins.mnemonic in ALU:
            target, sources = place(ins, 0, regs), [place(ins, 0, regs), place(ins, 1, regs)]
        else:
            raise SystemExit(f"step {step}: no rule for '{ins}'")
        for s in sources:
            if s not in state:     # first use of something the suffix did not compute
                state[s] = BitVec(f"s{len(seen)}", 64)
                seen[state[s]] = recorded(s if isinstance(s, int) else target,
                                          regs if isinstance(s, int) else after)
        values = [state[s] for s in sources]
        state[target] = values[0] if ins.mnemonic in COPY else simplify(ALU[ins.mnemonic](*values))
        if isinstance(target, int):  # a register: the recording says what it must be
            got = simplify(substitute(state[target], [(s, BitVecVal(v, 64)) for s, v in seen.items()]))
            assert got.as_long() == recorded(target, after), (step, str(ins))
        if ins.mnemonic not in COPY:
            print(f"{step:7d}  {str(ins):16s} {state[target]}")
    return state[register], seen


if __name__ == "__main__":
    data = open(sys.argv[1], "rb").read()
    result, seen = lift(data, getattr(Register, sys.argv[2].upper()), *map(int, sys.argv[3:]))
    print("result ", result, "  with", ", ".join(f"{s} = {v}" for s, v in seen.items()))
