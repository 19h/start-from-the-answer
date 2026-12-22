"""Find where two recovered expressions meet. Test the candidate guard in RAX.

Each probe is also run through checkout.protected, unless --no-native is given.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import check_output
import struct
import sys
import z3 as z
from analyze import keys, fields, inputs, expected, recover, evaluate, render


def model(case, tag):
    data = dict(inputs())[case]
    return recover(
        Path(case + ".trace").read_bytes(),
        f"results/{tag}.tsv",
        fields,
        dict(zip(keys, data)),
        0x4022B0,
        expected(data)[-1],
    )[0]


def probe(job):
    name, delta, data, prediction, threshold = job
    base = Path("orders") / f"{name}-probe{delta:+}"
    base.with_suffix(".bin").write_bytes(
        struct.pack("<65Q", *data, *([0] * (65 - len(data))))
    )
    out = check_output(
        ["./replay", "--load", f"0x4022c0:{base}.bin"], timeout=60
    ).decode()
    actual = int(out.split("result=")[1])
    assert prediction == actual == expected(data)[-1]
    if "--no-native" not in sys.argv:
        native = check_output(
            ["./checkout.protected"],
            input=(" ".join(map(str, data)) + "\n").encode(),
            timeout=10,
        )
        assert actual == int(native.split(b"due=")[1])
    return name, threshold, data[4], out.split()[0], prediction, actual


if __name__ == "__main__":
    left = model("mixed", "due")
    right = model("credit", "credit-due")
    credit = z.BitVec("credit", 64)
    candidate = z.simplify(left - right + credit)
    assert "credit" not in render(candidate)
    # The two observed paths have distinct lengths, including at the tie.
    lengths = {
        case: Path(case + ".trace").stat().st_size // struct.calcsize("<18Q15s") - 1
        for case in ("mixed", "credit")
    }
    assert lengths["mixed"] != lengths["credit"]
    with open("results/credit-rule.txt", "w") as f:
        print("threshold =", render(candidate), file=f)
        print("if credit < threshold: due =", render(left), file=f)
        print("else: due =", render(right), file=f)
    joined = z.If(z.ULT(credit, candidate), left, right)
    jobs = []
    for name, data in inputs():
        if name != "mixed" and not name.startswith("holdout"):
            continue
        point = evaluate(candidate, dict(zip(keys, data)))
        for delta in (-1, 0, 1):
            order = data.copy()
            order[4] = point + delta
            jobs.append(
                (name, delta, order, evaluate(joined, dict(zip(keys, order))), point)
            )
    with ThreadPoolExecutor(4) as pool, open("results/credit-probes.tsv", "w") as f:
        print(
            "case",
            "predicted_crossover",
            "credit",
            "steps",
            "predicted_due",
            "actual_due",
            sep="\t",
            file=f,
        )
        for row in pool.map(probe, jobs):
            assert int(row[3]) == lengths["mixed" if row[2] < row[1] else "credit"]
            print(*row, sep="\t", file=f, flush=True)
