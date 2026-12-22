"""Cross-check two independently produced experiments after snapshot analysis."""

from pathlib import Path
import csv

root = Path(__file__).resolve().parent


def table(path):
    with path.open() as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def equations(path):
    return {
        f[0]: f[-1]
        for line in path.read_text().splitlines()[2:]
        if (f := line.split(" | "))
    }


a = root.parent / "results"
b = root / "results"
left = equations(a / "formulas.txt")
right = equations(b / "formulas.txt")
assert len(left) == 12 and left == right
print("12 rendered expressions match across the two VM builds.")
for old, new, count in [
    (a / "cases.tsv", root / "cases.tsv", 30),
    (a / "credit-probes.tsv", b / "credit-probes.tsv", 39),
]:
    rows = table(old)
    other = table(new)
    assert len(rows) == len(other) == count
    for x, y in zip(rows, other):
        del x["steps"], y["steps"]
        assert x == y, (x, y)
    print(f"{count} {new.name} rows match excluding step counts.")
holdouts = [
    row for row in table(b / "predictions.tsv") if row["case"].startswith("holdout")
]
assert len(holdouts) == 12 and all(
    row["same_pc_sequence"] == "True" and row["matching_fields"] == "7"
    for row in holdouts
)
print("84 of 84 held-out fields matched on the mixed path.")
for tag in ["stock", "credit", "guest", "remote"]:
    with (b / f"{tag}-branch.tsv").open() as f:
        last = f.readlines()[-1]
    assert "ret ->" in last
print("All four first divergent transfers used RET.")
