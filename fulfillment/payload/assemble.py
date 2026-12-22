"""Validate the checkout snapshot and wrap captured pages in a replay-only ELF.

usage: assemble.py [DIRECTORY]        the default is the directory of this file
"""

from pathlib import Path
import struct
import sys
from hashlib import sha256

p = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent).resolve()


def read(name):
    return (p / name).read_bytes()


assert (
    sha256((p.parent / "checkout.protected").read_bytes()).hexdigest()
    == "c844d46ed7d177a4e62316242b9f0edc42e0c57c420dabafaee41330e7be40fc"
)
assert struct.unpack_from("<Q", read("entry.regs"), 128)[0] == 0x400957
main = read("main.bin")
vm = read("vm.bin")
order = list(map(int, (p.parent / "mixed.txt").read_text().split()))
assert main[0x22C0 : 0x22C0 + 520] == struct.pack(
    "<65Q", *order, *([0] * (65 - len(order)))
)
# At 0x7404d7, inside the VM's section, the runtime keeps a pointer to a block on the heap.
# Where that block lies depends on the C library. The native run had it at 0xc7d020.
(block,) = struct.unpack_from("<Q", vm, 0x1404D7)
print(f"heap block at {block:#x}")
same_block = vm[:0x1404D7] + struct.pack("<Q", 0xC7D020) + vm[0x1404DF:]
# Independent native reference at the same PC, see validate.gdb.
for name, buf, want in [
    (
        "text",
        main[0x320:0xF78],
        "ea6f9c713ace7e5a6c00e96e11f3cb952f5e14578253f8ad987f9fa1d404d633",
    ),
    (
        "vm",
        same_block[0x320:0x14ED88],
        "a59d39320139d9e35d9ff73ff74badd03d618e7d0bd9d692dc2d8364e9b34c80",
    ),
]:
    actual = sha256(buf).hexdigest()
    print(name, len(buf), actual)
    assert actual == want
segments = [
    (0x400000, 5, main[:4096]),
    (0x401000, 6, main[4096:]),
    (0x600000, 5, vm),
    (0x800000, 7, read("runtime.bin")),
    (0xC6A000, 6, read("data.bin") + read("heap.bin")),
]
elf = bytearray(4096)
struct.pack_into(
    "<16sHHIQQQIHHHHHH",
    elf,
    0,
    b"\x7fELF\x02\x01\x01",
    2,
    62,
    1,
    0x400957,
    64,
    0,
    0,
    64,
    56,
    len(segments),
    0,
    0,
    0,
)
for i, (base, flags, buf) in enumerate(segments):
    assert len(buf) % 4096 == 0
    struct.pack_into(
        "<II6Q",
        elf,
        64 + 56 * i,
        1,
        flags,
        len(elf),
        base,
        base,
        len(buf),
        len(buf),
        4096,
    )
    elf.extend(buf)
(p / "checkout.snapshot.elf").write_bytes(elf)
