"""The pricing routine, put back together, against the protected program.

usage: recovered.py HARNESS LAB WORKDIR [SEED]        LAB is the directory with checkout.raw

quote() is the listing at the end of section 10. Every line of it comes out of recordings: the
tests are the branches that conditions.py lists, and the arithmetic is that of the path formulas
on their two sides. Here it is compared with the program itself, on 480 random orders of up to
twelve lines and in all seven output fields. A quarter of the orders use the whole range that
the program admits, and a third have a credit at the threshold or one cent beside it.
"""

import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor


def quote(count, member, express, remote, credit, lines):
    subtotal = savings = weight = missing = 0
    for price, requested, stock, grams, eligible in lines[:count]:
        missing += max(requested - stock, 0)
        shipped = min(requested, stock)
        amount = shipped * price
        subtotal += amount
        weight += shipped * grams
        if eligible and member:
            savings += (amount + 4) // 8
        elif eligible and shipped > 4:
            savings += (amount + 8) // 16
    net, freight = subtotal - savings, 0
    if weight:
        freight = 595 * (net <= 7499) + 995 * express + 450 * remote
        if weight > 2000:
            freight += 175 * ((weight - 1001) // 1000)
    used = min(credit, net)
    return subtotal, savings, weight, missing, freight, used, net - used + freight


def priced(order):
    return quote(*order[:5], [order[i:i + 5] for i in range(5, len(order), 5)])


def random_order(rng, k):
    top = (10**6, 1000, 10**6, 10**5) if k % 4 == 3 else (3000, 12, 12, 700)
    count = rng.randint(0, 12)
    order = [count, rng.randint(0, 1), rng.randint(0, 1), rng.randint(0, 1), rng.choice((0, rng.randint(0, 40000)))]
    for i in range(12):
        price, requested, stock, grams = top
        order += [rng.randint(1, price), rng.randint(1, requested), rng.randint(0, stock), rng.randint(1, grams),
                  rng.randint(0, 1)] if i < count else [0] * 5
    if k % 3 == 0:
        subtotal, savings, *_ = priced(order)
        order[4] = min(max(subtotal - savings + rng.randint(-1, 1), 0), 10**9)
    return order


if __name__ == "__main__":
    import explore as e

    rng = random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 20261222)
    orders = [random_order(rng, k) for k in range(480)]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(e.outputs, orders))
    same = sum(priced(order) == out for order, (out, _) in zip(orders, results))
    steps = [n for _, n in results]
    sizes = Counter(order[0] for order in orders)
    print(f"{same} of {len(orders)} orders agree in all seven fields, "
          f"{min(sizes)} to {max(sizes)} lines, {min(steps):,d} to {max(steps):,d} steps")
