"""Split a trace into value, bookkeeping and junk.

Three backward slices of the same run, each a superset of the one before:
  value     supplies the result, observed addresses taken as given
  address   also supplies every address that those instructions read or write through
  control   also has every jump, call and return, and supplies the computed ones
The rest is junk, as far as this run shows: nothing above ever used what it wrote.

push and pop do two things, move a value and move rsp. mini_slice.py keeps such an instruction
whole. That is safe for a slice, and it would hide junk here, so needs() keeps the two apart.
For the same reason the first row can be a little smaller than what mini_slice.py reports.

usage: junk.py TRACE REGISTER-or-ADDRESS:LENGTH
"""

import sys

from iced_x86 import Decoder, FlowControl, Register, RegisterExt

import mini_slice as m


def jumps(ins):
    """Does this instruction decide what runs next? True for direct jumps as well."""
    return ins.flow_control != FlowControl.NEXT


def everything(ins, regs):
    """effects(), with address registers counted as reads."""
    reads, writes = m.effects(ins, regs)
    for u in m.INFO.info(ins).used_registers():
        if RegisterExt.is_gpr(u.register) and u.access in m.READ:
            reads.update(m.lanes(u.register))
    return reads, writes


def needs(ins, regs, live, addresses=True, control=True):
    """(what it consumed, what it wrote), if one of the `live` bytes came from here, or if it
    is a jump and jumps count. Otherwise None."""
    reads, writes = (everything if addresses else m.effects)(ins, regs)
    hit, jump = live & writes, control and jumps(ins)
    if not hit and not jump:
        return None
    if ins.stack_pointer_increment:
        if not hit - m.STACK and not jump:
            reads = set()                   # only the new rsp was used, and not the value
        if hit & m.STACK:
            reads |= m.STACK
    return reads, writes


def count(trace, sink, addresses, control):
    live, kept, step = set(sink), 0, len(trace) // m.RECORD.size - 1
    while step:
        step -= 1
        *regs, code = m.RECORD.unpack_from(trace, step * m.RECORD.size)
        if found := needs(Decoder(64, code, ip=regs[0]).decode(), regs, live, addresses, control):
            live -= found[1]
            live |= found[0]
            kept += 1
    return kept


if __name__ == "__main__":
    data = open(sys.argv[1], "rb").read()
    if ":" in sys.argv[2]:
        base, size = (int(x, 0) for x in sys.argv[2].split(":"))
        sink = range(m.MEMORY + base, m.MEMORY + base + size)
    else:
        sink = m.lanes(getattr(Register, sys.argv[2].upper()))
    total = len(data) // m.RECORD.size - 1
    value = count(data, sink, False, False)
    address = count(data, sink, True, False)
    control = count(data, sink, True, True)
    print(f"executed {total}")
    for name, n in [("value", value), ("+ addresses", address), ("+ control", control),
                    ("junk", total - control)]:
        print(f"{name:12s} {n:8d}  {100 * n / total:5.2f}%")
