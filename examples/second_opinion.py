"""Replay a recorded run on a second, unrelated CPU emulator and compare every step.

usage: second_opinion.py TRACE ELF SINK [ADDRESS:FILE | ADDRESS=HEXBYTES ...]

The trace came from RAX. Here Unicorn, whose CPU is QEMU's, starts from the first record and
runs to the address of the last one. Before each instruction the registers and flags are
compared with the recording. What cpuid and rdtsc return is a property of the machine, not
of the program, so those results are taken from the recording.

Two correct CPUs may still disagree, because x86 leaves some results undefined. A protector
cannot depend on those. So the second half asks, walking backward from SINK, whether any
differing byte was ever needed for the result, an address or a jump.
"""

import struct
import sys
from collections import Counter

from iced_x86 import Decoder, Mnemonic as M, Register
from unicorn import UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_64, Uc
from unicorn import x86_const as x86

import mini_slice as m
from junk import needs

NAMES = "RIP RAX RCX RDX RBX RSP RBP RSI RDI R8 R9 R10 R11 R12 R13 R14 R15 EFLAGS".split()
IDS = [getattr(x86, f"UC_X86_REG_{n}") for n in NAMES]
# EFLAGS position -> the bit iced-x86 uses for the same flag: CF PF AF ZF SF DF OF
FLAG = {0: 4, 2: 5, 4: 3, 6: 2, 7: 1, 10: 6, 11: 0}


def replay(trace, elf, extras):
    """Run the region in Unicorn. Return {step: differing bytes and flags} and the counts."""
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

    step, differ, environment, machine = 0, {}, 0, False

    def compare(uc, address, length, _):
        nonlocal step, environment, machine
        *want, code = record(step)
        if address != want[0]:
            print(f"step {step}: at {address:#x}, recorded {want[0]:#x}")
            return uc.emu_stop()
        if machine:                                  # the previous instruction asked the machine
            environment += 1
            for i in range(1, 5):
                uc.reg_write(IDS[i], want[i])
        got = uc.reg_read_batch(IDS)
        if got[1:] != tuple(want[1:]):
            places = {8 * r + b for r in range(16) for b in range(8)
                      if (got[r + 1] ^ want[r + 1]) >> 8 * b & 255}
            places |= {m.FLAGS + own for bit, own in FLAG.items() if (got[17] ^ want[17]) >> bit & 1}
            if places:
                differ[step] = places
        machine = Decoder(64, code, ip=address).decode().mnemonic in (M.CPUID, M.RDTSC, M.RDTSCP)
        step += 1

    uc.hook_add(UC_HOOK_CODE, compare)
    uc.emu_start(record(0)[0], record(steps)[0])
    return steps, step, differ, environment, uc.reg_read_batch(IDS[:17]) == record(steps)[:17]


def needed(trace, sink, differ):
    """Differing bytes that the result, an address or a computed jump depended on."""
    live, bad = set(sink), Counter()
    step = len(trace) // m.RECORD.size - 1
    while step:
        step -= 1
        *regs, code = m.RECORD.unpack_from(trace, step * m.RECORD.size)
        ins = Decoder(64, code, ip=regs[0]).decode()
        if found := needs(ins, regs, live):
            live -= found[1]
            live |= found[0]
        if step in differ and (both := live & differ[step]):
            bad[str(ins).split()[0], min(both) // 8 if min(both) < m.FLAGS else "flags"] += 1
    return bad


if __name__ == "__main__":
    data = open(sys.argv[1], "rb").read()
    if ":" in sys.argv[3]:
        base, length = (int(x, 0) for x in sys.argv[3].split(":"))
        sink = range(m.MEMORY + base, m.MEMORY + base + length)
    else:
        sink = m.lanes(getattr(Register, sys.argv[3].upper()))
    extras = []
    for extra in sys.argv[4:]:
        address, _, source = extra.partition("=" if "=" in extra else ":")
        extras.append((int(address, 0), bytes.fromhex(source) if "=" in extra else open(source, "rb").read()))
    steps, done, differ, environment, equal = replay(data, open(sys.argv[2], "rb").read(), extras)
    registers = sum(any(p < m.FLAGS for p in v) for v in differ.values())
    flags = sum(any(p >= m.FLAGS for p in v) for v in differ.values())
    print(f"{done} of {steps} steps at the same address, final registers {'equal' if equal else 'DIFFER'}")
    print(f"{environment} results of cpuid and rdtsc taken from the recording")
    print(f"a register differs before {registers} steps, a flag before {flags}")
    if done == steps:
        bad = needed(data, sink, differ)
        print(f"needed for the result, an address or a jump: {sum(bad.values())}", dict(bad.most_common(8)) or "")
