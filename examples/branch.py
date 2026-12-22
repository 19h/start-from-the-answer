"""Where two runs of the same code part, and the values that made them.

usage: branch.py A.trace B.trace [FROM-STEP]
Prints the arithmetic whose results differ between the runs, from FROM-STEP to the
first different program counter, restricted to steps that feed that jump.
"""

import sys

from iced_x86 import Decoder, Mnemonic as M

import mini_slice as m

NAMES = "rip rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15 flags".split()


def record(trace, step):
    return m.RECORD.unpack_from(trace, step * m.RECORD.size)


def results(one, two, step):
    """Every register the step changed in either run, with its value afterwards in both."""
    a, b = record(one, step), record(two, step)
    x, y = record(one, step + 1), record(two, step + 1)
    changed = [i for i in range(1, len(NAMES)) if (a[i], b[i]) != (x[i], y[i])]
    return [(NAMES[i], x[i], y[i]) for i in changed]


def divergence(one, two):
    """The last step both runs execute at the same address."""
    size = m.RECORD.size
    for at in range(0, min(len(one), len(two)), size):
        if one[at:at + 8] != two[at:at + 8]:
            return at // size - 1
    raise SystemExit("no difference")


if __name__ == "__main__":
    one, two = (open(p, "rb").read() for p in sys.argv[1:3])
    last = divergence(one, two)
    jump = Decoder(64, record(one, last)[-1], ip=record(one, last)[0]).decode()
    print(f"step {last}: {jump}  ->  {record(one, last + 1)[0]:x} or {record(two, last + 1)[0]:x}")
    kept, _ = m.backward(one, last, m.effects(jump, record(one, last))[0])
    first = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    for step, ins in reversed(kept):
        if step < first or ins.mnemonic in (M.MOV, M.PUSH, M.POP):
            continue
        values = results(one, two, step)
        if any(a != b for _, a, b in values):
            a, b = (" ".join(f"{v[0]}={v[side]:x}" for v in values) for side in (1, 2))
            print(f"{step:7d}  {record(one, step)[0]:6x}  {str(ins):24s} {a:36s} {b}")
