"""Trace-guided lift that keeps table indices and short branches symbolic.

slice.py and symbolic.py follow values through registers, memory and flags at
the addresses one run used.  That loses any dependence carried by a lookup
index or by a branch.  This lifter executes the recorded path itself:

* every value is either a concrete integer or a node of an expression graph
  that also carries its value in the recorded run;
* a load whose address depends on an input becomes a LOAD node over the
  initial memory image, so the index stays in the expression (if the page was
  written during the run, the recorded address is kept and recorded as a path
  constraint instead);
* a store whose address depends on an input keeps the recorded address, which
  is recorded as a path constraint;
* a conditional branch on an input that only skips a short straight-line block
  is merged into if-then-else values (the skipped block is decoded from the
  image when the recorded run did not execute it);
* any other input-dependent branch or indirect target becomes a recorded path
  constraint;
* every register is compared with the trace before every instruction.

The result can be evaluated for other inputs with Lift.evaluate, which also
reports whether the path constraints still hold.

  python concolic.py TRACE --image ELF [--load addr:file]...
         --sym REGISTER_OR_ADDRESS:BYTES=NAME [--sym ...]... --sink REGISTER_OR_ADDRESS:BYTES
         [--eval NAME=VALUE,NAME=VALUE]...

  python concolic.py fact5.trace --image factorial --sym rdi:8=n --sink rax --eval n=5 --eval n=6
"""

import argparse
import mmap
import struct
from pathlib import Path

from iced_x86 import ConditionCode as CC
from iced_x86 import Decoder, FlowControl, MemorySizeExt, Mnemonic, OpKind
from iced_x86 import Register as R
from iced_x86 import RegisterExt as Reg

from inspect_trace import names, record

M64 = (1 << 64) - 1
INPUT, AND, OR, XOR, ADD, SUB, MUL, SHL, SHR, SAR, ULT, EQ, ITE, LOAD, SEXT = range(15)
OPNAMES = "input and or xor add sub mul shl shr sar ult eq ite load sext".split()
IMMEDIATES = {
    OpKind.IMMEDIATE8, OpKind.IMMEDIATE16, OpKind.IMMEDIATE32, OpKind.IMMEDIATE64,
    OpKind.IMMEDIATE8TO16, OpKind.IMMEDIATE8TO32, OpKind.IMMEDIATE8TO64,
    OpKind.IMMEDIATE32TO64,
}  # fmt: skip
LOW_SIZE = 0x1100000  # flat low memory: stack, small ELF images, scratch objects


class Unsupported(Exception):
    pass


class Lift:
    """Expression graph plus the machine state while a trace is followed.

    A value is a non-negative int (concrete) or ~node_id (negative, symbolic).
    """

    def __init__(self):
        self.op, self.a, self.b, self.c, self.w = [], [], [], [], []
        self.val, self.bits = [], []
        self.inputs = []  # (name, width)
        self.reg = [0] * 16
        self.xmm = {}
        self.flags = ("const", 2)
        self.low = bytearray(LOW_SIZE)
        self.high_base, self.high = 1 << 62, bytearray()
        self.sym = {}  # address -> (value, byte index) for symbolic bytes
        self.dirty = set()  # pages written since the start
        self.journal = None
        self.guard = None
        self.constraints = []  # (value, expected, step, text)
        self.merged = 0
        self.loads = 0

    # ---- expression nodes -------------------------------------------------
    def node(self, op, a, b, c, w, val, bits):
        self.op.append(op), self.a.append(a), self.b.append(b), self.c.append(c)
        self.w.append(w), self.val.append(val), self.bits.append(bits)
        return ~(len(self.op) - 1)

    def v(self, x):
        return x if x >= 0 else self.val[~x]

    def nbits(self, x):
        return x.bit_length() if x >= 0 else self.bits[~x]

    def band(self, a, b):
        if a >= 0 and b >= 0:
            return a & b
        if a >= 0:
            a, b = b, a
        if b >= 0:
            width = self.bits[~a]
            if b & ((1 << width) - 1) == (1 << width) - 1:
                return a
            if b == 0:
                return 0
            bits = min(width, b.bit_length())
        elif a == b:
            return a
        else:
            bits = min(self.bits[~a], self.bits[~b])
        return self.node(AND, a, b, 0, 0, self.v(a) & self.v(b), bits)

    def bor(self, a, b):
        if a >= 0 and b >= 0:
            return a | b
        if a == 0 or a == b:
            return b
        if b == 0:
            return a
        bits = max(self.nbits(a), self.nbits(b))
        return self.node(OR, a, b, 0, 0, self.v(a) | self.v(b), bits)

    def bxor(self, a, b):
        if a >= 0 and b >= 0:
            return a ^ b
        if a == b:
            return 0
        if a == 0:
            return b
        if b == 0:
            return a
        bits = max(self.nbits(a), self.nbits(b))
        return self.node(XOR, a, b, 0, 0, self.v(a) ^ self.v(b), bits)

    def trunc(self, a, w):
        return self.band(a, (1 << w) - 1)

    def add(self, a, b, w):
        mask = (1 << w) - 1
        if a >= 0 and b >= 0:
            return (a + b) & mask
        if a == 0:
            return self.trunc(b, w)
        if b == 0:
            return self.trunc(a, w)
        return self.node(ADD, a, b, 0, w, (self.v(a) + self.v(b)) & mask, w)

    def sub(self, a, b, w):
        mask = (1 << w) - 1
        if a >= 0 and b >= 0:
            return (a - b) & mask
        if a == b:
            return 0
        if b == 0:
            return self.trunc(a, w)
        return self.node(SUB, a, b, 0, w, (self.v(a) - self.v(b)) & mask, w)

    def mul(self, a, b, w):
        mask = (1 << w) - 1
        if a >= 0 and b >= 0:
            return (a * b) & mask
        if a == 0 or b == 0:
            return 0
        if a == 1:
            return self.trunc(b, w)
        if b == 1:
            return self.trunc(a, w)
        return self.node(MUL, a, b, 0, w, (self.v(a) * self.v(b)) & mask, w)

    def shl(self, a, n, w):
        mask = (1 << w) - 1
        if a >= 0 and n >= 0:
            return (a << n) & mask
        if n == 0:
            return self.trunc(a, w)
        bits = min(w, self.nbits(a) + n) if n >= 0 else w
        return self.node(SHL, a, n, 0, w, (self.v(a) << self.v(n)) & mask, bits)

    def shr(self, a, n):
        if a >= 0 and n >= 0:
            return a >> n
        if n == 0:
            return a
        bits = max(self.nbits(a) - n, 0) if n >= 0 else self.nbits(a)
        if not bits:
            return 0
        return self.node(SHR, a, n, 0, 0, self.v(a) >> self.v(n), bits)

    def sar(self, a, n, w):
        def signed(x):
            return x - (1 << w) if x >> (w - 1) else x

        value = (signed(self.v(a)) >> self.v(n)) & ((1 << w) - 1)
        if a >= 0 and n >= 0:
            return value
        return self.node(SAR, a, n, 0, w, value, w)

    def sext(self, a, src, dst):
        value = self.v(a)
        value = (value - (1 << src) if value >> (src - 1) else value) & ((1 << dst) - 1)
        return value if a >= 0 else self.node(SEXT, a, 0, src, dst, value, dst)

    def ult(self, a, b):
        if a >= 0 and b >= 0:
            return int(a < b)
        return self.node(ULT, a, b, 0, 0, int(self.v(a) < self.v(b)), 1)

    def eq(self, a, b):
        if a >= 0 and b >= 0:
            return int(a == b)
        if a == b:
            return 1
        return self.node(EQ, a, b, 0, 0, int(self.v(a) == self.v(b)), 1)

    def ite(self, cond, a, b):
        if cond >= 0:
            return a if cond else b
        if a == b:
            return a
        value = self.v(a) if self.val[~cond] else self.v(b)
        return self.node(ITE, a, b, cond, 0, value, max(self.nbits(a), self.nbits(b)))

    def msb(self, a, w):
        return self.band(self.shr(a, w - 1), 1)

    def new_input(self, name, width, value):
        self.inputs.append((name, width))
        return self.node(INPUT, len(self.inputs) - 1, 0, 0, width, value, width)

    # ---- memory -----------------------------------------------------------
    def map(self, base, data):
        if base + len(data) <= LOW_SIZE:
            self.low[base : base + len(data)] = data
            return
        if not self.high:
            self.high_base = base & ~0xFFFF
        end = base + len(data) - self.high_base
        assert base >= self.high_base, "map high segments in ascending order"
        if end > len(self.high):
            self.high.extend(bytes(end - len(self.high)))
        self.high[base - self.high_base : end] = data

    def freeze(self):
        self.low0, self.high0 = bytes(self.low), bytes(self.high)

    def raw(self, addr, size):
        if addr >= self.high_base:
            at = addr - self.high_base
            return self.high[at : at + size]
        return self.low[addr : addr + size]

    def initial(self, addr, size):
        if addr >= self.high_base:
            at = addr - self.high_base
            data = self.high0[at : at + size]
        else:
            data = self.low0[addr : addr + size]
        return int.from_bytes(data, "little") if len(data) == size else None

    def read(self, addr, size):
        if addr < 0:  # address depends on an input: a lookup in the initial image
            at = self.val[~addr]
            if any(page in self.dirty for page in {at >> 12, (at + size - 1) >> 12}):
                self.pin(addr, "load address in written memory")
                return self.read(at, size)
            self.loads += 1
            return self.node(LOAD, addr, 0, 0, size, self.initial(at, size), 8 * size)
        sym = self.sym
        if sym:
            for i in range(size):
                if addr + i in sym:
                    return self.read_mixed(addr, size)
        return int.from_bytes(self.raw(addr, size), "little")

    def read_mixed(self, addr, size):
        result, i = 0, 0
        while i < size:
            entry = self.sym.get(addr + i)
            j = i + 1
            if entry is None:
                while j < size and addr + j not in self.sym:
                    j += 1
                piece = int.from_bytes(self.raw(addr + i, j - i), "little")
            else:
                value, first = entry
                while j < size and self.sym.get(addr + j) == (value, first + j - i):
                    j += 1
                piece = self.trunc(self.shr(value, 8 * first), 8 * (j - i))
            result = self.bor(result, self.shl(piece, 8 * i, 8 * size))
            i = j
        return result

    def write(self, addr, size, value):
        if addr < 0:  # keep the recorded address and record that assumption
            self.pin(addr, "store address")
            addr = self.val[~addr]
        if self.journal is not None:
            self.journal.append((addr, size, self.read(addr, size)))
        data = self.v(value).to_bytes(size, "little")
        if addr >= self.high_base:
            at = addr - self.high_base
            self.high[at : at + size] = data
        else:
            self.low[addr : addr + size] = data
        self.dirty.add(addr >> 12)
        self.dirty.add((addr + size - 1) >> 12)
        sym = self.sym
        if value >= 0:
            if sym:
                for i in range(size):
                    sym.pop(addr + i, None)
        else:
            for i in range(size):
                sym[addr + i] = (value, i)

    # ---- flags ------------------------------------------------------------
    def carry(self, st):
        kind = st[0]
        if kind == "const":
            return st[1] & 1
        if kind == "logic":
            return 0
        if kind == "add":
            return self.ult(st[4], st[2])
        if kind == "sub":
            return self.ult(st[2], st[3])
        if kind in ("inc", "dec"):
            return self.carry(st[4])
        if kind == "shl":
            return self.band(self.shr(st[2], st[1] - st[3]), 1)
        if kind == "shr":
            return self.band(self.shr(st[2], st[3] - 1), 1)
        if kind == "bt":
            return st[1]
        if kind == "sbb":
            return st[5]
        if kind == "merge":
            return self.ite(st[1], self.carry(st[2]), self.carry(st[3]))
        raise Unsupported(f"carry flag after {kind}")

    def result(self, st):
        kind = st[0]
        if kind == "logic":
            return st[1], st[2]
        if kind in ("add", "sub", "shl", "shr", "sbb"):
            return st[1], st[4]
        if kind in ("inc", "dec"):
            return st[1], st[3]
        raise Unsupported(f"result flags after {kind}")

    def zero(self, st):
        if st[0] == "const":
            return st[1] >> 6 & 1
        if st[0] == "bt":
            return self.zero(st[2])
        if st[0] == "merge":
            return self.ite(st[1], self.zero(st[2]), self.zero(st[3]))
        return self.eq(self.result(st)[1], 0)

    def sign(self, st):
        if st[0] == "const":
            return st[1] >> 7 & 1
        if st[0] == "merge":
            return self.ite(st[1], self.sign(st[2]), self.sign(st[3]))
        w, r = self.result(st)
        return self.msb(r, w)

    def overflow(self, st):
        kind = st[0]
        if kind == "const":
            return st[1] >> 11 & 1
        if kind == "logic":
            return 0
        if kind == "merge":
            return self.ite(st[1], self.overflow(st[2]), self.overflow(st[3]))
        if kind in ("add", "sub"):
            w, a, b, r = st[1:5]
        elif kind in ("inc", "dec"):
            w, a, b, r = st[1], st[2], 1, st[3]
        else:
            raise Unsupported(f"overflow flag after {kind}")
        if kind in ("add", "inc"):
            return self.msb(self.band(self.bxor(a, r), self.bxor(b, r)), w)
        return self.msb(self.band(self.bxor(a, b), self.bxor(a, r)), w)

    def cond(self, code):
        st = self.flags
        if code in (CC.B, CC.AE):
            value = self.carry(st)
        elif code in (CC.E, CC.NE):
            value = self.zero(st)
        elif code in (CC.BE, CC.A):
            value = self.bor(self.carry(st), self.zero(st))
        elif code in (CC.S, CC.NS):
            value = self.sign(st)
        elif code in (CC.L, CC.GE):
            value = self.bxor(self.sign(st), self.overflow(st))
        elif code in (CC.LE, CC.G):
            value = self.bor(self.zero(st), self.bxor(self.sign(st), self.overflow(st)))
        elif code in (CC.O, CC.NO):
            value = self.overflow(st)
        else:
            raise Unsupported(f"condition {code}")
        if code in (CC.AE, CC.NE, CC.A, CC.NS, CC.GE, CC.G, CC.NO):
            value = self.bxor(value, 1)
        return value

    # ---- operands ---------------------------------------------------------
    def reader(self, ins, i):
        kind = ins.op_kind(i)
        if kind == OpKind.REGISTER:
            reg = ins.op_register(i)
            if Reg.is_xmm(reg):
                return lambda: self.xmm.get(reg, 0)
            index, size = Reg.full_register(reg) - R.RAX, Reg.size(reg)
            regs = self.reg
            if size == 8:
                return lambda: regs[index]
            if R.AH <= reg <= R.BH:
                return lambda: self.trunc(self.shr(regs[index], 8), 8)
            return lambda: self.trunc(regs[index], 8 * size)
        if kind == OpKind.MEMORY:
            address, size = self.address(ins), MemorySizeExt.size(ins.memory_size)
            return lambda: self.read(address(), size)
        if kind in IMMEDIATES:
            value = ins.immediate(i) & M64
            return lambda: value
        raise Unsupported(f"operand kind {kind} in {ins}")

    def writer(self, ins, i):
        kind = ins.op_kind(i)
        if kind == OpKind.REGISTER:
            reg = ins.op_register(i)
            if Reg.is_xmm(reg):
                return lambda value: self.xmm.__setitem__(reg, value)
            index, size = Reg.full_register(reg) - R.RAX, Reg.size(reg)
            regs = self.reg
            if size >= 4:
                return lambda value: regs.__setitem__(index, value)
            shift = 8 if R.AH <= reg <= R.BH else 0
            keep = M64 ^ (((1 << 8 * size) - 1) << shift)

            def put(value):
                regs[index] = self.bor(self.band(regs[index], keep), self.shl(value, shift, 64))

            return put
        if kind == OpKind.MEMORY:
            address, size = self.address(ins), MemorySizeExt.size(ins.memory_size)
            return lambda value: self.write(address(), size, value)
        raise Unsupported(f"destination kind {kind} in {ins}")

    def address(self, ins):
        assert ins.segment_prefix not in (R.FS, R.GS), ins
        base, index, scale = ins.memory_base, ins.memory_index, ins.memory_index_scale
        disp = ins.memory_displacement & M64
        if base in (R.RIP, R.EIP):
            return lambda: disp
        regs = self.reg
        b = None if base == R.NONE else Reg.full_register(base) - R.RAX
        x = None if index == R.NONE else Reg.full_register(index) - R.RAX
        narrow = (base != R.NONE and Reg.size(base) == 4) or (index != R.NONE and Reg.size(index) == 4)

        def compute():
            value = disp
            if b is not None:
                value = self.add(value, regs[b], 64)
            if x is not None:
                value = self.add(value, self.mul(regs[x], scale, 64), 64)
            return self.trunc(value, 32) if narrow else value

        return compute

    def width(self, ins, i):
        kind = ins.op_kind(i)
        if kind == OpKind.REGISTER:
            return 8 * Reg.size(ins.op_register(i))
        return 8 * MemorySizeExt.size(ins.memory_size)

    # ---- instructions -----------------------------------------------------
    def compile(self, ins):
        """Return a function executing one decoded instruction."""
        m, lift = ins.mnemonic, self
        if m in (Mnemonic.NOP, Mnemonic.JMP) and ins.op_count and ins.op0_kind in (
            OpKind.NEAR_BRANCH64, OpKind.NEAR_BRANCH32,
        ):  # fmt: skip
            return lambda: None
        if m == Mnemonic.NOP:
            return lambda: None
        if m in (Mnemonic.MOV, Mnemonic.MOVZX, Mnemonic.MOVSD):
            get, put = self.reader(ins, 1), self.writer(ins, 0)
            return lambda: put(get())
        if m in (Mnemonic.MOVSX, Mnemonic.MOVSXD):
            get, put = self.reader(ins, 1), self.writer(ins, 0)
            src, dst = self.width(ins, 1), self.width(ins, 0)
            return lambda: put(lift.sext(get(), src, dst))
        if m == Mnemonic.LEA:
            address, put, w = self.address(ins), self.writer(ins, 0), self.width(ins, 0)
            return lambda: put(lift.trunc(address(), w))
        if m in (Mnemonic.AND, Mnemonic.OR, Mnemonic.XOR, Mnemonic.TEST):
            a, b, w = self.reader(ins, 0), self.reader(ins, 1), self.width(ins, 0)
            fn = {Mnemonic.AND: self.band, Mnemonic.TEST: self.band,
                  Mnemonic.OR: self.bor, Mnemonic.XOR: self.bxor}[m]  # fmt: skip
            put = None if m == Mnemonic.TEST else self.writer(ins, 0)
            mask = (1 << w) - 1

            def logic():
                r = fn(a(), lift.band(b(), mask))
                lift.flags = ("logic", w, r)
                if put:
                    put(r)

            return logic
        if m in (Mnemonic.ADD, Mnemonic.SUB, Mnemonic.CMP):
            a, b, w = self.reader(ins, 0), self.reader(ins, 1), self.width(ins, 0)
            put = None if m == Mnemonic.CMP else self.writer(ins, 0)
            mask, adding = (1 << w) - 1, m == Mnemonic.ADD

            def arith():
                x, y = a(), lift.band(b(), mask)
                r = lift.add(x, y, w) if adding else lift.sub(x, y, w)
                lift.flags = ("add" if adding else "sub", w, x, y, r)
                if put:
                    put(r)

            return arith
        if m in (Mnemonic.INC, Mnemonic.DEC):
            a, put, w = self.reader(ins, 0), self.writer(ins, 0), self.width(ins, 0)
            adding = m == Mnemonic.INC

            def step():
                x = a()
                r = lift.add(x, 1, w) if adding else lift.sub(x, 1, w)
                lift.flags = ("inc" if adding else "dec", w, x, r, lift.flags)
                put(r)

            return step
        if m == Mnemonic.NEG:
            a, put, w = self.reader(ins, 0), self.writer(ins, 0), self.width(ins, 0)

            def neg():
                x = a()
                r = lift.sub(0, x, w)
                lift.flags = ("sub", w, 0, x, r)
                put(r)

            return neg
        if m == Mnemonic.NOT:
            a, put, w = self.reader(ins, 0), self.writer(ins, 0), self.width(ins, 0)
            return lambda: put(lift.bxor(a(), (1 << w) - 1))
        if m == Mnemonic.SBB:
            a, b, put, w = self.reader(ins, 0), self.reader(ins, 1), self.writer(ins, 0), self.width(ins, 0)
            mask = (1 << w) - 1

            def sbb():
                x, y, cf = a(), lift.band(b(), mask), lift.carry(lift.flags)
                r = lift.sub(lift.sub(x, y, w), cf, w)
                out = lift.bor(lift.ult(x, y), lift.band(lift.eq(x, y), cf))
                lift.flags = ("sbb", w, x, y, r, out)
                put(r)

            return sbb
        if m in (Mnemonic.SHL, Mnemonic.SHR, Mnemonic.SAR):
            a, n, put, w = self.reader(ins, 0), self.reader(ins, 1), self.writer(ins, 0), self.width(ins, 0)
            limit = 63 if w == 64 else 31

            def shift():
                x, count = a(), lift.band(n(), limit)
                if m == Mnemonic.SHL:
                    r = lift.shl(x, count, w)
                elif m == Mnemonic.SHR:
                    r = lift.shr(x, count)
                else:
                    r = lift.sar(x, count, w)
                if count < 0:
                    lift.flags = ("opaque shift",)
                elif count:
                    lift.flags = ("shl" if m == Mnemonic.SHL else "shr", w, x, count, r)
                put(r)

            return shift
        if m == Mnemonic.IMUL and ins.op_count >= 2:
            a = self.reader(ins, ins.op_count - 2)
            b, put, w = self.reader(ins, ins.op_count - 1), self.writer(ins, 0), self.width(ins, 0)
            mask = (1 << w) - 1

            def imul():
                r = lift.mul(a(), lift.band(b(), mask), w)
                lift.flags = ("opaque imul",)
                put(r)

            return imul
        if m in (Mnemonic.BT, Mnemonic.BTS) and ins.op0_kind == OpKind.REGISTER:
            a, n, w = self.reader(ins, 0), self.reader(ins, 1), self.width(ins, 0)
            put = self.writer(ins, 0) if m == Mnemonic.BTS else None

            def bit():
                x, count = a(), lift.band(n(), w - 1)
                lift.flags = ("bt", lift.band(lift.shr(x, count), 1), lift.flags)
                if put:
                    put(lift.bor(x, lift.shl(1, count, w)))

            return bit
        if m == Mnemonic.PUSH:
            get, regs = self.reader(ins, 0), self.reg

            def push():
                value = get()
                regs[4] = (regs[4] - 8) & M64
                lift.write(regs[4], 8, value)

            return push
        if m == Mnemonic.POP:
            put, regs = self.writer(ins, 0), self.reg

            def pop():
                value = lift.read(regs[4], 8)
                regs[4] = (regs[4] + 8) & M64
                put(value)

            return pop
        if m == Mnemonic.CALL:
            regs, back = self.reg, ins.next_ip
            target = None if ins.op0_kind in (OpKind.NEAR_BRANCH64, OpKind.NEAR_BRANCH32) else self.reader(ins, 0)

            def call():
                if target:
                    lift.pin(target(), "call target")
                regs[4] = (regs[4] - 8) & M64
                lift.write(regs[4], 8, back)

            return call
        if m == Mnemonic.RET:
            regs, extra = self.reg, ins.immediate(0) if ins.op_count else 0

            def ret():
                lift.pin(lift.read(regs[4], 8), "return address")
                regs[4] = (regs[4] + 8 + extra) & M64

            return ret
        if m == Mnemonic.JMP:
            target = self.reader(ins, 0)
            return lambda: lift.pin(target(), "jump target")
        if ins.flow_control == FlowControl.CONDITIONAL_BRANCH:
            return None  # handled by the driver
        code = ins.condition_code
        if code != CC.NONE and str(ins).startswith("cmov"):
            get, old, put = self.reader(ins, 1), self.reader(ins, 0), self.writer(ins, 0)
            return lambda: put(lift.ite(lift.cond(code), get(), old()))
        if code != CC.NONE and str(ins).startswith("set"):
            put = self.writer(ins, 0)
            return lambda: put(lift.cond(code))
        raise Unsupported(f"instruction {ins}")

    def pin(self, value, text):
        """Record that an input-dependent control value kept its recorded value."""
        if value < 0:
            self.constraints.append((value, self.val[~value], self.step, text))

    # ---- driver -----------------------------------------------------------
    def merge(self, guard, old_regs, old_xmm, old_flags, journal):
        regs = self.reg
        for i in range(16):
            if regs[i] != old_regs[i]:
                regs[i] = self.ite(guard, regs[i], old_regs[i])
        for reg in set(self.xmm) | set(old_xmm):
            new, old = self.xmm.get(reg, 0), old_xmm.get(reg, 0)
            if new != old:
                self.xmm[reg] = self.ite(guard, new, old)
        if self.flags is not old_flags:
            self.flags = ("merge", guard, self.flags, old_flags)
        first = {}
        for addr, size, old in journal:
            first.setdefault((addr, size), old)
        spans = sorted(first)
        for (a, s), (b, _) in zip(spans, spans[1:]):
            if a + s > b:
                raise Unsupported("overlapping stores in a merged block")
        for (addr, size), old in first.items():
            new = self.read(addr, size)
            if new != old:
                self.write(addr, size, self.ite(guard, new, old))
        self.merged += 1

    def skipped_block(self, start, end):
        """Decode a short straight-line block from the image, or None."""
        if not 0 < end - start <= 96:
            return None
        decoder = Decoder(64, bytes(self.raw(start, end - start)), ip=start)
        block = []
        for ins in decoder:
            if ins.flow_control != FlowControl.NEXT or ins.mnemonic == Mnemonic.INVALID:
                return None
            block.append(ins)
        return block if decoder.ip == end else None

    def branch(self, ins, taken):
        cond = self.cond(ins.condition_code)
        if cond >= 0:
            assert bool(cond) == taken, f"branch direction at step {self.step}: {ins}"
            return
        assert bool(self.val[~cond]) == taken, f"branch direction at step {self.step}: {ins}"
        block = None
        if self.guard is None:
            block = self.skipped_block(ins.next_ip, ins.near_branch_target)
        if block is None:
            self.constraints.append((cond, int(taken), self.step, str(ins)))
            return
        executes = self.bxor(cond, 1)  # the block runs when the branch is not taken
        saved = (list(self.reg), dict(self.xmm), self.flags)
        self.journal = []
        if not taken:  # the recorded run executes the block: merge when it ends
            self.guard = (ins.near_branch_target, executes, saved)
            return
        for inner in block:  # the recorded run skipped it: execute it from the image
            self.compile_cached(inner)()
        journal, self.journal = self.journal, None
        new_regs, new_xmm, new_flags = list(self.reg), dict(self.xmm), self.flags
        values = {}
        for addr, size, old in journal:
            values.setdefault((addr, size), (old, self.read(addr, size)))
        for (addr, size), (old, _) in reversed(list(values.items())):
            self.write(addr, size, old)
        self.reg[:], self.xmm, self.flags = saved[0], saved[1], saved[2]
        for i in range(16):
            if new_regs[i] != saved[0][i]:
                self.reg[i] = self.ite(executes, new_regs[i], saved[0][i])
        for reg in set(new_xmm) | set(saved[1]):
            new, old = new_xmm.get(reg, 0), saved[1].get(reg, 0)
            if new != old:
                self.xmm[reg] = self.ite(executes, new, old)
        if new_flags is not saved[2]:
            self.flags = ("merge", executes, new_flags, saved[2])
        for (addr, size), (old, new) in values.items():
            if new != old:
                self.write(addr, size, self.ite(executes, new, old))
        self.merged += 1

    def compile_cached(self, ins):
        fn = self.code.get(ins.ip)
        if fn is None:
            fn = self.code[ins.ip] = (self.compile(ins), ins)
        return fn[0]

    def run(self, trace, symbols=(), watch=None):
        """Follow a trace. symbols: (location, size, name), location a register
        name or an address; each becomes one input of 8*size bits. watch maps
        an address to a function called with (lift, record) before each
        execution of the instruction there."""
        watch = watch or {}
        with open(trace, "rb") as file:
            data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        steps = len(data) // record.size - 1
        first = record.unpack_from(data, 0)
        self.reg = list(first[1:17])
        self.flags = ("const", first[17])
        self.freeze()
        for location, size, name in symbols:
            if isinstance(location, str):
                index = names.index(location)
                value = self.reg[index] & ((1 << 8 * size) - 1)
                self.reg[index] = self.bor(
                    self.reg[index] & (M64 ^ ((1 << 8 * size) - 1)), self.new_input(name, 8 * size, value)
                )
            else:
                value = int.from_bytes(self.raw(location, size), "little")
                self.write(location, size, self.new_input(name, 8 * size, value))
        self.dirty.clear()
        self.code = {}
        regs, val, unpack = self.reg, self.val, record.unpack_from
        rec = first
        for k in range(steps):
            self.step = k
            pc = rec[0]
            if self.guard and pc == self.guard[0]:
                _, executes, saved = self.guard
                journal, self.journal, self.guard = self.journal, None, None
                self.merge(executes, *saved, journal)
            for i in range(16):
                x = regs[i]
                if (x if x >= 0 else val[~x]) != rec[i + 1]:
                    raise AssertionError(
                        f"{names[i]} differs from the trace before step {k} at {pc:#x}: "
                        f"{self.v(x):#x} vs {rec[i + 1]:#x} (previous {self.last})"
                    )
            if pc in watch:
                watch[pc](self, rec)
            entry = self.code.get(pc)
            if entry is None:
                ins = Decoder(64, rec[18], ip=pc).decode()
                entry = self.code[pc] = (self.compile(ins), ins)
            fn, ins = entry
            self.last = ins
            rec = unpack(data, (k + 1) * record.size)
            if fn is None:
                self.branch(ins, rec[0] == ins.near_branch_target)
            else:
                fn()
        if self.guard:
            raise Unsupported("trace ended inside a merged block")
        self.steps = steps
        return self

    # ---- results ----------------------------------------------------------
    def sink(self, spec):
        """Values of 'reg' or 'address:size' at the end of the trace, per byte for memory."""
        if ":" in spec:
            base, size = (int(x, 0) for x in spec.split(":"))
            return [self.read(base + i, 1) for i in range(size)]
        return [self.reg[names.index(spec)]]

    def live(self, roots):
        seen, todo = set(), [~x for x in roots if x < 0]
        a, b, c = self.a, self.b, self.c
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            if self.op[n] != INPUT:
                for x in (a[n], b[n], c[n]):
                    if x < 0:
                        todo.append(~x)
        return sorted(seen)

    def evaluate(self, values, roots, order=None):
        """Evaluate roots for other input values (dict name -> int).

        Returns (root values, violated constraints). A LOAD outside the mapped
        image evaluates to zero and is reported as violated.
        """
        targets = list(roots) + [c[0] for c in self.constraints]
        order = order if order is not None else self.live(targets)
        out, bad = {}, []
        op, a, b, c, w = self.op, self.a, self.b, self.c, self.w

        def get(x):
            return x if x >= 0 else out[~x]

        for n in order:
            o = op[n]
            if o == INPUT:
                name, width = self.inputs[a[n]]
                r = values.get(name, self.val[n]) & ((1 << width) - 1)
            elif o == AND:
                r = get(a[n]) & get(b[n])
            elif o == OR:
                r = get(a[n]) | get(b[n])
            elif o == XOR:
                r = get(a[n]) ^ get(b[n])
            elif o == SHR:
                r = get(a[n]) >> get(b[n])
            elif o == SHL:
                r = (get(a[n]) << get(b[n])) & ((1 << w[n]) - 1)
            elif o == LOAD:
                r = self.initial(get(a[n]), w[n])
                if r is None:
                    bad.append((n, "load outside the image"))
                    r = 0
            elif o == ADD:
                r = (get(a[n]) + get(b[n])) & ((1 << w[n]) - 1)
            elif o == SUB:
                r = (get(a[n]) - get(b[n])) & ((1 << w[n]) - 1)
            elif o == MUL:
                r = (get(a[n]) * get(b[n])) & ((1 << w[n]) - 1)
            elif o == ITE:
                r = get(a[n]) if get(c[n]) else get(b[n])
            elif o == EQ:
                r = int(get(a[n]) == get(b[n]))
            elif o == ULT:
                r = int(get(a[n]) < get(b[n]))
            elif o == SEXT:
                r, src = get(a[n]), c[n]
                r = (r - (1 << src) if r >> (src - 1) else r) & ((1 << w[n]) - 1)
            else:  # SAR
                r, width = get(a[n]), w[n]
                r = ((r - (1 << width) if r >> (width - 1) else r) >> get(b[n])) & ((1 << width) - 1)
            out[n] = r
        for value, expected, step, text in self.constraints:
            if get(value) != expected:
                bad.append((step, text))
        return [get(x) for x in roots], bad

    def describe(self, roots):
        order = self.live(list(roots) + [c[0] for c in self.constraints])
        kinds = {}
        for n in order:
            kinds[OPNAMES[self.op[n]]] = kinds.get(OPNAMES[self.op[n]], 0) + 1
        return order, kinds


def load_elf(lift, path):
    data = Path(path).read_bytes()
    phoff, = struct.unpack_from("<Q", data, 32)
    count, = struct.unpack_from("<H", data, 56)
    segments = []
    for i in range(count):
        kind, _, off, vaddr, _, filesz, memsz, _ = struct.unpack_from("<IIQQQQQQ", data, phoff + 56 * i)
        if kind == 1:
            segments.append((vaddr, data[off : off + filesz] + bytes(memsz - filesz)))
    for vaddr, blob in sorted(segments):
        lift.map(vaddr, blob)


def parse_symbol(spec):
    location, name = spec.split("=")
    where, size = location.split(":")
    return (where if where in names else int(where, 0)), int(size), name


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("trace", type=Path)
    cli.add_argument("--image", type=Path, required=True, help="ELF whose PT_LOAD segments are the initial memory")
    cli.add_argument("--load", action="append", default=[], help="address:file overlay, as for the harness")
    cli.add_argument("--stub", action="append", default=[], help="address patched to RET, as for the harness")
    cli.add_argument("--sym", action="append", default=[], help="reg:bytes=name or address:bytes=name")
    cli.add_argument("--sink", action="append", default=[], help="register or address:bytes")
    cli.add_argument("--eval", action="append", default=[], help="name=value,... evaluate the sinks for other inputs")
    args = cli.parse_args()
    lift = Lift()
    load_elf(lift, args.image)
    for spec in args.load:
        addr, path = spec.split(":", 1)
        lift.map(int(addr, 0), Path(path).read_bytes())
    for addr in args.stub:
        lift.map(int(addr, 0), b"\xc3")
    lift.run(args.trace, [parse_symbol(s) for s in args.sym])
    print(f"{lift.steps} steps followed, every register checked before every step")
    print(f"nodes {len(lift.op)}, symbolic loads {lift.loads}, merged branches {lift.merged}, "
          f"path constraints {len(lift.constraints)}")  # fmt: skip
    for spec in args.sink or ["rax"]:
        roots = lift.sink(spec)
        order, kinds = lift.describe(roots)
        symbolic = sum(1 for x in roots if x < 0)
        concrete = int.from_bytes(bytes(lift.v(x) for x in roots), "little") if ":" in spec else lift.v(roots[0])
        print(f"sink {spec}: {symbolic} of {len(roots)} values depend on the inputs; "
              f"{len(order)} nodes reach it {kinds}; recorded value {concrete:#x}")  # fmt: skip
        for assignment in args.eval:
            values = {k: int(v, 0) for k, v in (item.split("=") for item in assignment.split(","))}
            result, bad = lift.evaluate(values, roots, order)
            shown = bytes(result).hex() if ":" in spec else f"{result[0]:#x}"
            print(f"  {assignment}: {shown}; violated path constraints {len(bad)}")
    for value, expected, step, text in lift.constraints[:20]:
        print(f"  constraint at step {step}: {text} == {expected:#x}")
    if len(lift.constraints) > 20:
        print(f"  ... {len(lift.constraints) - 20} more")


if __name__ == "__main__":
    main()
