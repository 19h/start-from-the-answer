"""Dynamic backward slice of an observed x86-64 register, memory range or branch."""

import argparse
from pathlib import Path
from collections import defaultdict
from iced_x86 import FlowControl, Mnemonic

from iced_x86 import (
    CodeSize,
    Decoder,
    InstructionInfoFactory,
    MemorySizeExt,
    OpKind,
)
from iced_x86 import OpAccess as A
from iced_x86 import Register as R
from iced_x86 import RegisterExt as Reg

from inspect_trace import record, label, lanes, index, names

factory = InstructionInfoFactory()


def bits(mask):
    return {128 + b for b in range(mask.bit_length()) if mask >> b & 1}


def load(path):
    data = Path(path).read_bytes()
    if not data or len(data) % record.size:
        raise ValueError(f"empty or incomplete trace: {path}")
    return data


def branch(data, other):
    for offset in range(0, min(len(data), len(other)), record.size):
        if data[offset : offset + 8] != other[offset : offset + 8]:
            break
    else:
        raise ValueError("no divergent PC in shared prefix")
    if not offset:
        raise ValueError("different starts")
    r = record.unpack_from(data, offset - record.size)
    ins = Decoder(64, r[-1], ip=r[0]).decode()
    if r[-1] != record.unpack_from(other, offset - record.size)[-1]:
        raise ValueError("different code at divergence")
    seeds = bits(ins.rflags_read)
    if ins.flow_control == FlowControl.CONDITIONAL_BRANCH:
        for u in factory.info(ins).used_registers():
            if Reg.is_gpr(u.register):
                seeds.update(lanes(u.register))
    elif (
        ins.flow_control in (FlowControl.INDIRECT_BRANCH, FlowControl.INDIRECT_CALL)
        and ins.op0_kind == OpKind.REGISTER
    ):
        seeds.update(lanes(ins.op0_register))
    elif ins.mnemonic == Mnemonic.RET and ins.stack_pointer_increment >= 8:
        # A near 64-bit return consumes its target from pre-instruction [RSP].
        sp = r[5]
        if sp + 8 > 1 << 40 or record.unpack_from(other, offset - record.size)[5] != sp:
            raise ValueError("unmatched return slots")
        seeds.update(range(256 + sp, 256 + sp + 8))
    else:
        raise ValueError(f"unsupported divergent transfer: {ins}")
    dest, alt = [record.unpack_from(buf, offset)[0] for buf in (data, other)]
    return offset // record.size - 1, seeds, f"{ins} -> {dest:#x} vs {alt:#x}"


def sink(spec, end):
    if ":" in spec:
        base, size = [int(v, 0) for v in spec.split(":")]
        if base < 0 or not 1 <= size <= 4096 or base + size > 1 << 40:
            raise ValueError("invalid guest memory range")
        return range(256 + base, 256 + base + size), spec
    reg = getattr(R, spec.upper(), R.NONE)
    if not Reg.is_gpr(reg):
        raise ValueError(f"expected a GPR or address:size, got {spec}")
    loc = lanes(reg)
    value = (end[index(reg) + 1] >> (8 * (loc.start % 8))) % (1 << (8 * len(loc)))
    return loc, f"{spec}={value:#x}"


def summarize(log, last, path):
    """Propagate producers through copies and report the operations feeding the sink."""
    parents = defaultdict(set)
    ops = {}
    with path.open("w") as f:
        print("step", "pc", "instruction", "post", "producers", sep="\t", file=f)
        for k, pc, ins, _, post, uses in reversed(log):
            inputs = parents.pop(k, set())
            if ins.split()[0] in ("mov", "push", "pop") and inputs:
                sources = inputs
            else:
                ops[k] = (pc, ins, post, inputs)
                print(
                    k,
                    pc,
                    ins,
                    post,
                    ",".join(map(str, sorted(inputs))),
                    sep="\t",
                    file=f,
                )
                sources = {k}
            for u in uses.split(","):
                parents[int(u)].update(sources)
        roots = parents[last]
        print(
            last,
            "",
            "boundary",
            "",
            ",".join(map(str, sorted(roots))),
            sep="\t",
            file=f,
        )
    # A same-site chain is evidence of a recurrence, not proof of loop semantics.
    for root in sorted(roots)[:8]:
        pc, ins, post, _ = ops[root]
        chain = set()
        todo = [root]
        while todo:
            k = todo.pop()
            if k in chain or ops[k][:2] != (pc, ins):
                continue
            chain.add(k)
            todo.extend(ops[k][3])
        print(f"step {root} at 0x{pc}: {ins} {post} | {len(chain)} linked execution(s)")
        if len(chain) > 1:
            print("  ", " -> ".join(ops[k][2] or str(k) for k in sorted(chain)[-12:]))


def deps(
    path,
    target,
    output,
    pointers=False,
    compare=None,
    step=None,
    symbolic=False,
    start=None,
):
    data = load(path)
    last = len(data) // record.size - 1
    if compare:
        last, seeds, description = branch(data, load(compare))
    else:
        if step is not None:
            if not 0 <= step <= last:
                raise ValueError("step outside trace")
            last = step
        seeds, description = sink(target, record.unpack_from(data, last * record.size))
    end = record.unpack_from(data, last * record.size)
    live = {x: {last} for x in seeds}
    log = []
    after = end
    for k in range(last - 1, -1, -1):
        r = record.unpack_from(data, k * record.size)
        ins = Decoder(64, r[-1], ip=r[0]).decode()
        info = factory.info(ins)
        writes = bits(ins.rflags_modified)
        reads = bits(ins.rflags_read)
        mem = info.used_memory()

        details = []
        for m in mem:

            def val(reg):
                if reg == R.NONE:
                    return 0

                return r[index(reg) + 1]

            assert m.segment not in (R.FS, R.GS)
            p = (m.displacement + val(m.base) + m.scale * val(m.index)) % (
                1 << (32 if m.address_size == CodeSize.CODE32 else 64)
            )
            size = MemorySizeExt.size(m.memory_size)
            assert size and p + size <= 1 << 40, (k, ins, p)
            loc = range(256 + p, 256 + p + size)
            if m.access in (A.READ, A.READ_WRITE, A.COND_READ, A.READ_COND_WRITE):
                reads.update(loc)
            if m.access in (A.WRITE, A.READ_WRITE, A.COND_WRITE, A.READ_COND_WRITE):
                writes.update(loc)
            details.append(f"{p:#x}/{size}")
        for u in info.used_registers():
            if not (Reg.is_gpr(u.register) or Reg.is_xmm(u.register)):
                continue
            if u.access in (A.WRITE, A.READ_WRITE, A.COND_WRITE, A.READ_COND_WRITE):
                writes.update(lanes(u.register))
            if u.access in (
                A.READ,
                A.READ_WRITE,
                A.COND_READ,
                A.READ_COND_WRITE,
                A.COND_WRITE,
            ):
                if (
                    not mem
                    or pointers
                    or all(u.register not in (m.base, m.index) for m in mem)
                ):
                    reads.update(lanes(u.register))
        hit = {x for x in writes if x in live}
        if hit:
            # Separate explicit payload operands from implicit address registers.
            if mem and not pointers:
                for j in range(ins.op_count):
                    if ins.op_kind(j) == OpKind.REGISTER and info.op_access(j) in (
                        A.READ,
                        A.READ_WRITE,
                        A.READ_COND_WRITE,
                        A.COND_READ,
                    ):
                        reg = ins.op_register(j)
                        if Reg.is_gpr(reg) or Reg.is_xmm(reg):
                            reads.update(lanes(reg))
                if hit.intersection(lanes(R.RSP)) and ins.stack_pointer_increment:
                    reads.update(lanes(R.RSP))
            uses = set()
            for x in hit:
                uses.update(live.pop(x))
            for x in reads:
                live.setdefault(x, set()).add(k)
            regs = sorted({x // 8 for x in hit if x < 128})
            vals = " ".join(f"{names[j]}={after[j + 1]:#x}" for j in regs)
            if any(128 <= x < 160 for x in hit):
                vals = (vals + f" rflags={after[17]:#x}").strip()
            log.append(
                (
                    k,
                    f"{r[0]:x}",
                    str(ins),
                    ",".join(details),
                    vals,
                    ",".join(map(str, sorted(uses))),
                )
            )
        after = r
        if not live:
            break
    print(f"{description} at step {last}: {len(log)} retained")
    with output.with_suffix(".inputs.tsv").open("w") as f:
        print("location", "byte", "consumers", sep="\t", file=f)
        for x in sorted(live):
            print(
                label(x),
                x % 8 if x < 128 else "",
                ",".join(map(str, sorted(live[x]))),
                sep="\t",
                file=f,
            )
    with output.open("w") as f:
        print(
            "step",
            "pc",
            "instruction",
            "memory/bytes",
            "post",
            "consumers",
            sep="\t",
            file=f,
        )
        for row in reversed(log):
            print(*row, sep="\t", file=f)
        print(
            last,
            hex(end[0]),
            "boundary",
            "",
            description,
            "",
            sep="\t",
            file=f,
        )

    if symbolic:
        from symbolic import recover

        recover(data, log, last, seeds, output.with_suffix(".expr.txt"), start)
    if not pointers:
        summarize(log, last, output.with_suffix(".ops.tsv"))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trace", type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--sink", default="rax", help="GPR or guest address:byte-count")
    group.add_argument(
        "--compare", type=Path, help="slice first differing branch target or condition"
    )
    cli.add_argument(
        "--step", type=int, help="observe state before this step (default: final)"
    )
    cli.add_argument("--addresses", action="store_true")
    cli.add_argument("-o", type=Path)
    cli.add_argument(
        "--symbolic",
        action="store_true",
        help="lift the supported arithmetic suffix to bit-vector expressions",
    )
    cli.add_argument("--from-step", type=int, help="explicit symbolic cut point")
    args = cli.parse_args()
    if args.from_step is not None and not args.symbolic:
        cli.error("--from-step requires --symbolic")
    if args.symbolic and (args.compare or args.addresses):
        cli.error("--symbolic requires a value slice")
    if args.compare and args.step is not None:
        cli.error("--compare chooses its own step")
    mode = "dispatch" if args.compare else ("address" if args.addresses else "value")
    output = args.o or args.trace.with_suffix(f".{mode}.tsv")
    if output.resolve() in {
        file.resolve() for file in (args.trace, args.compare) if file
    }:
        cli.error("output overlaps input")
    deps(
        args.trace,
        args.sink,
        output,
        args.addresses,
        args.compare,
        args.step,
        args.symbolic,
        args.from_step,
    )
