"""Print a stretch of a trace with every instruction marked by what it was for.

usage: anatomy.py TRACE REGISTER-or-ADDRESS:LENGTH FROM TO
  V  supplies the result
  A  supplies an address that those instructions use
  C  is a jump, a call or a return, or supplies a computed one
  .  none of the above: no marked instruction ever used what it wrote
"""

import sys

from iced_x86 import Decoder, Register

import junk
import mini_slice as m


def steps(trace, sink, addresses, control):
    live, kept, step = set(sink), set(), len(trace) // m.RECORD.size - 1
    while step:
        step -= 1
        *regs, code = m.RECORD.unpack_from(trace, step * m.RECORD.size)
        if found := junk.needs(Decoder(64, code, ip=regs[0]).decode(), regs, live, addresses, control):
            live -= found[1]
            live |= found[0]
            kept.add(step)
    return kept


if __name__ == "__main__":
    data = open(sys.argv[1], "rb").read()
    if ":" in sys.argv[2]:
        base, size = (int(x, 0) for x in sys.argv[2].split(":"))
        sink = range(m.MEMORY + base, m.MEMORY + base + size)
    else:
        sink = m.lanes(getattr(Register, sys.argv[2].upper()))
    value = steps(data, sink, False, False)
    address = steps(data, sink, True, False)
    control = steps(data, sink, True, True)
    names = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
    for step in range(int(sys.argv[3]), int(sys.argv[4])):
        before = m.RECORD.unpack_from(data, step * m.RECORD.size)
        after = m.RECORD.unpack_from(data, (step + 1) * m.RECORD.size)
        ins = Decoder(64, before[-1], ip=before[0]).decode()
        mark = "V" if step in value else "A" if step in address else "C" if step in control else "."
        effect = " ".join(f"{n}={v:x}" for n, u, v in zip(names, before[1:], after[1:]) if u != v)
        print(f"{step:7d} {mark} {before[0]:6x}  {str(ins):34s} {effect}")
