"""Start from one recorded order and take the other side of every branch it met.

usage: explore.py HARNESS LAB WORKDIR        LAB is the directory with checkout.raw

1. List the branches of the recorded run (conditions.py).
2. For each one ask z3 for an order that agrees with every earlier branch and disagrees
   with this one, changing one field, or two where one is not enough. Replay it. It must part
   from the recorded run at the first computed jump after that branch, and return what the
   reference calculation says.
3. Repeat from the new runs, until every branch site has been seen both ways or z3 has no
   order to offer.
"""

import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

from iced_x86 import Decoder, FlowControl
from z3 import BitVec, Not, Solver, UGE, ULE, sat, substitute

from conditions import RECORD, Run, constant, image, show

HARNESS, LAB, WORK = (Path(p).resolve() for p in sys.argv[1:4])
FIELDS = "count member express remote credit".split() + [
    f"{s}{i}" for i in range(1, 13) for s in "price requested stock grams eligible".split()]
# What the program's own input check admits. eligible, member, express and remote are flags.
LIMITS = {"count": (0, 12), "credit": (0, 10**9), "price": (1, 10**6), "requested": (1, 1000),
          "stock": (0, 10**6), "grams": (1, 10**5)}
JUMPS = {FlowControl.INDIRECT_BRANCH, FlowControl.RETURN}


def reference(order):
    """The calculation in plain Python, written independently of the lifted one."""
    count, member, express, remote, credit = order[:5]
    subtotal = savings = grams = missing = 0
    for i in range(count):
        price, requested, stock, weight, eligible = order[5 + 5 * i:10 + 5 * i]
        units = min(requested, stock)
        missing += requested - units
        subtotal += price * units
        grams += weight * units
        if eligible and member:
            savings += (price * units + 4) // 8
        elif eligible and units >= 5:
            savings += (price * units + 8) // 16
    net, freight = subtotal - savings, 0
    if grams:
        freight = 595 * (net < 7500) + 995 * express + 450 * remote
        freight += 175 * -(-max(grams - 2000, 0) // 1000)
    used = min(credit, net)
    return subtotal, savings, grams, missing, freight, used, net - used + freight


def harness(directory, order, *options):
    """Run the protected routine on one order. Returns the seven outputs and the steps."""
    Path(directory, "in").write_bytes(struct.pack("<65Q", *order))
    said = subprocess.run([HARNESS, LAB / "checkout.raw", "--start", "0x400957", "--stop", "0x400ada",
                           "--reg", "rdi=0x400d9c", "--stub", "0x400840", "--load", f"0x4022c0:{directory}/in",
                           "--dump", f"0x402280:56:{directory}/out", *options],
                          check=True, capture_output=True, text=True).stdout
    return struct.unpack("<7Q", Path(directory, "out").read_bytes()), int(said.split()[0])


def replay(order):
    """The recording and the seven outputs."""
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        out, _ = harness(d, order, "--trace", f"{d}/trace")
        return Path(d, "trace").read_bytes(), out


def outputs(order):
    """The seven outputs and the steps, without a recording."""
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        return harness(d, order)


def parts(one, two):
    """The last step two runs have in common before their addresses differ."""
    for at in range(0, min(len(one), len(two)), RECORD.size):
        if one[at:at + 8] != two[at:at + 8]:
            return at // RECORD.size - 1


def next_jump(trace, step):
    while True:
        rip, *_, code = RECORD.unpack_from(trace, step * RECORD.size)
        if Decoder(64, code, ip=rip).decode().flow_control in JUMPS:
            return step
        step += 1


def flip(run, claims, k, fields=1):
    """{field: value} that repeats branches 0..k-1 and takes the other side of branch k."""
    direct = list(run.variables(claims[k]))
    related = list(dict.fromkeys(direct + [n for c in claims[:k] if set(direct) & set(run.variables(c))
                                           for n in run.variables(c)]))
    choices = [(n,) for n in direct]
    if fields == 2:
        choices += [p for p in combinations(related, 2) if set(p) & set(direct)]
    for free in choices:
        s = Solver()
        s.set("timeout", 1500)
        for n in free:
            low, high = LIMITS.get(n.rstrip("0123456789"), (0, 1))
            s.add(UGE(BitVec(n, 64), low), ULE(BitVec(n, 64), high))
        for i, c in enumerate(claims[:k + 1]):
            fixed = [(v, constant(run.values[n], v)) for n, v in run.variables(c).items() if n not in free]
            c = substitute(c, *fixed)
            s.add(Not(c) if i == k else c)
        if s.check() == sat:
            return {n: s.model().eval(BitVec(n, 64), model_completion=True).as_long() for n in free}


def explore(order, settled=frozenset()):
    """Replay one order. Return its branches, each with a change that would flip it, the
    trace, and which branch targets were fetched. Two fields are tried only where a site
    has not been settled."""
    trace, out = replay(order)
    assert out == reference(order), order
    run = Run(trace, {0x4022C0 + 8 * i: pair for i, pair in enumerate(zip(FIELDS, order))}, IMAGE).walk()
    claims = [run.expand(b.value) == constant(b.taken, b.value) for b in run.branches]
    rows, targets = [], {b.taken for b in run.branches}
    for k, b in enumerate(run.branches):
        left, relation, right, other = run.condition(b)
        if other is None:                                   # after this run's decisions it cannot fail
            continue
        change = flip(run, claims, k)
        if change is None and other not in targets and frozenset((b.taken, other)) not in settled:
            change = flip(run, claims, k, fields=2)
        if other in run.fetched:
            targets.add(other)
        rows.append((b.step, b.taken, other, f"{show(run, left)} {relation} {show(run, right)}", change))
    return rows, trace, targets


def legal(order):
    """The same order, with something legal in the lines it does not use. The program does not
    look at them, unless z3 raises the count."""
    return list(order[:5 + 5 * order[0]]) + [1, 1, 1, 1, 0] * (12 - order[0])


def changed(order, change):
    new = list(order)
    for field, value in change.items():
        new[FIELDS.index(field)] = value
    return new


def check(job):
    """Replay a flipped order and see where it leaves the original run."""
    order, step, trace = job
    new, out = replay(order)
    return parts(trace, new), next_jump(trace, step), out == reference(order), out[-1]


def reach(job):
    rows, _, targets = explore(*job)
    return job[0], rows, targets


IMAGE = image(LAB / "checkout.raw")

if __name__ == "__main__":
    seed = legal(struct.unpack("<65Q", (LAB / "orders/mixed.bin").read_bytes()))
    rows, trace, targets = explore(seed)
    short = lambda text: text if len(text) < 44 else text[:18] + " ... " + text[-20:]
    with ProcessPoolExecutor(8) as pool:
        jobs = [(changed(seed, r[4]), r[0], trace) for r in rows if r[4]]
        verdicts = iter(list(pool.map(check, jobs)))
        good = 0
        for step, taken, other, text, change in rows:
            if not change:
                print(f"{step:7d}  {short(text):46} no order found")
                continue
            at, expected, correct, due = next(verdicts)
            good += at == expected and correct
            edit = ", ".join(f"{n} {seed[FIELDS.index(n)]} -> {v}" for n, v in change.items())
            print(f"{step:7d}  {short(text):46} {edit:34} parts at {at}"
                  f"{'' if at == expected else f', expected {expected}'}; due {due}{'' if correct else ' WRONG'}")
        print(f"{len(rows)} branches, {len(jobs)} orders written by z3, {good} parted where predicted\n", flush=True)

        sites, seen, todo, tried, runs = {}, {}, {}, {tuple(seed)}, [(list(seed), rows, targets)]
        while runs:
            for order, found, targets in runs:
                for step, taken, other, text, change in found:
                    site = frozenset((taken, other))
                    sites.setdefault(site, {}).setdefault(taken, text)
                    seen.setdefault(site, set()).update({taken, other} & targets)
                    if change:
                        todo.setdefault((site, other), tuple(changed(order, change)))
            chosen = {o for (site, other), o in todo.items() if other not in seen[site]} - tried
            tried |= chosen
            settled = frozenset(s for s in seen if len(seen[s]) == 2)
            runs = list(pool.map(reach, [(list(o), settled) for o in chosen]))
    print(f"{len(tried)} orders in total, {len(sites)} branch sites")
    for site, sides in sites.items():
        both = " | ".join(f"{t:x}: {short(text)}" for t, text in sides.items())
        print(f"  {'both ways' if len(seen[site]) == 2 else 'ONE WAY  '}  {both}")
