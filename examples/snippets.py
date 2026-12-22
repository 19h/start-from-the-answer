#!/usr/bin/env python3
"""The z3 fragments printed in the article, each one checked."""

import random
import time

from z3 import (And, BitVec, BitVecs, BitVecVal, Concat, Extract, If, LShR, Not, Solver, SRem, UDiv, UGE,
                ULT, URem, is_true, sat, simplify, unsat)


def prove(claim, why=""):
    s = Solver()
    s.set("timeout", 60_000)
    s.add(Not(claim))
    answer = s.check()
    assert answer == unsat, (why, answer, s.model() if answer == sat else None)
    print("proved ", why)


def refuted(claim, why="", quiet=False):
    s = Solver()
    s.add(Not(claim))
    assert s.check() == sat, why
    if not quiet:
        print("refuted", why, s.model())


# --- gates -----------------------------------------------------------------
a, b = BitVecs("a b", 64)
nand = lambda x, y: ~x | ~y
nor = lambda x, y: ~x & ~y
prove(nand(a, a) == ~a, "nand(a, a) is not")
prove(~(~a + b) == a - b, "~(~a + b) is a - b")
prove(nor(nor(a, b), a & b) == a ^ b, "nor(nor(a, b), a & b) is xor")

# --- the loop decision -----------------------------------------------------
i, n = BitVecs("i n", 32)
EXIT, LOOP = BitVecVal(0x61C361, 64), BitVecVal(0x61C439, 64)
CF, PF, AF, ZF, SF, OF = 0x001, 0x004, 0x010, 0x040, 0x080, 0x800
sign = lambda v: Extract(31, 31, v)
flag = lambda bit, condition: If(condition, BitVecVal(bit, 64), BitVecVal(0, 64))


def parity(r):
    odd = Extract(0, 0, r)
    for k in range(1, 8):
        odd = odd ^ Extract(k, k, r)
    return odd == 0


def flags_of_logic(r):
    return flag(PF, parity(r)) | flag(ZF, r == 0) | flag(SF, sign(r) == 1)


def flags_of_add(p, q):
    r = p + q
    return (flags_of_logic(r) | flag(CF, ULT(r, p)) | flag(AF, (p ^ q ^ r) & 16 != 0)
            | flag(OF, And(sign(p) == sign(q), sign(r) != sign(p))))


def flags_of_cmp(p, q):
    r = p - q
    return (flags_of_logic(r) | flag(CF, ULT(p, q)) | flag(AF, (p ^ q ^ r) & 16 != 0)
            | flag(OF, And(sign(p) != sign(q), sign(r) != sign(p))))


t = ~i + n                                                  # step 235478, add eax,edx
diff = ~t                                                   # step 235692, i - n without a sub
flags = (flags_of_add(~i, n) & 0x815) + (flags_of_logic(diff) & ~0x815)       # step 236683
sf_clear = flag(ZF, flags & SF == 0)                        # step 241165, and + pushfq
of_clear = flag(ZF, flags & OF == 0)                        # step 241599, and + pushfq
less = LShR((sf_clear ^ of_clear) & ZF, 6)                  # step 243017, shr rax,cl
mask = less - 1                                             # step 243183, add r9,rdi
vip = (EXIT & mask) | (LOOP & ~mask)                        # step 244269
started = time.perf_counter()
prove(vip == If(i < n, LOOP, EXIT), "the next bytecode address is a signed test, i < n")
print(f"        in {1000 * (time.perf_counter() - started):.0f} ms")
refuted(vip == If(i == n, EXIT, LOOP), "and not i == n:")
prove(flags == flags_of_cmp(i, n), "the merged flags are those of cmp i,n, all six of them")

# --- one constant, two spellings -------------------------------------------
x = BitVec("x", 32)
K = 0x5A827999
prove((x ^ 0x80000000) + (K + 0x80000000) == x + K, "a flipped top bit cancels in the constant")
for k in range(31):  # x = 0 asks for the constant K - bit, x = bit asks for K + bit
    for constant in (K - (1 << k), K + (1 << k)):
        refuted((x ^ 1 << k) + constant == x + K, f"bit {k}", quiet=True)
print("refuted for bits 0 to 30: no constant makes up for the flip")
prove(~(~x - K) == x + K, "inverted words and a negated constant are the same addition")

# --- Fibonacci: a path expression and the loop it came from ------------------
x0, y0 = BitVecs("x0 y0", 64)
x_, y_ = x0, y0
for _ in range(9):
    x_, y_ = y_, x_ + y_
prove(y_ == 34 * x0 + 55 * y0, "nine rounds of the recurrence are 34*x0 + 55*y0")
print("       ", simplify(y_))

# --- division by a multiplication --------------------------------------------
M, PRE, SHIFT, WIDTH = 2361183241434822607, 3, 68, 64
divisor = -(-(1 << SHIFT) // M)                      # ceil
top = (1 << WIDTH) - 1 >> PRE                        # largest value that reaches the multiply
error = divisor * M - (1 << SHIFT)
assert divisor == 125 and error > 0 and top * error < 1 << SHIFT and top * M < 1 << 128
print("proved  ((x >> 3) * M) >> 68 is x // 1000 for all 64-bit x: error bound", error, "* top <", "2^68")
for v in [0, 999, 1000, 1001, 2**64 - 1] + [random.getrandbits(64) for _ in range(100_000)]:
    assert (v >> PRE) * M >> SHIFT == v // 1000

# --- two paths, one rule -------------------------------------------------------
net, freight, credit = BitVecs("net freight credit", 64)
below, above = freight + net - credit, freight
rule = If(ULT(credit, net), below, above)
clamp = freight + net - If(UGE(credit, net), net, credit)
prove(rule == clamp, "the two paths are freight + net - min(credit, net)")
s = Solver()
s.add(below == above, credit != net)
assert s.check() == unsat
print("proved  the two expressions agree only at credit == net")

# --- z3py reads operators as signed --------------------------------------------
v, three = BitVecVal(0xF8, 8), BitVecVal(3, 8)       # -8 or 248
number = lambda e: simplify(e).as_long()
assert (number(v >> 1), number(LShR(v, 1))) == (0xFC, 0x7C)
assert (is_true(simplify(v < three)), is_true(simplify(ULT(v, three)))) == (True, False)
assert (number(v / three), number(UDiv(v, three))) == (0xFE, 82)
assert (number(v % three), number(URem(v, three)), number(SRem(v, three))) == (1, 2, 0xFE)
print("checked the signed and unsigned readings of >>, <, / and %")

# --- the shift that looks right --------------------------------------------------
w64 = BitVec("w", 64)
refuted(w64 >> 4 == LShR(w64, 4), "z3py's >> is arithmetic:")
recorded = 0x120                                     # what the register happened to hold
assert number(BitVecVal(recorded, 64) >> 4) == recorded >> 4
print("        and the recording cannot tell while the top bit is clear")

# --- a wrong constant that survives testing -----------------------------------------
code = lambda w: (w ^ 1) + 0x00FFFFFF & 0xFFFFFFFF                            # what the box does
model = lambda w: (code(w) & 0x00FFFFFF) | ((w >> 24) + 1 & 0xFF) << 24        # what was fitted
rng = random.Random(3)
sample = [rng.getrandbits(32) for _ in range(48)]
print("fitted model, 48 random words:", sum(code(w) != model(w) for w in sample), "wrong")
edge = [(1 << k) + d & 0xFFFFFFFF for k in range(1, 32) for d in (-1, 0, 1)]
print("the same model, words next to a carry:", sum(code(w) != model(w) for w in edge), "of", len(edge), "wrong")
s = Solver()
w = BitVec("w", 32)
s.add((w ^ 1) + 0x00FFFFFF != Concat(Extract(31, 24, w) + 1, Extract(23, 0, (w ^ 1) + 0x00FFFFFF)))
assert s.check() == sat
print("z3 finds a counterexample at once:", s.model())
