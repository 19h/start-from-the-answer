"""Five branches of two protected programs, lifted from their gates and proven.

The VM never executes a conditional jump for them. It builds the flags of a comparison,
masks them, turns the masked bit into 0 or all ones, and selects a bytecode address.
Step numbers are from fibonacci(10) and the mixed order of the pricing example.
"""

from z3 import (ULE, ULT, BitVecs, BitVecVal, Extract, If, LShR, Not, Solver, simplify, substitute,
                unsat)

CF, PF, AF, ZF, SF, OF = 1, 4, 16, 64, 128, 2048
FROM_ADD = CF | PF | AF | OF                                          # 815h


def flag(bit, condition):
    return If(condition, BitVecVal(bit, 64), BitVecVal(0, 64))


def of_result(r):
    """ZF, SF and PF of a result of any width, as a 64-bit flags word."""
    low = Extract(7, 0, r)
    parity = Extract(0, 0, sum((LShR(low, k) for k in range(1, 8)), low))
    return flag(ZF, r == 0) | flag(SF, r < 0) | flag(PF, parity == 0)


def flags_add(a, b):
    r = a + b
    return (of_result(r) | flag(CF, ULT(r, a)) | flag(AF, ULT(r & 15, a & 15))
            | flag(OF, ((a ^ r) & (b ^ r)) < 0))


def compare(a, b):
    """cmp a,b as this VM performs it: ~(~a + b), and flags taken from both halves."""
    total = ~a + b
    return (flags_add(~a, b) & FROM_ADD) + (of_result(~total) & ~FROM_ADD)


def select(bit, if_set, if_clear):
    """bit is 0 or 1; the VM turns it into a mask and picks one of two bytecode addresses."""
    mask = bit - 1
    return (if_set & ~mask) + (if_clear & mask)


def one_of(flags, mask):
    """1 if any flag in the mask is set, computed through the zero flag of an `and`."""
    return LShR(~of_result(flags & mask) & ZF, 6)


def proved(claim):
    s = Solver()
    s.add(Not(claim))
    return s.check() == unsat


if __name__ == "__main__":
    a, b = BitVecs("a b", 64)
    f = compare(a, b)
    # step 42403: CF. In the mixed order a is the stock of a line and b the quantity requested.
    print("01h      a < b, unsigned  ", proved(select(f & CF, 0x691114, 0x6911EC)
                                              == If(ULT(a, b), BitVecVal(0x691114, 64), 0x6911EC)))
    # step 88549: ZF of `test a,a`. a is the membership flag.
    t = of_result(a)
    print("40h      a == 0           ", proved(select(LShR(t & ZF, 6), 0x6F45FF, 0x6F4527)
                                              == If(a == 0, BitVecVal(0x6F45FF, 64), 0x6F4527)))
    # step 362035: ZF of cmp a,0. a is the remote-delivery flag.
    z = compare(a, BitVecVal(0, 64))
    print("40h      a == 0, by cmp   ", proved(select(LShR(z & ZF, 6), 0x6535C2, 0x65369A)
                                              == If(a == 0, BitVecVal(0x6535C2, 64), 0x65369A)))
    # step 374639: CF|ZF. a is the net merchandise value, b the store credit.
    c = select(one_of(f, CF | ZF), 0x6527D3, 0x6528B5)
    print("41h      a <= b, unsigned ", proved(c == If(ULE(a, b), BitVecVal(0x6527D3, 64), 0x6528B5)))
    print("         a <  b instead   ", proved(c == If(ULT(a, b), BitVecVal(0x6527D3, 64), 0x6528B5)))
    # steps 241165-243017 of fibonacci(10): SF xor OF. i is the loop counter, n the count, both int.
    i, n = BitVecs("i n", 32)
    g = compare(i, n)
    sign, over = of_result(g & SF) & ZF, of_result(g & OF) & ZF
    s = select(LShR(sign ^ over, 6), 0x61C439, 0x61C361)
    print("80h,800h i < n, signed    ", proved(s == If(i < n, BitVecVal(0x61C439, 64), 0x61C361)))
    print("         i == n instead   ", proved(s == If(i == n, BitVecVal(0x61C361, 64), 0x61C439)))
    # The same models on recorded operands.
    at = lambda e, x, y: hex(simplify(substitute(e, (a, BitVecVal(x, 64)), (b, BitVecVal(y, 64)))).as_long())
    print("credit 1200, 8019, 8020, 9000:", *[at(c, 8020, v) for v in (1200, 8019, 8020, 9000)])
    print("stock 2 and 3, requested 3:   ", *[at(select(f & CF, 0x691114, 0x6911EC), v, 3) for v in (2, 3)])
