"""How much of a slice is the history of a few constants?

usage: constants.py TRACE SINK STEP:REGISTER [STEP:REGISTER ...]
       SINK is a register or address:length; each constant is read just before its step

Slices the result, then each constant by itself, and reports what share of the first slice
the others cover together.
"""

import sys
from concurrent.futures import ProcessPoolExecutor

from iced_x86 import Decoder, Register, RegisterExt

from mini_slice import MEMORY, RECORD, backward, lanes


def job(path, end, sink):
    """(the steps that supplied `sink` before `end`, the instruction at `end`, the register's value)"""
    data = open(path, "rb").read()
    end = len(data) // RECORD.size - 1 if end is None else end
    *regs, code = RECORD.unpack_from(data, end * RECORD.size)
    if ":" in sink:
        base, size = (int(x, 0) for x in sink.split(":"))
        live, value = range(MEMORY + base, MEMORY + base + size), None
    else:
        reg = getattr(Register, sink.upper())
        live = lanes(reg)
        value = regs[1 + RegisterExt.full_register(reg) - Register.RAX] & (1 << 8 * RegisterExt.size(reg)) - 1
    return {s for s, _ in backward(data, end, live)[0]}, str(Decoder(64, code, ip=regs[0]).decode()), value


if __name__ == "__main__":
    path, sink, *points = sys.argv[1:]
    points = [(int(step), register) for step, register in (p.split(":") for p in points)]
    with ProcessPoolExecutor() as pool:
        jobs = [pool.submit(job, path, step, register) for step, register in [(None, sink), *points]]
        whole, *rows = (j.result() for j in jobs)
    whole, covered = whole[0], set()
    for (step, reg), (steps, text, value) in zip(points, rows):
        inside = "" if steps <= whole else "   not all of them in the slice of the result"
        print(f"{step:7d}  {text:16} {reg} = {value:<20} {len(steps):6d} steps behind it{inside}")
        covered |= steps
    print(f"the result has {len(whole)} steps; {len(covered & whole)} of them ({len(covered & whole) / len(whole):.1%}) "
          "are behind these constants")
