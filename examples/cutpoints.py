#!/usr/bin/env python3
"""Prove an obfuscated SHA-0 compression equal to the textbook one, in one piece or by cut points.

  cutpoints.py whole ROUNDS [SECONDS]    ask z3 once about the final digest
  cutpoints.py cuts ROUNDS [bug|total]   settle the intermediate values first, in order

`bug` rotates one computed word of the message schedule by one bit, as SHA-1 does with all 64 of
them. The proof must then fail.
`total` lets the specification name the sum of five terms in each round, but not its two halves.
The proof still succeeds, and takes a few hundred times as long.
Both functions take z3 terms, so the same code runs on numbers and on symbols.
"""

import random
import sys
import time

from z3 import BitVec, BitVecVal, Concat, LShR, RotateLeft, SolverFor, is_bv_value, simplify, unsat

ROUND = [BitVecVal(k, 32) for k in (0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xCA62C1D6)]
START = [BitVecVal(k, 32) for k in (0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0)]


def specification(w, rounds, note, halves=True):
    """FIPS 180 (1993). `note` sees every intermediate value and returns what to go on with."""
    w = list(w)
    for t in range(16, rounds):
        w.append(note(w[t - 3] ^ w[t - 8] ^ w[t - 14] ^ w[t - 16]))
    a, b, c, d, e = START
    for t in range(rounds):
        f = note([b & c | ~b & d, b ^ c ^ d, b & c | b & d | c & d, b ^ c ^ d][t // 20])
        x, y = RotateLeft(a, 5) + f, e + ROUND[t // 20]
        if halves:
            x, y = note(x), note(y)
        a, b, c, d, e = note(x + w[t] + y), a, note(RotateLeft(b, 30)), c, d
    return [note(x + y) for x, y in zip((a, b, c, d, e), START)]


def program(w, rounds, note, bug=False):
    """The same function as a VM might run it: gates from NOR, adding by subtracting, masked registers."""
    rng, top = random.Random(180), BitVecVal(1 << 31, 32)
    nor = lambda x, y: ~(x | y)
    both = lambda x, y: nor(nor(x, x), nor(y, y))
    xor = lambda x, y: nor(nor(x, y), both(x, y))
    add = lambda x, y: ~(~x - y)

    def keep(x):  # every register holds its word XORed with a constant that only its readers know
        mask = BitVecVal(rng.getrandbits(32), 32)
        return note(x ^ mask) ^ mask

    w = list(w)
    for t in range(16, rounds):
        word = keep(xor(xor(w[t - 3], w[t - 8]), xor(w[t - 14], w[t - 16])))
        w.append(keep(RotateLeft(word, 1)) if bug and t == 60 else word)
    a, b, c, d, e = START
    for t in range(rounds):
        choose = xor(both(xor(c, d), b), d)
        majority = xor(both(b, c), both(d, xor(b, c)))
        f = keep([choose, xor(b, xor(c, d)), majority, xor(xor(b, c), d)][t // 20])
        x = keep(add((a << 5) + LShR(a, 27), f))
        y = keep((e ^ top) + (ROUND[t // 20] + top))
        a, b, c, d, e = keep(add(add(x, w[t]), y)), a, keep(b << 30 | LShR(b, 2)), c, d
    return [keep(add(x, y)) for x, y in zip((a, b, c, d, e), START)]


def equal(x, y, seconds=60):
    solver = SolverFor("QF_BV")
    solver.set("timeout", 1000 * seconds)
    solver.add(x != y)
    return solver.check()


def fingerprints(function, messages, rounds):
    """For each noted value: how it changes from message to message, and its value on the first."""
    runs = []
    for message in messages:
        seen = []
        runs.append(seen)
        function(message, rounds, lambda x: seen.append(simplify(x)) or seen[-1])
    for first, *rest in zip(*runs):
        yield tuple(v.as_long() ^ first.as_long() for v in rest), first.as_long()


def by_cuts(program, specification, rounds):
    """(equal, values in the specification, those the program was proven to compute, queries)"""
    rng = random.Random(1)
    messages = [[BitVecVal(rng.getrandbits(32), 32) for _ in range(16)] for _ in range(5)]
    w = [BitVec(f"w{t}", 32) for t in range(16)]
    meaning, cut, proven, queries = [], [], set(), 0

    def define(x):  # the specification: remember what this step computes, go on with a fresh variable
        meaning.append(simplify(x))
        cut.append(meaning[-1] if is_bv_value(meaning[-1]) else BitVec(f"cut{len(cut)}", 32))
        return cut[-1]

    digest = specification(w, rounds, define)
    known = {}
    for k, (change, first) in enumerate(fingerprints(specification, messages, rounds)):
        known.setdefault(change, (k, first))
    prints = fingerprints(program, messages, rounds)

    def match(x):  # the program: is this one of the specification's values, up to a constant XOR?
        nonlocal queries
        change, first = next(prints)
        if change in known and not is_bv_value(simplify(x)):
            k, other = known[change]
            queries += 1
            if equal(x ^ (first ^ other), meaning[k]) == unsat:
                proven.add(k)
                return cut[k] ^ (first ^ other)
        return x

    result = program(w, rounds, match)
    needed = {k for k, v in enumerate(cut) if not is_bv_value(v)}
    return all(equal(x, y) == unsat for x, y in zip(result, digest)), len(needed), len(proven), queries


def main(how, rounds, *more):
    start = time.time()
    if how == "whole":
        w = [BitVec(f"w{t}", 32) for t in range(16)]
        one, two = (Concat(*f(w, int(rounds), lambda x: x)) for f in (program, specification))
        answer = equal(one, two, int(more[0]) if more else 60)
        print(f"{rounds} rounds in one piece: {'equal' if answer == unsat else answer}, {time.time() - start:.2f} s")
    else:
        one = (lambda *a: program(*a, bug=True)) if "bug" in more else program
        two = (lambda *a: specification(*a, halves=False)) if "total" in more else specification
        ok, needed, proven, queries = by_cuts(one, two, int(rounds))
        print(f"{rounds} rounds: {proven} of {needed} intermediate values proven, {queries} queries, "
              f"digest {'equal' if ok else 'NOT proven equal'}, {time.time() - start:.2f} s")


if __name__ == "__main__":
    main(*sys.argv[1:])
