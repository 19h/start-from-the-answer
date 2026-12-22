"""Lift a supported suffix of a dynamic value slice to fixed-width expressions."""

import operator
from itertools import pairwise

import z3 as z
from iced_x86 import Decoder, OpKind, RegisterExt
from iced_x86 import Register as R

from inspect_trace import XMM_BASE, label, lanes, record

BINARY = {
    "add": ("+", operator.add),
    "sub": ("-", operator.sub),
    "imul": ("*", operator.mul),
    "xor": ("^", operator.xor),
    "and": ("&", operator.and_),
    "or": ("|", operator.or_),
}
UNARY = {
    "inc": lambda x: x + 1,
    "dec": lambda x: x - 1,
    "neg": operator.neg,
    "not": operator.invert,
}
COPIES = {"mov", "movzx", "movsx", "movsxd", "push", "pop", "movsd", "movss"}
SHIFTS = {"shl", "shr", "sal", "sar"}


def supported(op):
    """Everything else is a cut: the lifted range starts after it."""
    return (
        op in COPIES
        or op in BINARY
        or op in UNARY
        or op in SHIFTS
        or op in ("lea", "call", "ret")
    )


def resize(v, width, signed=False):
    if v.size() == width:
        return v
    if v.size() > width:
        return z.Extract(width - 1, 0, v)
    return (z.SignExt if signed else z.ZeroExt)(width - v.size(), v)


def reg_lanes(reg):
    return tuple(lanes(reg))


def observed(r, loc):
    if 128 <= loc[0] < 160:  # flag lane: one bit of the traced rflags
        return (r[17] >> (loc[0] - 128)) & 1
    if loc[0] >= 256:
        raise ValueError(f"the recording does not hold the value of {label(loc[0])}")
    return (r[1 + loc[0] // 8] >> (8 * (loc[0] % 8))) % (1 << (8 * len(loc)))


class State:
    def __init__(self):
        self.bytes = {}
        self.bindings = []
        self.origins = []
        self.checked = 0

    def write(self, loc, v):
        assert len(loc) * 8 == v.size()
        for i, x in enumerate(loc):
            self.bytes[x] = (v, i)
        if loc[0] < 128 and len(loc) == 4:
            for x in range(loc[0] + 4, loc[0] + 8):
                self.bytes[x] = (z.BitVecVal(0, 8), 0)

    def read(self, loc, value=None, step=None):

        parts = []
        pos = 0
        while pos < len(loc):
            x = loc[pos]
            end = pos + 1
            if x not in self.bytes:
                if value is None:
                    raise ValueError(f"unresolved bytes at {label(x)}, step {step}")
                while end < len(loc) and loc[end] not in self.bytes:
                    end += 1
                width = 8 * (end - pos)
                v = z.BitVec(f"s{len(self.bindings)}", width)
                sample = (value >> (pos * 8)) % (1 << width)
                self.bindings.append((v, z.BitVecVal(sample, width)))
                self.origins.append(
                    f"{v}: u{width} = {sample}  # {label(x)} at step {step}"
                )
                for i, key in enumerate(loc[pos:end]):
                    self.bytes[key] = (v, i)
                offset = 0
            else:
                v, offset = self.bytes[x]
                while end < len(loc) and loc[end] in self.bytes:
                    w, j = self.bytes[loc[end]]
                    if w is not v or j != offset + end - pos:
                        break
                    end += 1
            parts.append(z.Extract(8 * (offset + end - pos) - 1, 8 * offset, v))
            pos = end
        return z.simplify(parts[0] if len(parts) == 1 else z.Concat(*reversed(parts)))

    def check(self, v, expected, k):
        actual = (
            z.simplify(z.substitute(v, *self.bindings))
            if self.bindings
            else z.simplify(v)
        )
        if actual.as_long() != expected:
            raise ValueError(f"symbolic mismatch at step {k}: {actual} vs {expected}")
        self.checked += 1


def transition(events, result):
    """Match both next operands against symbolic expressions, never concrete samples."""
    if len(events) < 3:
        return []
    _, op, x, y, _, _ = events[0]
    if not z.eq(events[-1][4], result):
        return []
    choices = [
        ("x", lambda a, b, c: a),
        ("y", lambda a, b, c: b),
        ("t", lambda a, b, c: c),
    ]
    for name in ("x", "y"):
        for bits in (32, x.size()):
            if bits > x.size():
                continue
            for delta in (-1, 1):

                def advance(a, b, c, name=name, bits=bits, delta=delta):
                    return resize(
                        resize(a if name == "x" else b, bits) + delta, a.size()
                    )

                choices.append((f"u{bits}({name} {delta:+})", advance))
    updates = []
    functions = []
    for j in (2, 3):
        for text, fn in choices:
            if all(
                z.eq(z.simplify(fn(*prev[2:5])), nxt[j])
                for prev, nxt in pairwise(events)
            ):
                updates.append(text)
                functions.append(fn)
                break
        else:
            return []
    # Rebuild the proposed loop with independent initial operands. Check each
    # iteration again after substituting the actual, possibly related, seeds.
    x0, y0 = z.BitVecs("x0 y0", x.size())
    a, b = x0, y0
    for event in events:
        t = z.simplify(BINARY[op][1](a, b))
        if not z.eq(z.simplify(z.substitute(t, (x0, x), (y0, y))), event[4]):
            return []
        a, b = [z.simplify(fn(a, b, t)) for fn in functions]
    return [
        "# Candidate loop for this path, with simultaneous assignment",
        f"# Initial x0 = {x}, y0 = {y}",
        f"# Loop expression (u{x.size()}): {t}",
        "x, y = x0, y0",
        f"repeat {len(events)} times:",
        f"    t = u{x.size()}(x {BINARY[op][0]} y)",
        f"    x, y = {updates[0]}, {updates[1]}",
        "return t",
    ]


def recover(data, log, last, seeds, path, start=None):
    rows = list(reversed(log))
    if start is None:
        start = 0
        for k, _, ins, *_ in rows:
            if not supported(ins.split()[0]):
                start = k + 1
        # Prefer whole operands after unsupported setup, before binary arithmetic.
        if start:
            for k, _, text, memory, *_ in rows:
                if k < start:
                    continue
                if text.split()[0] in BINARY:
                    break
                if memory.endswith("/8") and text.startswith("mov ") and ",[" in text:
                    start = k
                    break
    if not 0 <= start <= last:
        raise ValueError("invalid symbolic start")
    state = State()
    events = []
    lines = []
    for k, pc, text, memory, *_ in rows:
        if k < start:
            continue
        lift(data, state, events, lines, k, pc, text, memory)
    loc = tuple(seeds)
    try:
        value = observed(record.unpack_from(data, last * record.size), loc)
    except ValueError:
        value = None  # sink bytes may be written inside the lifted range
    result = state.read(loc, value, last)
    if loc[0] < 128:
        state.check(
            result, observed(record.unpack_from(data, last * record.size), loc), last
        )
    concrete = (
        z.simplify(z.substitute(result, *state.bindings)) if state.bindings else result
    )
    loop = []
    if events:
        root = events[-1]
        group = [e for e in events if (e[1], e[5]) == (root[1], root[5])]
        loop = transition(group, result)
    report = [
        f"# Fixed path, steps {start}..{last} (exclusive), concrete memory addresses",
        "# Symbols are live values at first read, not necessarily function arguments.",
        *state.origins,
        "",
        f"result: u{result.size()} = {result}",
        f"# Observed inputs give {concrete}. Checked {state.checked} register/read values.",
        "",
        *loop,
        "",
        *lines,
    ]
    path.write_text("\n".join(report) + "\n")
    print(f"u{result.size()} output: {result} = {concrete}")
    if loop:
        print("\n".join(loop))


def lift(data, state, events, lines, k, pc, text, memory):
    r = record.unpack_from(data, k * record.size)
    after = record.unpack_from(data, (k + 1) * record.size)
    ins = Decoder(64, r[-1], ip=r[0]).decode()
    op = text.split()[0]
    if not supported(op):
        raise ValueError(f"unsupported instruction at {k}: {text}")
    mem = None
    if memory:
        if "," in memory:
            raise ValueError(f"multiple memory operands at {k}")
        base, size = (int(x, 0) for x in memory.split("/"))
        mem = tuple(range(256 + base, 256 + base + size))

    def location(i):
        kind = ins.op_kind(i)
        if kind == OpKind.MEMORY:
            return mem
        if kind == OpKind.REGISTER and (
            RegisterExt.is_gpr(ins.op_register(i))
            or RegisterExt.is_xmm(ins.op_register(i))
        ):
            return reg_lanes(ins.op_register(i))
        raise ValueError(f"unsupported operand at {k}: {text}")

    if ins.stack_pointer_increment:
        # push/pop/call/ret also write RSP; plant it from the trace.
        state.write(reg_lanes(R.RSP), z.BitVecVal(observed(after, reg_lanes(R.RSP)), 64))
    if op in ("call", "ret"):
        # Only the stack pointer matters for data flow here.
        lines.append(f"# {k}  {text}  =>  rsp planted from trace")
        return
    dest = mem if op == "push" else location(0)
    if op in ("movsd", "movss") and dest[0] >= XMM_BASE:
        # movsd/movss write only the low qword/dword of the XMM register.
        dest = range(dest[0], dest[0] + (8 if op == "movsd" else 4))
    width = len(dest) * 8

    def read(loc):
        if loc[0] < 160:
            value = observed(r, loc)
        elif op in COPIES and dest[0] < 128 and len(dest) >= len(loc):
            value = observed(after, dest) % (1 << (8 * len(loc)))
        else:
            value = None
        expr = state.read(loc, value, k)
        if value is not None:
            state.check(expr, value, k)
        return expr

    def operand(i):
        if ins.op_kind(i) in (OpKind.REGISTER, OpKind.MEMORY):
            return resize(read(location(i)), width, op in ("movsx", "movsxd"))
        return z.BitVecVal(ins.immediate(i), width)

    if op == "pop":
        v = read(mem)
    elif op in COPIES:
        v = operand(0 if op == "push" else 1)
    elif op in UNARY:
        v = UNARY[op](read(dest))
    elif op in SHIFTS:
        if ins.op_count != 2:
            raise ValueError(f"expected two operands at {k}: {text}")
        x, y = read(dest), operand(1)
        count = y & (63 if width == 64 else 31)
        v = z.LShR(x, count) if op == "shr" else x >> count if op == "sar" else x << count
    elif op == "lea":
        base, index = ins.memory_base, ins.memory_index
        named = base if base != R.NONE else index
        bits = 64 if named == R.NONE else 8 * RegisterExt.size(named)
        v = z.BitVecVal(ins.memory_displacement & ((1 << bits) - 1), bits)
        if index != R.NONE:
            v = v + read(reg_lanes(index)) * ins.memory_index_scale
        # For a RIP-relative operand the displacement is already the whole address.
        if base not in (R.NONE, R.RIP, R.EIP):
            v = v + read(reg_lanes(base))
        v = resize(v, width)
    else:
        if ins.op_count != 2:
            raise ValueError(f"expected two operands at {k}: {text}")
        x, y = read(dest), operand(1)
        v = z.simplify(BINARY[op][1](x, y))
        events.append((k, op, x, y, v, pc))
    v = z.simplify(v)
    state.write(dest, v)
    if dest[0] < 128:
        state.check(v, observed(after, dest), k)
    if op not in COPIES:
        lines.append(f"# {k}  {text}  =>  {v}")
