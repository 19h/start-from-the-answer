"""Replay two captures of the packed build and compare them step by step.

usage: recapture.py DIRECTORY        with a checkout.snapshot.elf from assemble.py

The other capture is the one in this directory. Replays the mixed order from both, and
compares addresses, code bytes, registers and the seven results. A capture that was made with
another C library has its heap block somewhere else, so some registers may differ. The
addresses and the results may not.
"""

import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORD = struct.Struct("<18Q15s")
NAMES = "rip rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15 rflags".split()


def replay(image, work, name):
    """The recording and the seven results. The order is the one in the captured memory."""
    trace, out = work / f"{name}.trace", work / f"{name}.out"
    subprocess.run([HERE.parents[1] / "experiment/target/release/fib-trace", image, "--start", "0x400957",
                    "--stop", "0x400ada", "--reg", "rdi=0x400d9c", "--stub", "0x400840",
                    "--trace", trace, "--dump", f"0x402280:56:{out}"], check=True, stdout=subprocess.DEVNULL)
    data = trace.read_bytes()
    trace.unlink()
    return data, struct.unpack("<7Q", out.read_bytes())


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    (one, first), (two, second) = (replay(d / "checkout.snapshot.elf", work, n) for d, n in ((HERE, "stored"), (work, "new")))
    size, differing, registers = RECORD.size, 0, Counter()
    for at in range(0, min(len(one), len(two)), size):
        a, b = one[at:at + size], two[at:at + size]
        if a != b:
            a, b = RECORD.unpack(a), RECORD.unpack(b)
            differing += 1
            registers.update(n for n, x, y in zip(NAMES, a, b) if x != y)
    assert first == second, (first, second)
    assert len(one) == len(two) and not registers["rip"], "the two replays take different paths"
    print(f"{len(one) // size - 1} steps in both, the same address at every one, the same seven results")
    print(f"{differing} records differ in some register:", dict(registers.most_common()))
