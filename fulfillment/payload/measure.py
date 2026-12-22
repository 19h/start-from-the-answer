"""Fresh checkout replays, independent of the unpacking process."""

from pathlib import Path
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cases import inputs, expected
from analyze import names
from concurrent.futures import ThreadPoolExecutor


def measure(item):
    case, data = item
    prefix = Path("orders") / case
    cmd = ["./replay", "--dump", f"0x402280:56:{prefix}.out"]
    if case != "mixed":
        cmd += ["--load", f"0x4022c0:orders/{case}.bin"]
    if case.startswith("holdout") or case in (
        "mixed",
        "credit",
        "guest",
        "price",
        "stock",
        "remote",
        "bulk",
    ):
        cmd += ["--trace", case + ".trace"]
    status = subprocess.check_output(cmd, text=True)
    values = struct.unpack("<7Q", prefix.with_suffix(".out").read_bytes())
    assert values == expected(data), (case, status, values)
    return case, int(status.split()[0]), *values


if __name__ == "__main__":
    Path("orders").mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as pool, open("cases.tsv", "w") as f:
        print("order", "steps", *names, sep="\t", file=f)
        for row in pool.map(measure, inputs()):
            print(*row, sep="\t", file=f, flush=True)
