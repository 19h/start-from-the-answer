"""Compare every case across the native programs, RAX and the calculation in cases.py.

--no-native leaves out the native programs. They need x86-64 Linux, and checkout also
needs VMProtect's SDK library.
"""

from cases import inputs, expected
from pathlib import Path
from subprocess import check_output
import struct
import sys
from concurrent.futures import ThreadPoolExecutor

NATIVE = [] if "--no-native" in sys.argv else ["checkout", "checkout.protected"]


def check(case):
    name, data = case
    ref = expected(data)
    for exe in NATIVE:
        line = check_output(
            ["./" + exe], input=(" ".join(map(str, data)) + "\n").encode(), timeout=10
        )
        values = tuple(int(field.split(b"=")[1]) for field in line.split())
        assert values == ref, (name, exe, ref, values)
    out = Path(f"orders/{name}.out")
    args = [
        "./replay",
        "--load",
        f"0x4022c0:orders/{name}.bin",
        "--dump",
        f"0x402280:56:{out}",
    ]
    if name.startswith("holdout") or name in (
        "mixed",
        "guest",
        "light",
        "credit",
        "price",
        "stock",
        "bulk",
        "remote",
        "unfilled_price",
        "credit_more",
    ):
        args += ["--trace", name + ".trace"]
    steps = check_output(args, timeout=60).split()[0].decode()
    values = struct.unpack("<7Q", out.read_bytes())
    assert values == ref, (name, ref, values)
    return (name, steps, *values)


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool, open("results/cases.tsv", "w") as f:
        print(
            "order",
            "steps",
            "subtotal",
            "savings",
            "grams",
            "backordered",
            "freight",
            "applied",
            "due",
            sep="\t",
            file=f,
        )
        for row in pool.map(check, inputs()):
            print(*row, sep="\t", file=f, flush=True)
