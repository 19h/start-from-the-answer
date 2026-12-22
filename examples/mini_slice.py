"""A backward slicer for 159-byte register traces, small enough to print.

usage: mini_slice.py TRACE SINK        SINK is a register or address:length
"""

import struct
import sys

from iced_x86 import (Decoder, InstructionInfoFactory, MemorySizeExt, OpAccess, OpKind,
                      Register, RegisterExt)

RECORD = struct.Struct("<18Q15s")  # rip, rax rcx rdx rbx rsp rbp rsi rdi r8-r15, rflags, code
FLAGS, MEMORY = 128, 256           # one number per byte: registers 0-127, flags 128-159, memory
READ = {OpAccess.READ, OpAccess.READ_WRITE, OpAccess.COND_READ, OpAccess.READ_COND_WRITE,
        OpAccess.COND_WRITE}       # a write that may not happen also keeps the old value
WRITE = {OpAccess.WRITE, OpAccess.READ_WRITE, OpAccess.COND_WRITE, OpAccess.READ_COND_WRITE}
INFO = InstructionInfoFactory()


def lanes(reg):
    """The bytes a register name covers: eax is four of rax's eight, ah is the second."""
    first = 8 * (RegisterExt.full_register(reg) - Register.RAX)
    first += Register.AH <= reg <= Register.BH
    return range(first, first + RegisterExt.size(reg))


STACK = set(lanes(Register.RSP))


def effects(ins, regs):
    """(reads, writes) of one executed instruction, as sets of bytes and flags."""
    info = INFO.info(ins)
    reads = {FLAGS + b for b in range(32) if ins.rflags_read >> b & 1}
    writes = {FLAGS + b for b in range(32) if ins.rflags_modified >> b & 1}
    address = set()
    for m in info.used_memory():
        value = lambda r: regs[1 + RegisterExt.full_register(r) - Register.RAX] if r else 0
        at = (m.displacement + value(m.base) + m.scale * value(m.index)) % 2**64 + MEMORY
        cells = range(at, at + MemorySizeExt.size(m.memory_size))
        if m.access in READ - {OpAccess.COND_WRITE}:
            reads.update(cells)
        if m.access in WRITE:
            writes.update(cells)
        address |= {m.base, m.index}
    for u in info.used_registers():
        if RegisterExt.is_gpr(u.register):
            if u.access in WRITE:
                writes.update(lanes(u.register))
            if u.access in READ and u.register not in address:
                reads.update(lanes(u.register))
    for i in range(ins.op_count):  # mov [rax],rax reads rax as data as well as address
        if ins.op_kind(i) == OpKind.REGISTER and info.op_access(i) in READ:
            if RegisterExt.is_gpr(ins.op_register(i)):
                reads.update(lanes(ins.op_register(i)))
    return reads, writes


def backward(trace, step, live):
    """Every step before `step` that supplied one of the `live` bytes, newest first."""
    live, kept = set(live), []
    while step and live:
        step -= 1
        *regs, code = RECORD.unpack_from(trace, step * RECORD.size)
        ins = Decoder(64, code, ip=regs[0]).decode()
        reads, writes = effects(ins, regs)
        if hit := live & writes:
            if ins.stack_pointer_increment and hit & STACK:
                reads |= STACK     # push and pop also compute a new rsp from the old one
            live = live - writes | reads
            kept.append((step, ins))
    return kept, live


if __name__ == "__main__":
    data = open(sys.argv[1], "rb").read()
    if ":" in sys.argv[2]:
        base, size = (int(x, 0) for x in sys.argv[2].split(":"))
        sink = range(MEMORY + base, MEMORY + base + size)
    else:
        sink = lanes(getattr(Register, sys.argv[2].upper()))
    steps = len(data) // RECORD.size - 1
    kept, _ = backward(data, steps, sink)
    print(f"{steps} executed, {len(kept)} supply {sys.argv[2]}")
