"""Is every disagreement between RAX and Unicorn one that x86 leaves undefined?

usage: undefined.py TRACE ELF [ADDRESS:FILE | ADDRESS=HEXBYTES ...]      as for second_opinion.py

The general registers are put back to the recorded state before every instruction. So if a
register differs afterwards, the instruction just executed made the difference, and the
script asks whether the manual leaves its result undefined. Flags cannot be put back
reliably from inside a hook, so they are followed instead: a flag may differ because the last
instruction left it undefined, or because it differed before and was not written.
"""

import struct
import sys
from collections import Counter

from iced_x86 import Decoder, Mnemonic as M, OpKind, Register, RegisterExt
from unicorn import UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_64, Uc

import mini_slice as m
from second_opinion import FLAG, IDS

SHIFTS = {M.SHL, M.SAL, M.SHR, M.SAR, M.ROL, M.ROR, M.RCL, M.RCR, M.SHLD, M.SHRD}
SAVED_FLAGS = 0x8D5                       # CF PF AF ZF SF OF, where pushfq puts them


def iced(eflags):
    """EFLAGS with the bit positions that iced-x86 uses."""
    return sum(1 << own for bit, own in FLAG.items() if eflags >> bit & 1)


def operand(ins, i, regs):
    if ins.op_kind(i) == OpKind.REGISTER:
        r = ins.op_register(i)
        return regs[1 + RegisterExt.full_register(r) - Register.RAX] >> 8 * (Register.AH <= r <= Register.BH)
    return None if ins.op_kind(i) == OpKind.MEMORY else ins.immediate(i)


def undefined(ins, regs):
    """Does the manual leave the destination of this instruction undefined?"""
    width = RegisterExt.size(ins.op_register(0)) if ins.op_kind(0) == OpKind.REGISTER else 0
    if ins.mnemonic == M.BSWAP:
        return width == 2
    if ins.mnemonic in (M.SHLD, M.SHRD):
        return width == 2 and operand(ins, 2, regs) & 31 > 16
    if ins.mnemonic in (M.BSF, M.BSR):
        value = operand(ins, 1, regs)
        return value is not None and value & (1 << 8 * width) - 1 == 0
    return False


def register_reason(ins, regs, stale, got, want):
    """Why may a register differ after `ins`? `stale` holds the flags that differed before it."""
    if undefined(ins, regs):
        return "undefined result of " + str(ins).split()[0]
    if ins.rflags_read & stale:
        return "computed from a flag that already differed"
    if ins.op_kind(1) == OpKind.MEMORY and all(not (a ^ b) & ~SAVED_FLAGS for a, b in zip(got, want)):
        return "loaded a saved flags word, only flag bits differ"


def flag_reason(ins, regs, stale, flag):
    """Why may this flag differ after `ins`?"""
    if ins.rflags_undefined & flag:
        return "left undefined"
    if ins.mnemonic in (M.RCL, M.RCR) and flag == 1 and operand(ins, 1, regs) & 31 != 1:
        return "left undefined"                       # OF is defined for a count of one only
    if stale & flag and not ins.rflags_modified & flag:
        return "differed before, not written"
    if stale & flag and ins.mnemonic in SHIFTS:
        return "differed before, shift by a count of zero"
    if undefined(ins, regs):
        return "computed from an undefined result"
    if ins.rflags_read & stale:
        return "computed from a flag that already differed"


def classify(trace, elf, extras):
    steps = len(trace) // m.RECORD.size - 1
    record = lambda k: m.RECORD.unpack_from(trace, k * m.RECORD.size)
    uc = Uc(UC_ARCH_X86, UC_MODE_64)
    uc.mem_map(0, 1 << 28)
    table, = struct.unpack_from("<Q", elf, 32)
    size, count = struct.unpack_from("<HH", elf, 54)
    for i in range(count):
        kind, _, offset, address, _, length = struct.unpack_from("<IIQQQQ", elf, table + i * size)
        if kind == 1:
            uc.mem_write(address, elf[offset:offset + length])
    for address, content in extras:
        uc.mem_write(address, content)
    for register, value in zip(IDS, record(0)):
        uc.reg_write(register, value)
    step, previous, regs, stale, reasons = 0, None, None, 0, (Counter(), Counter())

    def compare(uc, address, length, _):
        nonlocal step, previous, regs, stale
        want, got = record(step), uc.reg_read_batch(IDS)
        differing = iced(got[17]) ^ iced(want[17])
        if previous is not None and previous.mnemonic not in (M.CPUID, M.RDTSC):     # those ask the machine
            if got[1:17] != want[1:17]:
                why = register_reason(previous, regs, stale, got[1:17], want[1:17])
                reasons[0][why or f"NOT EXPLAINED: step {step - 1}, {previous}"] += 1
            for flag in (1 << bit for bit in range(7) if differing >> bit & 1):
                why = flag_reason(previous, regs, stale, flag)
                reasons[1][why or f"NOT EXPLAINED: step {step - 1}, {previous}"] += 1
        for i in range(1, 17):
            if got[i] != want[i]:
                uc.reg_write(IDS[i], want[i])
        previous, regs, stale = Decoder(64, want[18], ip=address).decode(), want, differing
        step += 1

    uc.hook_add(UC_HOOK_CODE, compare)
    uc.emu_start(record(0)[0], record(steps)[0])
    return step, steps, reasons


if __name__ == "__main__":
    pieces = []
    for extra in sys.argv[3:]:
        address, _, source = extra.partition("=" if "=" in extra else ":")
        pieces.append((int(address, 0), bytes.fromhex(source) if "=" in extra else open(source, "rb").read()))
    done, steps, (registers, flags) = classify(open(sys.argv[1], "rb").read(), open(sys.argv[2], "rb").read(), pieces)
    print(f"{done} of {steps} steps")
    for name, reasons in (("a register differs because of", registers), ("a flag differs because of", flags)):
        print(name)
        for why, times in reasons.most_common():
            print(f"{times:8d}  {why}")
