"""Lift aligned qword data paths between named input loads and one stored output.

Use dynamic def-use edges, never equality of sample values, to link operations.
Saved flags and addresses are concrete path assumptions.
"""

import csv
from collections import defaultdict
from pathlib import Path
import z3 as z
from iced_x86 import Decoder, OpKind, Register as R, RegisterExt
from inspect_trace import index, record


def edges(row):
    return [int(k) for k in row["consumers"].split(",") if k]


def memory(row):
    m = row["memory/bytes"]
    if not m:
        return None
    return int(m.split("/")[0], 16)


def select(path, fields):
    with open(path) as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    boundary = rows.pop()
    end = int(boundary["step"])
    live = {end}
    kept = []
    for row in reversed(rows):
        if row["instruction"] == "pushfq":
            continue
        if not live.isdisjoint(edges(row)):
            live.add(int(row["step"]))
            kept.append(row)
    active = set()
    selected = []
    for row in reversed(kept):
        if memory(row) in fields or int(row["step"]) in active:
            active.update(edges(row))
            selected.append(row)
    return end, selected


def bv(n):
    return z.BitVecVal(n, 64)


def evaluate(expr, values):
    pairs = [(z.BitVec(k, 64), bv(v)) for k, v in values.items()]
    return z.simplify(z.substitute(expr, *pairs)).as_long()


def recover(trace, tsv, fields, values, sink, expected):
    end, rows = select(tsv, fields)
    selected = {int(r["step"]) for r in rows} | {end}
    incoming = defaultdict(dict)
    samples = {}
    ops = []
    for row in rows:
        k = int(row["step"])
        pre = record.unpack_from(trace, k * record.size)
        post = record.unpack_from(trace, (k + 1) * record.size)
        ins = Decoder(64, pre[-1], ip=pre[0]).decode()
        if ins.ip != int(row["pc"], 16) or str(ins) != row["instruction"]:
            raise ValueError(f"trace mismatch at {k}")
        src = incoming.pop(k, {})
        addr = memory(row)
        op = str(ins).split()[0]
        if addr is not None and not row["memory/bytes"].endswith("/8"):
            raise ValueError(f"non-qword access at {k}")

        def reg(i):
            r = ins.op_register(i)
            if not RegisterExt.is_gpr64(r):
                raise ValueError(f"unsupported register at {k}: {ins}")
            return r

        def read(r):
            return src.get(r, bv(pre[1 + index(r)]))

        if op == "mov":
            if ins.op0_kind == OpKind.MEMORY:
                outputs = {("mem", addr): read(reg(1))}
            elif ins.op1_kind == OpKind.MEMORY:
                key = ("mem", addr)
                if key in src:
                    v = src[key]
                elif addr in fields:
                    name = fields[addr]
                    samples[name] = values[name]
                    v = z.BitVec(name, 64)
                else:
                    raise ValueError(f"missing store to {addr:#x} at {k}")
                outputs = {reg(0): v}
            else:
                outputs = {reg(0): read(reg(1))}
        elif op in ("mul", "imul") and ins.op_count == 1:
            extend = z.SignExt if op == "imul" else z.ZeroExt
            product = extend(64, read(R.RAX)) * extend(64, read(reg(0)))
            outputs = {
                R.RAX: read(R.RAX) * read(reg(0)),
                R.RDX: z.Extract(127, 64, product),
            }
        else:
            dest = reg(0)
            x = read(dest)
            if op == "not":
                v = -x - 1
            elif op in ("shr", "shl") and ins.op1_register == R.CL:
                if R.RCX in src:
                    raise ValueError("symbolic shift count")
                count = pre[2] & 63
                v = z.LShR(x, count) if op == "shr" else x << count
            elif op in ("add", "sub", "or", "and", "xor", "imul"):
                y = read(reg(1))
                v = {
                    "add": x + y,
                    "sub": x - y,
                    "or": x | y,
                    "and": x & y,
                    "xor": x ^ y,
                    "imul": x * y,
                }[op]
            else:
                raise ValueError(f"unsupported at {k}: {ins}")
            outputs = {dest: v}
        for dest, v in outputs.items():
            v = z.simplify(v)
            if isinstance(dest, int):
                observed = post[1 + index(dest)]
                if evaluate(v, samples) != observed:
                    raise ValueError(f"mismatch at {k}: {ins}")
                if op != "mov" and (
                    op not in ("mul", "imul")
                    or ("rax=" if dest == R.RAX else "rdx=") in row["post"]
                ):
                    ops.append(
                        (k, row["pc"], str(ins), observed, " ".join(str(v).split()))
                    )
            for use in edges(row):
                if use in selected:
                    incoming[use][dest] = v
    result = incoming[end][("mem", sink)]
    if evaluate(result, samples) != expected:
        raise ValueError("output mismatch")
    prefix = Path(tsv).with_suffix("")
    with open(str(prefix) + ".math.tsv", "w") as f:
        print("step", "pc", "operation", "value", "expression", sep="\t", file=f)
        for row in ops:
            print(*row, sep="\t", file=f)
    with open(str(prefix) + ".path.txt", "w") as f:
        print("Recorded inputs:", samples, file=f)
        print("Path expression (unsigned 64-bit):", result, sep="\n", file=f)
        print("Observed result:", expected, file=f)
        print(
            "Input-to-output instructions:", len(rows), "Arithmetic:", len(ops), file=f
        )
    return result, len(rows), len(ops)


def shifted(expr):
    """Recognize a zero-extended high slice."""
    if expr.decl().kind() != z.Z3_OP_CONCAT or expr.num_args() != 2:
        return None
    zero, high = expr.children()
    if (
        not z.is_bv_value(zero)
        or zero.as_long()
        or high.decl().kind() != z.Z3_OP_EXTRACT
    ):
        return None
    top, bottom = high.params()
    if top != high.arg(0).size() - 1:
        return None
    return high.arg(0), bottom


def division(expr):
    """Recognize exact division by a constant using an unsigned reciprocal."""
    part = shifted(expr)
    if not part:
        return None
    product, shift = part
    if product.decl().kind() != z.Z3_OP_BMUL or product.num_args() != 2:
        return None
    factor, operand = product.children()
    if not z.is_bv_value(factor) or not shifted(operand):
        return None
    source, pre = shifted(operand)
    maximum = (1 << source.size()) - 1
    m = factor.as_long()
    if not m or (maximum >> pre) * m >= 1 << product.size():
        return None
    scale = 1 << shift
    divisor = (scale + m - 1) // m
    # y*m/scale = y/divisor + y*error/(divisor*scale).
    # If the second term is less than 1/divisor, floors match for all y.
    if (maximum >> pre) * (divisor * m - scale) >= scale:
        return None
    return source, divisor << pre


def render(expr):
    """Readable modulo-64 pseudocode, retaining unsigned division boundaries."""
    kind = expr.decl().kind()
    if z.is_bv_value(expr):
        return str(expr.as_signed_long())
    if kind == z.Z3_OP_BADD:
        return (
            "(" + " + ".join(map(render, expr.children())).replace(" + -", " - ") + ")"
        )
    if kind == z.Z3_OP_BMUL:
        return (
            "*".join(map(render, expr.children())).replace("-1*", "-", 1)
            if expr.num_args() == 2
            and z.is_bv_value(expr.arg(0))
            and expr.arg(0).as_signed_long() == -1
            else "*".join(map(render, expr.children()))
        )
    part = division(expr)
    if part:
        return f"(u64({render(part[0])}) // {part[1]})"
    part = shifted(expr)
    if part and part[0].size() == 64:
        return f"(u64({render(part[0])}) // {1 << part[1]})"
    if kind == z.Z3_OP_UNINTERPRETED:
        return str(expr)
    raise ValueError(f"no readable form for {expr}")
