"""Have the exploring orders seen all of the pricing routine?

usage: completeness.py HARNESS LAB WORKDIR [SEED]        LAB is the directory with checkout.raw

1. Walk eleven exploring orders and collect every bytecode address they fetch from: the
   mixed order, orders like those that explore.py writes, one with nothing in stock, and one
   that breaks the program's input rules to force the decoy branch.
2. Walk 56 random orders. Do they fetch from an address that the eleven did not?
3. Replay 480 more. Do all seven output fields match the reference calculation?
4. Force the decoy on 200 random orders. Does the other side ever return something else?
"""

import random
import struct
import sys
from concurrent.futures import ProcessPoolExecutor

import explore as e

VM = range(0x602040, 0x602040 + 0x10FEDD)              # the protector's segment in checkout.raw
EDITS = [{}, {"count": 0}, {"member": 0}, {"express": 0}, {"remote": 1}, {"credit": 524288}, {"price1": 512},
         {"grams1": 128, "grams2": 43}, {"member": 0, "stock1": 9, "requested1": 7}, {"member": 0x80000001}]
NOTHING_IN_STOCK = [1, 1, 1, 1, 500, 700, 2, 0, 500, 1]


def pad(order):
    return list(order) + [0] * (len(e.FIELDS) - len(order))


def random_order(rng, least=0):
    count = rng.randint(least, 6)
    order = [count, rng.randint(0, 1), rng.randint(0, 1), rng.randint(0, 1), rng.choice((0, rng.randint(0, 20000)))]
    for _ in range(count):
        order += [rng.randint(1, 5000), rng.randint(1, 12), rng.randint(0, 12), rng.randint(1, 900), rng.randint(0, 1)]
    return pad(order)


def run(order):
    """(all fields correct, steps)"""
    out, steps = e.outputs(order)
    return out == e.reference(order), steps


def force(order):
    """(same results on both sides of the decoy, extra steps on the other side)"""
    (one, usual), (two, forced) = (e.outputs(e.changed(order, {"member": m})) for m in (1, 0x80000001))
    return one == two, forced - usual


def walk(order):
    """(all fields correct, bytecode addresses fetched from, branches on the path)"""
    trace, out = e.replay(order)
    inputs = {0x4022C0 + 8 * i: pair for i, pair in enumerate(zip(e.FIELDS, order))}
    walked = e.Run(trace, inputs, e.IMAGE).walk()
    fetched = {a for a in walked.fetched if a in VM} | {b.taken for b in walked.branches}
    return out == e.reference(order), fetched, len(walked.branches)


if __name__ == "__main__":
    rng = random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 20261222)
    seed = list(struct.unpack("<65Q", (e.LAB / "orders/mixed.bin").read_bytes()))
    explorers = [e.changed(seed, edit) for edit in EDITS] + [pad(NOTHING_IN_STOCK)]
    with ProcessPoolExecutor(8) as pool:
        plain = pool.map(run, [random_order(rng) for _ in range(480)], chunksize=8)
        walked = list(pool.map(walk, explorers + [random_order(rng) for _ in range(56)]))
        plain = list(plain)
        decoys = list(pool.map(force, [random_order(rng, least=1) for _ in range(200)], chunksize=4))
    known = set().union(*(fetched for _, fetched, _ in walked[:11]))
    new = set().union(*(fetched for _, fetched, _ in walked[11:])) - known
    branches = [n for *_, n in walked[11:]]
    print(f"11 exploring orders: {sum(ok for ok, *_ in walked[:11])} correct, {len(known):,d} bytecode addresses")
    print(f"56 random orders: {sum(ok for ok, *_ in walked[11:])} correct, {min(branches)} to {max(branches)} "
          f"branches each, {len(new)} new bytecode addresses")
    print(f"480 random orders: {sum(ok for ok, _ in plain)} correct, "
          f"{min(n for _, n in plain):,d} to {max(n for _, n in plain):,d} steps")
    normal, forced = (e.replay(e.changed(seed, edit)) for edit in ({}, {"member": 0x80000001}))
    at = e.parts(normal[0], forced[0])
    print(f"decoy: member = 80000001h leaves the path at step {at}, "
          f"{len(forced[0]) // e.RECORD.size - 1} steps instead of {len(normal[0]) // e.RECORD.size - 1}, "
          f"{'the same' if forced[1] == normal[1] else 'DIFFERENT'} results")
    longer = sorted({extra for _, extra in decoys})
    print(f"the same on 200 random orders: {sum(same for same, _ in decoys)} times the same results, "
          f"always {' or '.join(map(str, longer))} steps longer")
