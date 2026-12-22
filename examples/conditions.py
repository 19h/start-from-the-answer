"""List every branch a recorded run took, as a condition on its inputs.

usage: conditions.py TRACE ELF rax=n rbx=n ...
       conditions.py TRACE ELF ADDRESS:FILE NAME NAME ...      8-byte fields at ADDRESS

This VM turns the program's branches into data: a comparison becomes a bit, the bit becomes a
mask, and the mask selects a bytecode address. So an input reaches control flow when it
reaches the address of a load. Walk the trace forward with z3 expressions for the bytes that
derive from an input, and nothing else. When the address of a load is such an expression,
that is a branch: note "this address, given these inputs", replace it by the recorded
address, and go on. Native conditional jumps count too, so the script reads unprotected code
as well.

Every modeled result is compared with the recording. An instruction that is not modeled
gives its result a name of its own ("opaque..."). Junk does that all the time. If it ever
mattered, the name would show up in a condition, and the script stops instead of printing one.
"""

import struct
import sys
from collections import namedtuple
from pathlib import Path

from iced_x86 import (Decoder, FlowControl, InstructionInfoFactory, MemorySizeExt,
                      Mnemonic as M, OpAccess, OpKind, Register as R, RegisterExt, RflagsBits)
from z3 import (BitVec, BitVecVal, BoolVal, Concat, Extract, If, LShR, Not, Or, RotateLeft,
                RotateRight, SignExt, Solver, UGE, UGT, ULE, ULT, ZeroExt, is_bv_value, is_const,
                sat, simplify, substitute, unsat, Z3_OP_BNOT, Z3_OP_UNINTERPRETED)

RECORD = struct.Struct("<18Q15s")
NAMES = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
FLAGS = CF, PF, AF, ZF, SF, OF = 1, 4, 16, 64, 128, 2048
WRITES = {OpAccess.WRITE, OpAccess.READ_WRITE, OpAccess.COND_WRITE, OpAccess.READ_COND_WRITE}
READS = {OpAccess.READ, OpAccess.READ_WRITE, OpAccess.COND_READ, OpAccess.READ_COND_WRITE,
         OpAccess.COND_WRITE}
INFO = InstructionInfoFactory()
EFLAGS = ((RflagsBits.CF, CF), (RflagsBits.PF, PF), (RflagsBits.AF, AF),
          (RflagsBits.ZF, ZF), (RflagsBits.SF, SF), (RflagsBits.OF, OF))

# A branch: the step that uses the address, the address as an expression, the recorded value,
# and what the flags behind it were computed from.
Branch = namedtuple("Branch", "step value taken sources")


def number(reg):
    return RegisterExt.full_register(reg) - R.RAX


def lanes(reg):
    first = 8 * number(reg) + (R.AH <= reg <= R.BH)
    return range(first, first + RegisterExt.size(reg))


def part(value, reg):
    """The bits of a 64-bit register value that a register name covers."""
    return (value >> 8 * (R.AH <= reg <= R.BH)) & ((1 << 8 * RegisterExt.size(reg)) - 1)


def constant(value, like):
    return BitVecVal(value, like.size())


class Template:
    """What one instruction reads and writes. Computed once per address and code."""

    def __init__(self, ins):
        info = INFO.info(ins)
        self.ins, self.reads, self.writes = ins, set(), set()
        for u in info.used_registers():
            if RegisterExt.is_gpr(u.register):
                if u.access in WRITES:
                    self.writes.update(lanes(u.register))
                if u.access in READS:
                    self.reads.update(lanes(u.register))
        self.memory = [(m, MemorySizeExt.size(m.memory_size), m.access in WRITES, m.access in READS)
                       for m in info.used_memory()]
        self.flags_read = sum(own for iced, own in EFLAGS if ins.rflags_read & iced)
        self.flags_written = sum(own for iced, own in EFLAGS if ins.rflags_modified & iced)

    def places(self, regs):
        out = []
        for m, size, writes, reads in self.memory:
            at = m.displacement + (regs[1 + number(m.base)] if m.base else 0)
            at += m.scale * regs[1 + number(m.index)] if m.index else 0
            out.append((at % 2**64, size, writes, reads, m))
        return out


def flags_of(kind, a, b, r):
    """The defined flags of a result, as z3 conditions."""
    low = Extract(7, 0, r)
    low = low ^ LShR(low, 4)
    low = low ^ LShR(low, 2)
    low = low ^ LShR(low, 1)
    out = {ZF: r == 0, SF: r < 0, PF: Extract(0, 0, low) == 0}
    if kind == "add":
        out |= {CF: ULT(r, a), AF: ULT(r & 15, a & 15), OF: ((a ^ r) & (b ^ r)) < 0}
    elif kind == "sub":
        out |= {CF: ULT(a, b), AF: ULT(a & 15, b & 15), OF: ((a ^ b) & (a ^ r)) < 0}
    elif kind == "logic":
        never = r != r
        out |= {CF: never, OF: never}
    return out


class Run:
    def __init__(self, trace, inputs, initial):
        """inputs: {register or address: (name, recorded value)}, 8 bytes each.
        initial(address, size): what memory held before the run."""
        self.trace, self.initial = trace, initial
        self.steps = len(trace) // RECORD.size - 1
        self.registers, self.memory, self.flags = {}, {}, {}   # byte -> (expression, which byte)
        self.values, self.names = {}, []        # recorded value of every symbol; (symbol, definition)
        self.stored, self.seen, self.templates = {}, {}, {}
        self.fetched = set()                    # every address read without an input's influence
        self.sources, self.branches, self.assumptions, self.opaque = {}, [], [], 0
        for place, (name, value) in inputs.items():
            self.values[name] = value
            cells = self.registers if place in range(R.RAX, R.R15 + 1) else self.memory
            for k, i in enumerate(lanes(place) if cells is self.registers else range(place, place + 8)):
                cells[i] = (BitVec(name, 64), k)

    # --- expressions ----------------------------------------------------------------------------

    def record(self, step):
        return RECORD.unpack_from(self.trace, step * RECORD.size)

    def variables(self, e):
        """The symbols in an expression. Remembered per node, so shared parts cost nothing."""
        if e.get_id() not in self.seen:
            names = {}
            if is_const(e):
                if e.decl().kind() == Z3_OP_UNINTERPRETED:
                    names[str(e)] = e
            for child in e.children():
                names.update(self.variables(child))
            self.seen[e.get_id()] = names, e            # holding e keeps its id unique
        return self.seen[e.get_id()][0]

    def evaluate(self, e, values=None):
        values = values or self.values
        pairs = [(v, constant(values[n], v)) for n, v in self.variables(e).items()]
        return simplify(substitute(e, *pairs)).as_long()

    def symbol(self, name, bits, value):
        self.values[name] = value
        return BitVec(name, bits)

    def named(self, e, name):
        """Give an operand a name so that conditions stay small. The definition is kept."""
        if is_const(e):
            return e
        v = self.symbol(name, e.size(), self.evaluate(e))
        self.names.append((v, e))
        return v

    def expand(self, e, down_to=0):
        """Put definitions back, newest first, except for the first `down_to` names."""
        for v, definition in reversed(self.names[down_to:]):
            if str(v) in self.variables(e):
                e = substitute(e, (v, definition))
        return simplify(e)

    # --- machine state --------------------------------------------------------------------------

    def join(self, cells, concrete):
        """An expression for some bytes, low byte first, or None if no input reaches them."""
        if not any(cells):
            return None
        whole = cells[0] and cells[0][0]
        if whole is not None and whole.size() == 8 * len(cells) and all(
                c and c[0] is whole and c[1] == i for i, c in enumerate(cells)):
            return whole
        parts = [Extract(8 * c[1] + 7, 8 * c[1], c[0]) if c else BitVecVal(concrete >> 8 * i & 255, 8)
                 for i, c in enumerate(cells)]
        return simplify(Concat(*parts[::-1]) if len(parts) > 1 else parts[0])

    def register(self, reg, regs):
        e = self.join([self.registers.get(i) for i in lanes(reg)], part(regs[1 + number(reg)], reg))
        return BitVecVal(part(regs[1 + number(reg)], reg), 8 * RegisterExt.size(reg)) if e is None else e

    def forget(self, t, places):
        """An instruction no input reaches overwrites whatever it writes."""
        if self.registers:
            for i in t.writes:
                self.registers.pop(i, None)
        for bit in [b for b in self.flags if t.flags_written & b]:
            del self.flags[bit]
        for at, size, writes, *_ in places:
            for i in range(at, at + size) if writes else ():
                self.memory.pop(i, None)
                self.stored[i] = None                   # changed, to a value we did not see

    def concrete(self, at, size):
        cells = [self.stored[i] if i in self.stored else self.initial(i, 1) for i in range(at, at + size)]
        return None if None in cells else int.from_bytes(bytes(cells), "little")

    def store(self, at, e):
        for k in range(e.size() // 8):
            self.stored[at + k] = None
            self.memory[at + k] = (e, k)

    # --- the walk -------------------------------------------------------------------------------

    def walk(self):
        for step in range(self.steps):
            *regs, code = self.record(step)
            t = self.templates.get((regs[0], code))
            if t is None:
                t = self.templates[regs[0], code] = Template(Decoder(64, code, ip=regs[0]).decode())
            places = t.places(regs)
            if (self.registers and not t.reads.isdisjoint(self.registers)
                    or any(t.flags_read & b for b in self.flags)
                    or any(p[3] and any(i in self.memory for i in range(p[0], p[0] + p[1])) for p in places)):
                self.execute(step, regs, t, places)
                continue
            self.forget(t, places)
            ins = t.ins
            self.fetched.update(p[0] for p in places if p[3])
            if ins.mnemonic in (M.MOV, M.PUSH) and places and places[-1][2]:
                source = ins.op_register(ins.op_count - 1)      # remember simple stores
                if ins.op_kind(ins.op_count - 1) == OpKind.REGISTER and RegisterExt.is_gpr(source):
                    at, size = places[-1][:2]
                    value = part(regs[1 + number(source)], source)
                    self.stored.update({at + i: value >> 8 * i & 255 for i in range(size)})
        return self

    def branch(self, step, e, taken):
        """An input decides an address. Note it, then drop whatever that decision determines."""
        self.branches.append(Branch(step, e, taken, list(self.sources.values())))
        self.sources, fixed = {}, {}
        for i, (x, _) in list(self.registers.items()):
            if x.get_id() not in fixed:
                s = Solver()
                s.add(e == constant(taken, e), x != constant(self.evaluate(x), x))
                fixed[x.get_id()] = s.check() == unsat
            if fixed[x.get_id()]:
                del self.registers[i]

    def execute(self, step, regs, t, places):
        ins, op, after = t.ins, t.ins.mnemonic, self.record(step + 1)
        for *_, writes, _, m in places:
            for reg in filter(None, (m.base, m.index)):
                if not self.registers.keys().isdisjoint(lanes(RegisterExt.full_register(reg))):
                    e = self.register(RegisterExt.full_register(reg), regs)
                    if writes:                              # a store: assume the recorded place
                        self.assumptions.append((step, str(ins), e, regs[1 + number(reg)]))
                    else:
                        self.branch(step, e, regs[1 + number(reg)])

        def operand(i):
            kind = ins.op_kind(i)
            if kind == OpKind.REGISTER:
                return self.register(ins.op_register(i), regs)
            if kind != OpKind.MEMORY:
                size = RegisterExt.size(ins.op_register(0)) if ins.op_kind(0) == OpKind.REGISTER else places[0][1]
                return BitVecVal(ins.immediate(i), 8 * size)
            at, size = places[0][:2]
            cells = [self.memory.get(at + k) for k in range(size)]
            value = 0
            if not all(cells):
                if i == 1 and op in (M.MOV, M.MOVZX, M.MOVSX, M.MOVSXD):    # the next record has it
                    value = after[1 + number(ins.op_register(0))] & ((1 << 8 * size) - 1)
                else:
                    value = self.concrete(at, size)
                    if value is None:
                        raise NotImplementedError(f"step {step}: {ins}: unknown memory")
            e = self.join(cells, value)
            return BitVecVal(value, 8 * size) if e is None else e

        def result(e, reg=None):
            """Write the destination, after comparing a register with the recording."""
            e = simplify(e)
            if is_bv_value(e):
                self.forget(t, places)
            elif reg is None and ins.op_kind(0) == OpKind.MEMORY:
                self.store(places[0][0], e)
            else:
                reg = reg or ins.op_register(0)
                if self.evaluate(e) != part(after[1 + number(reg)], reg):
                    raise ValueError(f"step {step}: {ins}: the model disagrees with the recording")
                if RegisterExt.size(reg) == 4:              # a 32-bit write clears the upper half
                    for i in lanes(RegisterExt.full_register(reg)):
                        self.registers.pop(i, None)
                self.registers.update({i: (e, k) for k, i in enumerate(lanes(reg))})
            return e

        def set_flags(conditions, source=None, keep=0):
            for bit in FLAGS:
                if t.flags_written & bit and not keep & bit:
                    self.flags[bit] = conditions.get(bit), source, step

        if op == M.PUSHFQ:                                  # the flags become data
            value, terms = regs[17] & 0xFCFFFF, []
            for bit, (condition, source, origin) in self.flags.items():
                if condition is None:
                    condition = self.symbol(f"undefined{origin}_{bit}", 1, int(regs[17] & bit > 0)) == 1
                terms.append(If(condition, BitVecVal(bit, 64), BitVecVal(0, 64)))
                value &= ~bit
                if source:
                    self.sources[origin] = *source, len(self.names)
            self.store(places[-1][0], sum(terms, BitVecVal(value, 64)))
        elif op == M.PUSH:
            e = operand(0)
            self.forget(t, places) if is_bv_value(e) else self.store(places[-1][0], e)
        elif op == M.POP:
            slot = next(p for p in places if p[3])
            e = self.join([self.memory.get(slot[0] + k) for k in range(slot[1])], 0)
            if ins.op_kind(0) == OpKind.REGISTER and e is not None:
                result(e, ins.op_register(0))
            else:
                self.forget(t, places)
                if e is not None:
                    self.store(next(p for p in places if p[2])[0], e)
        elif op in (M.MOV, M.MOVZX, M.MOVSX, M.MOVSXD):
            e = operand(1)
            size = 8 * (RegisterExt.size(ins.op_register(0)) if ins.op_kind(0) == OpKind.REGISTER else places[0][1])
            if e.size() < size:
                e = (ZeroExt if op == M.MOVZX else SignExt)(size - e.size(), e)
            result(e)
        elif op in (M.ADD, M.SUB, M.CMP, M.AND, M.OR, M.XOR, M.TEST):
            a, b = operand(0), operand(1)
            if op == M.ADD:
                a, b = self.named(a, f"x{step}"), self.named(b, f"y{step}")
                kind, r, source = "add", a + b, ("compare", ~a, b)      # ~i + n is how it computes n - i
            elif op in (M.SUB, M.CMP):
                kind, r, source = "sub", a - b, ("compare", a, b)
            else:
                r = a | b if op == M.OR else a ^ b if op == M.XOR else a & b
                kind, source = "logic", ("test", simplify(r), constant(0, r))
            if op not in (M.CMP, M.TEST):
                r = result(r)
            if not is_bv_value(simplify(r)):
                set_flags(flags_of(kind, a, b, r), source)
        elif op == M.NOT:
            result(~operand(0))
        elif op in (M.NEG, M.INC, M.DEC):
            a = operand(0)
            one = constant(1, a)
            r = result(-a if op == M.NEG else a + one if op == M.INC else a - one)
            if op == M.NEG:
                set_flags(flags_of("sub", constant(0, a), a, r))
            else:
                set_flags(flags_of("add" if op == M.INC else "sub", a, one, r), keep=CF)
        elif op in (M.SHL, M.SHR, M.SAR, M.ROL, M.ROR) and is_bv_value(operand(1)):
            a = operand(0)
            count = operand(1).as_long() & (63 if a.size() == 64 else 31)
            n = constant(count, a)
            r = result(a << n if op == M.SHL else LShR(a, n) if op == M.SHR else a >> n if op == M.SAR
                       else (RotateLeft if op == M.ROL else RotateRight)(a, count % a.size()))
            if count and not is_bv_value(r):
                set_flags({ZF: r == 0, SF: r < 0} if op in (M.SHL, M.SHR, M.SAR) else {})
        elif op in (M.IMUL, M.MUL) and ins.op_count == 1 and operand(0).size() == 64:
            extend = SignExt if op == M.IMUL else ZeroExt
            product = extend(64, self.register(R.RAX, regs)) * extend(64, operand(0))
            self.forget(t, places)
            for reg, e in ((R.RAX, Extract(63, 0, product)), (R.RDX, Extract(127, 64, product))):
                result(e, reg)
            set_flags({})
        elif op == M.IMUL:
            result(operand(ins.op_count - 2) * operand(ins.op_count - 1))
            set_flags({})
        elif op == M.LEA:
            e = BitVecVal(ins.memory_displacement, 64)
            for reg, scale in ((ins.memory_base, 1), (ins.memory_index, ins.memory_index_scale)):
                e = e + self.register(reg, regs) * scale if reg else e
            result(Extract(8 * RegisterExt.size(ins.op_register(0)) - 1, 0, e))
        elif ins.flow_control == FlowControl.INDIRECT_BRANCH and ins.op_kind(0) == OpKind.REGISTER:
            self.branch(step, operand(0), after[0])
        elif ins.flow_control == FlowControl.RETURN:
            self.branch(step, self.join([self.memory.get(regs[5] + k) for k in range(8)], after[0]), after[0])
        elif ins.flow_control == FlowControl.CONDITIONAL_BRANCH and ins.condition_code:
            flag = lambda bit: self.flags[bit][0] if bit in self.flags else BoolVal(bool(regs[17] & bit))
            less = flag(SF) != flag(OF)                     # in pairs: jo jno, jb jae, je jne, ...
            pairs = (flag(OF), flag(CF), flag(ZF), Or(flag(CF), flag(ZF)), flag(SF), flag(PF), less, Or(flag(ZF), less))
            which = ins.condition_code - 1
            jump = Not(pairs[which // 2]) if which % 2 else pairs[which // 2]
            for _, source, origin in self.flags.values():
                if source:
                    self.sources[origin] = *source, len(self.names)
            self.branch(step, If(jump, BitVecVal(ins.near_branch_target, 64), BitVecVal(ins.next_ip, 64)), after[0])
        elif ins.flow_control == FlowControl.CONDITIONAL_BRANCH or any(p[2] for p in places):
            raise NotImplementedError(f"step {step}: {ins}")
        else:
            self.opaque += 1
            for r in {i // 8 for i in t.writes}:
                if r != 4 or not ins.stack_pointer_increment:       # rsp moves by a constant
                    v = self.symbol(f"opaque{step}_{NAMES[r]}", 64, after[1 + r])
                    self.registers.update({i: (v, i % 8) for i in t.writes if i // 8 == r})
            set_flags({})

    # --- reading the result ---------------------------------------------------------------------

    def condition(self, b):
        """(left, relation, right, other): the simplest relation z3 proves equivalent to the
        branch, and the address used when it does not hold. None if it always holds."""
        inputs = [("input", v, constant(0, v), 0) for v in self.variables(self.expand(b.value)).values()]
        inputs = inputs if len(inputs) == 1 else []
        kinds = {kind: [s for s in b.sources if s[0] == kind] for kind in ("compare", "test")}
        for group in (kinds["compare"], inputs, kinds["test"]):
            found = []
            for _, left, right, names in group:
                value = self.expand(b.value, names)         # in terms of the compared operands
                relations = {"==": left == right, "!=": left != right, "<": ULT(left, right),
                             "<=": ULE(left, right), ">": UGT(left, right), ">=": UGE(left, right),
                             "< (signed)": left < right, "<= (signed)": left <= right,
                             "> (signed)": left > right, ">= (signed)": left >= right}
                for text, relation in relations.items():
                    if self.evaluate(If(relation, BitVecVal(1, 1), BitVecVal(0, 1))):
                        s = Solver()
                        s.add((value == constant(b.taken, value)) != relation)
                        if s.check() == unsat:
                            s = Solver()
                            s.add(Not(relation))
                            other = None
                            if s.check() == sat:
                                other = s.model().eval(value, model_completion=True).as_long()
                            found.append((self.expand(left), text, self.expand(right), other))
                            break
            if found:
                return min(found, key=lambda f: len(show(self, f[0]) + show(self, f[2])))
        raise ValueError(f"step {b.step}: no simple relation")


def tidy(e):
    """~x is -x-1. Written that way, z3 can cancel the VM's double complements."""
    children = [tidy(c) for c in e.children()]
    if e.decl().kind() == Z3_OP_BNOT:
        return -children[0] - 1
    return e.decl()(*children) if children else e


def show(run, e):
    """Text for an expression: decimal, with multiples of one field and divisions recognized."""
    e = simplify(tidy(e))
    if is_bv_value(e):
        return str(e.as_long())
    names = list(run.variables(e))
    if len(names) == 1 and e.size() <= 64:                  # c0 + c1*field, or c0 | field ?
        v = Extract(e.size() - 1, 0, run.variables(e)[names[0]])
        c0, c1 = (run.evaluate(e, {names[0]: k}) for k in (0, 1))
        half = f" ({e.size()} bits)" if e.size() < 64 else ""
        scale = "" if c1 - c0 == 1 else f"{c1 - c0}*"
        for text, shape in (((f"{c0:#x} + " if c0 else "") + scale, constant(c0, e) + constant(c1 - c0, e) * v),
                            (f"{c0:#x} | ", constant(c0, e) | v)):
            s = Solver()
            s.add(e != shape)
            if s.check() == unsat:
                return text + names[0] + half
    try:
        return render(e)[1:-1]
    except ValueError:
        return " ".join(str(e).split())


def render(e):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiment"))
    from path_expr import render as project_render          # the project's own printer
    return project_render(e)


def image(path):
    """Memory before the run: the ELF's PT_LOAD segments, zero elsewhere."""
    data = open(path, "rb").read()
    table, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    headers = [struct.unpack_from("<IIQQQQ", data, table + i * size) for i in range(count)]
    segments = [(va, data[at:at + length]) for kind, _, at, va, _, length in headers if kind == 1]

    def read(at, size):
        for va, content in segments:
            if va <= at < va + len(content):
                return int.from_bytes(content[at - va:at - va + size], "little")
        return 0
    return read


if __name__ == "__main__":
    trace = open(sys.argv[1], "rb").read()
    if ":" in sys.argv[3]:
        address, file = sys.argv[3].split(":")
        fields = struct.iter_unpack("<Q", open(file, "rb").read())
        inputs = {int(address, 0) + 8 * i: (name, value) for i, (name, (value,)) in enumerate(zip(sys.argv[4:], fields))}
    else:
        first = RECORD.unpack_from(trace)
        pairs = [a.split("=") for a in sys.argv[3:]]
        inputs = {R.RAX + NAMES.index(r): (name, first[1 + NAMES.index(r)]) for r, name in pairs}
    run = Run(trace, inputs, image(sys.argv[2])).walk()
    for b in run.branches:
        left, relation, right, other = run.condition(b)
        used = {**run.variables(left), **run.variables(right)}
        assert not [n for n in used if n.startswith(("opaque", "undefined"))], (b.step, used)
        where = f"{b.taken:x} not {other:x}" if other else f"{b.taken:x} always    "
        print(f"{b.step:7d}  {where}   {show(run, left)} {relation} {show(run, right)}")
    print(f"{run.steps} steps, {len(run.branches)} branches")
    for step, text, e, at in run.assumptions:
        print(f"assumed: step {step} {text} writes at {at:#x}, which depends on {', '.join(run.variables(run.expand(e)))}")
