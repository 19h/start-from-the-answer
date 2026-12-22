import struct

from iced_x86 import Decoder
from iced_x86 import Register as R
from iced_x86 import RegisterExt as Reg

record = struct.Struct("<18Q15s")

# XMM register lanes live far above guest memory lanes (256 + address), so
# that no guest address can collide with them.
XMM_BASE = 1 << 41


names = [
    "rax",
    "rcx",
    "rdx",
    "rbx",
    "rsp",
    "rbp",
    "rsi",
    "rdi",
    "r8",
    "r9",
    "r10",
    "r11",
    "r12",
    "r13",
    "r14",
    "r15",
]


def index(reg):
    return Reg.full_register(reg) - R.RAX


def lanes(reg):
    if Reg.is_xmm(reg):
        start = XMM_BASE + 16 * (reg - R.XMM0)
        return range(start, start + 16)
    assert Reg.is_gpr(reg)
    start = index(reg) * 8 + int(R.AH <= reg <= R.BH)
    return range(start, start + Reg.size(reg))


def label(x):
    if x >= XMM_BASE:
        return f"xmm{(x - XMM_BASE) // 16}.{(x - XMM_BASE) % 16}"
    if x < 128:
        return names[x // 8]
    if x < 160:
        return f"flag{x - 128}"
    return f"[{x - 256:#x}]"


def records(n):
    for *regs, code in record.iter_unpack(open(f"{n}.trace", "rb").read()):
        yield regs, Decoder(64, code, ip=regs[0]).decode()


if __name__ == "__main__":
    import collections
    import sys

    rows = list(records(sys.argv[1]))
    print(collections.Counter(str(i).split()[0] for _, i in rows))
    for k, (r, i) in list(enumerate(rows))[-22:]:
        print(k, hex(r[0]), i)
