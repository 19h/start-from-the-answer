#!/usr/bin/env python3
"""Undo linear mixed Boolean-arithmetic over two variables with four questions.

  mba.py [EXTRA] [SEED]    hide 34*x + 55*y among bitwise terms, EXTRA of them random, and recover it
"""

import random
import sys
import time

import z3

BITS = 64
x, y = z3.BitVecs("x y", BITS)
TERMS = {"(x | y)": x | y, "(x ^ y)": x ^ y, "(x & ~y)": x & ~y, "(~x & y)": ~x & y, "~(x ^ y)": ~(x ^ y),
         "(x & y)": x & y, "~(x & y)": ~(x & y), "~(x | y)": ~(x | y), "(x | ~y)": x | ~y, "(~x | y)": ~x | y,
         "~x": ~x, "~y": ~y}  # fmt: skip
GATES = {z3.Z3_OP_BAND, z3.Z3_OP_BOR, z3.Z3_OP_BXOR, z3.Z3_OP_BNOT}


def bitwise(e):
    """Is e made of x, y and gates, and nothing else?"""
    return e.eq(x) or e.eq(y) or e.decl().kind() in GATES and all(map(bitwise, e.children()))


def is_linear(e):
    """Is e a sum of constant multiples of such terms?"""
    if e.decl().kind() in (z3.Z3_OP_BADD, z3.Z3_OP_BSUB, z3.Z3_OP_BNEG):
        return all(map(is_linear, e.children()))
    if e.decl().kind() == z3.Z3_OP_BMUL:
        return sum(not z3.is_bv_value(k) for k in e.children()) <= 1 and all(map(is_linear, e.children()))
    return z3.is_bv_value(e) or bitwise(e)


def ask(e, p, q):
    """The value of e at x = p, y = q."""
    return z3.simplify(z3.substitute(e, (x, z3.BitVecVal(p, BITS)), (y, z3.BitVecVal(q, BITS)))).as_signed_long()


def linear(e):
    """The only c, a, b, d with e == c + a*x + b*y + d*(x & y)."""
    none, left, right, both = ask(e, 0, 0), ask(e, -1, 0), ask(e, 0, -1), ask(e, -1, -1)
    c, a, b = none, none - left, none - right
    return c, a, b, c - a - b - both


def hide(goal, extra, rng):
    """{term: factor} that adds up to c + a*x + b*y + d*(x & y) and shows none of the four."""
    factors = dict.fromkeys(TERMS, 0) | {name: rng.randrange(-200, 200) for name in rng.sample(list(TERMS), extra)}
    c, a, b, d = (want - have for want, have in zip(goal, linear(total(factors))))
    for name, k in (("(x | y)", a + b + d), ("(~x & y)", -a), ("(x & ~y)", -b), ("(x ^ y)", -d - c), ("~(x ^ y)", -c)):
        factors[name] += k
    return {name: k for name, k in factors.items() if k}


def total(factors):
    return sum((k * TERMS[name] for name, k in factors.items()), z3.BitVecVal(0, BITS))


def main(extra=1, seed=4):
    factors = hide((0, 34, 55, 0), int(extra), random.Random(int(seed)))
    print("hidden:    " + " ".join(f"{'-' if k < 0 else '+'} {abs(k)}*{name}" for name, k in factors.items()))
    e = z3.simplify(total(factors))
    print("z3's simplify leaves", len(e.children()), "terms; linear:", is_linear(e))
    c, a, b, d = linear(e)
    print(f"recovered: {c} + {a}*x + {b}*y + {d}*(x & y)")
    start, solver = time.time(), z3.SolverFor("QF_BV")
    solver.set("timeout", 30000)
    solver.add(e != c + a * x + b * y + d * (x & y))
    answer = solver.check()
    print(f"z3, asked to confirm: {'equal' if answer == z3.unsat else answer} after {time.time() - start:.1f} s")


if __name__ == "__main__":
    main(*sys.argv[1:])
