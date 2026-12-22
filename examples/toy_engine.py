"""A table-driven primitive that byte-level slicing cannot see through, and a query that can.

usage: toy_engine.py HARNESS OBJECT       HARNESS is experiment's fib-trace, OBJECT is toy.o:
  clang --target=x86_64-unknown-linux-gnu -O1 -ffreestanding -fno-vectorize -fno-unroll-loops -c toy.c -o toy.o
"""

import os
import random
import struct
import subprocess
import sys
import tempfile

import mini_slice as m
from junk import count

CODE, A, B, OUT, TABLE = 0x400000, 0x500000, 0x501000, 0x502000, 0x503000
MASK32 = 0xFFFFFFFF


def make_table(seed=2):
    """A digit adder whose carry is hidden in a shuffled 16-value state.

    Every state also has its own XOR masks for the two operands and the result, so the
    stored form of a digit depends on the data that came before it.
    """
    rng = random.Random(seed)
    number = list(range(16))                  # (carry, k) -> state number
    rng.shuffle(number)
    number = [number[(i + number.index(0)) % 16] for i in range(16)]  # start: carry 0, state 0
    masks = [[rng.randrange(4) for _ in range(3)] for _ in range(16)]
    table, nxt = bytearray(256), {}
    for logical in range(16):
        carry, k, s = logical & 1, logical >> 1, number[logical]
        for x in range(4):
            for y in range(4):
                total = x + y + carry
                to = number[(total >> 2) | ((5 * k + 3) % 8) << 1]
                ma, mb, mo = masks[s]
                table[s << 4 | (x ^ ma) << 2 | (y ^ mb)] = to << 2 | (total & 3) ^ mo
    return bytes(table), masks


TABLE_BYTES, MASKS = make_table()


def digits(x):
    return [x >> 2 * i & 3 for i in range(16)]


def encode(x, y):
    """The stored digits that make the primitive see the words x and y."""
    s, a, b = 0, bytearray(), bytearray()
    for dx, dy in zip(digits(x), digits(y)):
        a.append(dx ^ MASKS[s][0])
        b.append(dy ^ MASKS[s][1])
        s = TABLE_BYTES[s << 4 | a[-1] << 2 | b[-1]] >> 2
    return bytes(a), bytes(b)


def decode(a, b, out):
    s, word = 0, 0
    for i in range(16):
        word |= (out[i] ^ MASKS[s][2]) << 2 * i
        s = TABLE_BYTES[s << 4 | a[i] << 2 | b[i]] >> 2
    return word


def elf(code):
    """The smallest ET_EXEC file with one segment at CODE."""
    head = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 2, 62, 1, CODE, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    return head + struct.pack("<IIQQQQQQ", 1, 5, 120, CODE, CODE, len(code), len(code), 4096) + code


def text(path):
    """The .text section of a relocatable object without relocations."""
    raw = open(path, "rb").read()
    table, size, number, names = struct.unpack_from("<Q", raw, 40)[0], *struct.unpack_from("<HHH", raw, 58)
    rows = [struct.unpack_from("<IIQQQQ", raw, table + i * size) for i in range(number)]
    strings = rows[names][4]
    for name, _, _, _, at, length in rows:
        if raw[strings + name:].startswith(b".text\0"):
            return raw[at:at + length]
    raise SystemExit("no .text")


class Primitive:
    def __init__(self, harness, obj):
        self.harness, self.dir = harness, tempfile.mkdtemp()
        code = text(obj)
        self.stop = CODE + len(code) + 16
        self.write("image", elf(code + bytes(32)))
        self.write("table", TABLE_BYTES)

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, data):
        with open(self.path(name), "wb") as f:
            f.write(data)

    def __call__(self, x, y, trace=None):
        """Run the machine code in RAX on two chosen words."""
        a, b = encode(x, y)
        self.write("a", a), self.write("b", b), self.write("ret", struct.pack("<Q", self.stop))
        command = [self.harness, self.path("image"), "--start", hex(CODE), "--stop", hex(self.stop),
                   "--reg", f"rdi={A:#x}", "--reg", f"rsi={B:#x}", "--reg", f"rdx={OUT:#x}",
                   "--reg", f"rcx={TABLE:#x}", "--dump", f"{OUT:#x}:16:{self.path('out')}"]
        for at, name in ((A, "a"), (B, "b"), (TABLE, "table"), (0xF00000, "ret")):
            command += ["--load", f"{at:#x}:{self.path(name)}"]
        if trace:
            command += ["--trace", trace]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        return decode(a, b, open(self.path("out"), "rb").read())


if __name__ == "__main__":
    f = Primitive(*sys.argv[1:3])
    trace = f.path("toy.trace")
    print(f"f(0x12345678, 0x0badf00d) = {f(0x12345678, 0x0BADF00D, trace):#x}")

    data = open(trace, "rb").read()
    total, sink = len(data) // m.RECORD.size - 1, range(m.MEMORY + OUT, m.MEMORY + OUT + 16)
    kept, live = m.backward(data, total, sink)
    inputs = [x for x in live if m.MEMORY + A <= x < m.MEMORY + A + 16 or m.MEMORY + B <= x < m.MEMORY + B + 16]
    cells = [x for x in live if m.MEMORY + TABLE <= x < m.MEMORY + TABLE + 256]
    print(f"value slice:   {len(kept)} of {total} instructions; "
          f"input bytes it reads: {len(inputs)}; table cells it reads: {len(cells)}")
    print(f"with addresses: {count(data, sink, True, False)} of {total} instructions")

    # Ask the function instead. Guess a family, fit it, then try to break it.
    rng = random.Random(1)
    words = [0, 1, MASK32, 0x80000000, 0x7FFFFFFF] + [rng.getrandbits(32) for _ in range(10)]
    pairs = [(x, y) for x in words[:5] for y in words[:5]] + list(zip(words[5:], words[:4:-1]))
    zero = f(0, 0)
    xor = sum(f(x, y) != zero ^ x ^ y for x, y in pairs)
    add = sum(f(x, y) != (zero + x + y) & MASK32 for x, y in pairs)
    print(f"{len(pairs)} queries: x ^ y ^ {zero:#x} wrong on {xor}, x + y + {zero:#x} wrong on {add}")
