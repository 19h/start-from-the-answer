"""Generate bounded orders and compute expected invoices independently."""

from pathlib import Path
import struct
from math import ceil


def inputs():
    mixed = list(map(int, Path("mixed.txt").read_text().split()))
    yield "mixed", mixed
    for name, i, v in [
        ("price", 5, 1507),
        ("guest", 1, 0),
        ("light", 8, 100),
        ("remote", 3, 1),
        ("credit", 4, 9000),
        ("stock", 7, 3),
        ("unfilled_price", 15, 999999),
        ("credit_more", 4, 1300),
    ]:
        other = mixed.copy()
        other[i] = v
        yield name, other
    # Held-out mix of prices, quantities, partial inventory, credit and weight.
    from random import Random

    rand = Random(1701)
    for i in range(12):
        data = mixed.copy()
        data[4] = rand.randint(0, 4000)
        data[5:9] = [
            rand.randint(1500, 3000),
            rand.randint(5, 9),
            rand.randint(1, 4),
            rand.randint(600, 1800),
        ]
        data[10:14] = [
            rand.randint(900, 1300),
            rand.randint(6, 9),
            10,
            rand.randint(250, 650),
        ]
        data[16] = rand.randint(1, 8)
        data[20:24] = [
            rand.randint(400, 1100),
            rand.randint(1, 3),
            4,
            rand.randint(100, 300),
        ]
        yield f"holdout{i:02}", data
    yield "empty", [0] * 5
    yield "soldout", [1, 1, 1, 1, 500, 700, 2, 0, 500, 1]
    for price, grams in [
        (7499, 2000),
        (7500, 2000),
        (7500, 2001),
        (7500, 3000),
        (7500, 3001),
    ]:
        yield f"edge{price}_{grams}", [1, 0, 0, 0, 0, price, 1, 1, grams, 0]
    yield "bulk", [1, 0, 0, 0, 0, 1000, 5, 5, 100, 1]
    yield "small", [1, 0, 0, 0, 0, 1000, 4, 5, 100, 1]


def expected(data):
    count, member, express, remote, credit = data[:5]
    assert len(data) == 5 + 5 * count
    sub = discount = weight = back = 0
    for price, units, stock, g, eligible in zip(*[iter(data[5:])] * 5):
        qty = min(units, stock)
        back += units - qty
        sub += price * qty
        weight += g * qty
        if eligible and (member or qty >= 5):
            divisor = 8 if member else 16
            discount += (price * qty + divisor // 2) // divisor
    net = sub - discount
    freight = (
        0
        if not weight
        else 595 * (net < 7500)
        + 175 * max(0, ceil(weight / 1000) - 2)
        + 995 * express
        + 450 * remote
    )
    return (
        sub,
        discount,
        weight,
        back,
        freight,
        min(net, credit),
        freight + max(net - credit, 0),
    )


if __name__ == "__main__":
    Path("orders").mkdir(exist_ok=True)
    for name, data in inputs():
        Path(f"orders/{name}.bin").write_bytes(
            struct.pack("<65Q", *data, *([0] * (65 - len(data))))
        )
