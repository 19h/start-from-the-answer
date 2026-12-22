"""Where does a backward walk end? List the bytes that a result was made from and that nothing
in the recording wrote, by the segment of the ELF file they live in. Then name the inputs that
the walk never arrived at.

usage: frontier.py TRACE ELF SINK [INPUT...]        SINK and INPUT are registers or address:length
"""

import struct
import sys

from iced_x86 import Register

from mini_slice import MEMORY, RECORD, backward, lanes


def segments(path):
    """(name, first address, end) of every PT_LOAD segment."""
    elf = open(path, "rb").read()
    table, = struct.unpack_from("<Q", elf, 32)
    size, count = struct.unpack_from("<HH", elf, 54)
    for i in range(count):
        kind, flags, _, address, _, _, length = struct.unpack_from("<IIQQQQQ", elf, table + i * size)
        if kind == 1:
            name = "".join(c if flags & bit else "-" for c, bit in (("r", 4), ("w", 2), ("x", 1)))
            yield name, address, address + length


def runs(cells):
    """Sorted addresses as [first, end) pairs."""
    out = []
    for c in cells:
        if out and c == out[-1][1]:
            out[-1][1] = c + 1
        else:
            out.append([c, c + 1])
    return out


def place(text):
    """The bytes of a register or of address:length."""
    if ":" in text:
        base, size = (int(x, 0) for x in text.split(":"))
        return range(MEMORY + base, MEMORY + base + size)
    return lanes(getattr(Register, text.upper()))


if __name__ == "__main__":
    trace, elf, sink, *named = sys.argv[1:]
    data = open(trace, "rb").read()
    steps, observed = len(data) // RECORD.size - 1, place(sink)
    inputs = {cell for name in named for cell in place(name)}

    kept, frontier = backward(data, steps, observed)
    unreached = inputs - frontier

    memory = sorted(x - MEMORY for x in frontier if x >= MEMORY)
    print(f"{len(kept)} steps kept. The walk ends at {len(frontier) - len(memory)} bytes of registers "
          f"and flags, and at {len(memory)} bytes of memory:")
    for name, first, end in [*segments(elf), ("no segment", 0, 2**64)]:
        cells = [c for c in memory if first <= c < end]
        memory = [c for c in memory if not first <= c < end]
        if cells:
            pieces = runs(cells)
            where = ", ".join(f"{a:x}+{b - a:x}" for a, b in pieces) if len(pieces) < 9 else f"{len(pieces)} pieces"
            print(f"  {name:10}  {len(cells):6d} bytes   {where}")
    if named:
        lost = [name for name in named if not unreached.isdisjoint(place(name))]
        print(f"{len(unreached)} of {len(inputs)} input bytes not reached{': ' if lost else ''}{', '.join(lost)}")
