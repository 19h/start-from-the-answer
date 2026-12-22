"""Cross-check captured results, dataflow edges, recurrence and live interventions."""

import csv
from pathlib import Path
import sys
from subprocess import check_output, check_call
from inspect_trace import record

for n in (0, 1, 2, 5, 10, 11, 20, 93):
    with open(f"{n}.trace", "rb") as f:
        f.seek(-record.size, 2)
        end = record.unpack(f.read(record.size))
    expected = int(check_output(["../fibonacci-hello/fibonacci", str(n)]).split()[-1])
    assert end[0] == 0x400765 and end[4] == expected and end[6] == n
    with open(f"{n}.value.tsv") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    seen = {int(rows[-1]["step"])}
    for row in reversed(rows[:-1]):
        k = int(row["step"])
        assert all(j in seen and j > k for j in map(int, row["consumers"].split(",")))
        seen.add(k)
    adds = [int(x["step"]) for x in rows if x["pc"] == "68e598"]
    assert adds == [31116 + 22547 * i for i in range(n - 1)]
    print(n, expected, rows[-1]["step"], len(rows) - 1, len(adds))

a, b = [Path(f"{n}.trace").read_bytes() for n in (10, 11)]
assert (
    next(i for i in range(0, len(a), record.size) if a[i : i + 8] != b[i : i + 8])
    == 245788 * record.size
)
with open("recurrence.tsv", "w") as f:
    print("step", "rcx", "r11", "sum", "in_value_slice", sep="\t", file=f)
    for i in range(10):
        k = 31116 + 22547 * i
        r = record.unpack_from(a, k * record.size)
        s = record.unpack_from(a, (k + 1) * record.size)
        assert r[0] == 0x68E598 and r[2] + r[12] == s[2]
        print(k, r[2], r[12], s[2], i < 9, sep="\t", file=f)
for step, expected in [(31116, 89), (211492, 56), (234039, 55), (235478, 89)]:
    change = "235478:rdx" if step == 235478 else f"{step + 1}:rcx"
    result = check_output(["./fib", "10", "--bump", change], text=True)
    assert result.strip().endswith(f"result={expected}")
    print(step, result.strip())

# Separate native program. Resolve fixture symbols from the linker output.
check_call(
    [
        "cc",
        "-nostdlib",
        "-no-pie",
        "-Wl,--build-id=none",
        "factorial.s",
        "-o",
        "factorial",
    ]
)
symbols = {
    name: hex(int(addr, 16))
    for addr, _, name in (
        row.split() for row in check_output(["nm", "factorial"], text=True).splitlines()
    )
}
sink = symbols["result"] + ":8"
for n, expected in [(5, 120), (6, 720)]:
    result = check_output(
        [
            "target/debug/fib-trace",
            "factorial",
            "--start",
            symbols["_start"],
            "--stop",
            symbols["done"],
            "--reg",
            f"rdi={n}",
            "--result",
            sink,
            "--trace",
            f"fact{n}.trace",
        ],
        text=True,
    )
    assert result.strip().endswith(f"result={expected}")
check_call([sys.executable, "slice.py", "fact5.trace", "--sink", sink, "--symbolic"])
check_call([sys.executable, "slice.py", "fact5.trace", "--compare", "fact6.trace"])
ops = Path("fact5.value.ops.tsv").read_text()
assert ops.count("imul rax,rdi") == 5 and "add r8" not in ops
assert "jne " in Path("fact5.dispatch.tsv").read_text()
assert Path("10.value.ops.tsv").read_text().count("add rcx,r11") == 9

# These expected coefficients are fixture checks only. Recovery uses the slice.
check_call([sys.executable, "slice.py", "10.trace", "--sink", "rbx", "--symbolic"])
fib_expr = Path("10.value.expr.txt").read_text()
assert "34*x0 + 55*y0" in fib_expr and "repeat 9 times" in fib_expr
assert "x, y = y, t" in fib_expr
fact_expr = Path("fact5.value.expr.txt").read_text()
assert "repeat 5 times" in fact_expr and "u64(x * y)" in fact_expr
assert "u32(y -1)" in fact_expr and "give 120." in fact_expr
for step, coefficient in [(22343, 34), (21727, 55)]:
    result = check_output(["./fib", "10", "--bump", f"{step}:rcx"], text=True)
    assert result.strip() == f"253841 steps result={55 + coefficient}"
    print(step, result.strip())

# concolic.py: the same factorial trace lifted with the argument symbolic. The
# loop count becomes a path constraint, so another argument must be reported
# as leaving the recorded path.
import concolic

lift = concolic.Lift()
concolic.load_elf(lift, "factorial")
lift.run("fact5.trace", [("rdi", 8, "n")])
roots = lift.sink("rax")
assert roots[0] < 0 and lift.v(roots[0]) == 120
value, violated = lift.evaluate({"n": 5}, roots)
assert value == [120] and not violated
value, violated = lift.evaluate({"n": 6}, roots)
assert value == [6 * 5 * 4 * 3 * 2] and violated
print("concolic factorial", lift.steps, "steps,", len(lift.constraints), "path constraints")
