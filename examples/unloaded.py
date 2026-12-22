"""Loads from memory that nobody filled: no segment of the ELF file covers it, and the run has not
written it either. On flat memory such a load returns zero and nothing complains.

usage: unloaded.py TRACE ELF [FIRST:END]      FIRST:END is a range to treat as missing

It needs nothing but the recording, and reports every byte once, at its first load. Memory that the
harness filled with --load counts as nobody's, unless a segment covers it. A replay with page
permissions finds more: writes to read-only memory, and jumps into data.
"""

import sys

from iced_x86 import Decoder

from frontier import runs, segments
from mini_slice import MEMORY, RECORD, effects


def unloaded(trace, filled):
    """(step, instruction, addresses) for each load of a byte that neither `filled` nor the run explains."""
    known = set()
    for step in range(len(trace) // RECORD.size - 1):
        *regs, code = RECORD.unpack_from(trace, step * RECORD.size)
        ins = Decoder(64, code, ip=regs[0]).decode()
        reads, writes = effects(ins, regs)
        lost = [c - MEMORY for c in reads if c >= MEMORY and c not in known and not filled(c - MEMORY)]
        if lost:
            yield step, ins, sorted(lost)
            known.update(c + MEMORY for c in lost)
        known.update(c for c in writes if c >= MEMORY)


if __name__ == "__main__":
    data = open(sys.argv[1], "rb").read()
    covered = [(first, end) for _, first, end in segments(sys.argv[2])]
    missing = [tuple(int(x, 0) for x in r.split(":")) for r in sys.argv[3:]]
    inside = lambda address, ranges: any(first <= address < end for first, end in ranges)
    found = list(unloaded(data, lambda a: inside(a, covered) and not inside(a, missing)))
    for step, ins, lost in found[:10]:
        print(f"{step:7d}  {ins.ip:6x}  {str(ins):30}  {', '.join(f'{a:x}+{b - a:x}' for a, b in runs(lost))}")
    print(f"{len(data) // RECORD.size - 1} steps, {len(found)} of them load memory that nobody filled")
