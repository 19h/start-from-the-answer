from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiment"))
from path_expr import recover, evaluate, render
from inspect_trace import record
from cases import inputs, expected

keys = "count member express remote credit".split() + [
    f"{s}{i}"
    for i in range(1, 13)
    for s in "price requested stock grams eligible".split()
]
fields = {0x4022C0 + i * 8: key for i, key in enumerate(keys)}
names = "subtotal savings grams backordered freight applied due".split()


def pcs(trace):
    # Compare every instruction address without decoding the whole trace again.
    return b"".join(trace[i : i + 8] for i in range(0, len(trace), record.size))


def analyze():
    trace = Path("mixed.trace").read_bytes()
    base = pcs(trace)
    orders = dict(inputs())
    models = {}
    with open("results/formulas.txt", "w") as f:
        print(
            "Unsigned 64-bit arithmetic on observed paths. Line numbers start at one.",
            file=f,
        )
        print(
            "output | full slice | input-to-output | arithmetic | observed | expression",
            file=f,
        )
        for tag in names + [
            "guest-due",
            "stock-due",
            "credit-due",
            "remote-due",
            "bulk-due",
        ]:
            case, _, field = tag.partition("-")
            if not field:
                case, field = "mixed", tag
            i = names.index(field)
            data = orders[case]
            raw = trace if case == "mixed" else Path(case + ".trace").read_bytes()
            ref = expected(data)[i]
            path = Path(f"results/{tag}.tsv")
            result, count, ops = recover(
                raw, path, fields, dict(zip(keys, data)), 0x402280 + i * 8, ref
            )
            if case == "mixed":
                models[field] = result
            with path.open() as t:
                total = sum(1 for _ in t) - 2
            print(tag, total, count, ops, ref, render(result), sep=" | ", file=f)
    with open("results/predictions.tsv", "w") as f:
        print(
            "case",
            "same_pc_sequence",
            "predicted_due",
            "actual_due",
            "matching_fields",
            sep="\t",
            file=f,
        )
        for case, data in orders.items():
            path = Path(case + ".trace")
            if not path.exists() or case == "bulk":
                continue
            same = pcs(path.read_bytes()) == base
            predicted = tuple(evaluate(models[n], dict(zip(keys, data))) for n in names)
            actual = struct.unpack("<7Q", Path("orders/" + case + ".out").read_bytes())
            hits = sum(a == b for a, b in zip(predicted, actual))
            print(case, same, predicted[-1], actual[-1], hits, sep="\t", file=f)
            if case.startswith("holdout"):
                assert same, case
            if same:
                assert predicted == actual, (case, predicted, actual)


if __name__ == "__main__":
    analyze()
