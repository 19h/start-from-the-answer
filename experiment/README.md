# The harness, the slicer and the Fibonacci program

| File | What it does |
|---|---|
| [src/main.rs](src/main.rs) | `fib-trace`, the harness: runs a region of an ELF file in RAX and records every step |
| [slice.py](slice.py) | walks backward through a recording from a register or a memory range |
| [symbolic.py](symbolic.py) | turns a slice into an expression, and recognizes a repeated update |
| [path_expr.py](path_expr.py) | expressions of named input fields, used by the [order-pricing program](../fulfillment/README.md) |
| [concolic.py](concolic.py) | lifts a whole recording forward, with the inputs as symbols and the path as constraints |
| [inspect_trace.py](inspect_trace.py) | the record format, shared by all of them |
| [verify.py](verify.py) | the checks that are specific to this program |
| [checkout_capture.rs](src/bin/checkout_capture.rs), [checkout_replay.rs](src/bin/checkout_replay.rs) | capture and check of the [packed order-pricing program](../fulfillment/payload/README.md) |
| `ultra` | the protected Fibonacci program, from [this source](../fibonacci-hello/main.cpp) |
| `fibonacci` | the same program before protection |
| `factorial`, [factorial.s](factorial.s) | a small unprotected program, to show that nothing here is about VMs or about Fibonacci |

The harness and the slicer contain no address and no expected result of the Fibonacci program. The [fib](fib) wrapper supplies its calling convention and boundaries.

## Set up

From this directory, with Rust 1.95 or later and Python 3.13:

```sh
cargo build --locked
python3 -m venv .venv
.venv/bin/pip install iced-x86==1.22.0 z3-solver==5.5.0.0
```

RAX is built from [../rax](../rax). The first build takes a few minutes, and 2 GB in `target/`.

## Recover an expression

```sh
./fib 10 --trace 10.trace
.venv/bin/python slice.py 10.trace --sink rbx --symbolic
```

[The resulting report](10.value.expr.txt) reconstructs the observed output as `34*x0 + 55*y0` modulo 2^64. Here `x0` and `y0` are the first two arithmetic operands, two different 64-bit values that are read from the VM's stack. Their recorded values were 0 and 1. The recovered update is

```text
x, y = x0, y0
repeat 9 times:
    t = u64(x + y)
    x, y = y, t
return t
```

Nine sums feed the observed result. The tenth sum is dead for this query. Incrementing each seed separately, after it has been loaded into `rcx`, tests the two coefficients. These two commands return 89 and 110:

```sh
./fib 10 --bump 22343:rcx
./fib 10 --bump 21727:rcx
```

[symbolic.py](symbolic.py) runs forward through the retained steps, tracks overlapping bytes and uses z3 bit-vectors. It supports integer copies, extensions, simple pushes and pops, addition, subtraction, two-operand multiplication, `lea`, shifts, bitwise operations, increments, decrements and negation. It starts after the last unsupported instruction in the slice, and prefers a full-width load before binary arithmetic when it skips setup code. `--from-step K` overrides that. The report lists each symbol at its first read. Memory bytes that have not been seen before are inferred from the observed result of the load. The observed registers check the reconstructed expressions with those bindings. An unresolved read or a mismatch fails the query.

The loop recognizer tries copies, the previous arithmetic result and unit changes of a counter for each next operand. It requires at least three visits and checks the proposed update against each lifted result. The repeat count belongs to the recorded path. The pass does not infer a general stopping condition, and it does not prove that the VM's setup, memory addresses or branches stay the same under other inputs. For another example see the [factorial expression](fact5.value.expr.txt).

[concolic.py](concolic.py) is a separate lifter that needs no slice. It executes the recorded path over an initial memory image, keeps input-dependent load addresses as lookups, merges short input-dependent branches into if-then-else values, and records every other input-dependent control value as a path constraint. It was written for the table-driven engine of sections 12 and 13 of the article, which is not published here, and it does not implement the instruction set of the Fibonacci recording. `verify.py` runs it on the factorial recording.

## The harness

`target/debug/fib-trace --help` lists all options. The ones used most:

| Option | Effect |
|---|---|
| `--start`, `--stop` | the boundary addresses. The state at the stop is the last record |
| `--reg rax=10`, `--load ADDRESS:FILE` | the initial state |
| `--stub ADDRESS` | puts a `ret` there |
| `--result rbx`, `--result 0x402000:8` | prints a register, or up to eight little-endian bytes of memory |
| `--trace FILE` | writes one record of 159 bytes per step |
| `--dump ADDRESS:LENGTH:FILE` | saves memory at the end |
| `--bump STEP:REGISTER` | adds one to a register before that step |
| `--limit N` | gives up with the error `step limit` if the stop address is not reached within N steps. No result and no dump is written then, only the recording up to that point. There is no limit by default |
| `--probe pc:spec,… --probes FILE` | without a trace: each time `pc` is reached, appends the step, the registers and the memory ranges named by `base/length`, where the base is a register or an address. A spec that starts with `@` is read when the call entered at `pc` returns |

It copies the PT_LOAD segments of fixed-address x86-64 files (ET_EXEC) into flat guest memory, five gigabytes that start at address zero, and `rsp` starts at `0xf00000`. The host commits only the pages that are touched. Memory that was never loaded reads as zero, and there are no page permissions. There is no dynamic linker, no system call handling and no process setup. Use only completed traces.

## Analyze a different computation

The [factorial program](factorial.s) is included as a binary. On x86-64 Linux you can build it yourself with `cc -nostdlib -no-pie -Wl,--build-id=none factorial.s -o factorial`. Check the symbols with `nm factorial` if your linker uses different addresses.

```sh
for n in 5 6; do
  target/debug/fib-trace factorial --start 0x401000 --stop 0x40101c \
    --reg rdi="$n" --result 0x402000:8 --trace "fact$n.trace" || exit 1
done
.venv/bin/python slice.py fact5.trace --sink 0x402000:8 --symbolic
.venv/bin/python slice.py fact5.trace --compare fact6.trace
.venv/bin/python concolic.py fact5.trace --image factorial --sym rdi:8=n --sink rax --eval n=5 --eval n=6
```

The first slice finds five linked multiplications and omits the unused addition to `r8`. The second follows the flags that `jne` reads. `--compare` slices the first address at which two aligned recordings differ. It handles indirect jumps and calls through a register, conditional branches, and 64-bit near returns with a shared stack slot. It does not align the paths after the divergence.

The slicer's `--sink` accepts a general-purpose register, including its parts, or `address:bytes`. Use `--step` to observe the state before some other instruction, and `-o` to keep several queries apart.

The table `NAME.value.tsv` lists the retained steps with their consumers. `inputs.tsv` lists the live bytes at the entry and flag indices (iced-x86 masks). `ops.tsv` follows producers across `mov`, `push` and `pop`. Starting from the boundary, the summary counts connected executions of the same instruction at the same address. It shows up to eight final producers and the last twelve values per chain. This is a heuristic, and it can miss alternating operations or a recurrence behind a final transformation. The full graph remains available for inspection. Memory values are not in the recording itself.

## Results for the virtualized Fibonacci

Start with [the ten observed sums](recurrence.tsv). For input 10 the VM executes 253,841 instructions. A backward slice from `rbx` retains 4,180 of them (1.65%). Including the dependencies of effective addresses retains 106,568 (41.98%). The article counts 94,832 (37.36%) here, because its script follows only the half of a `push` or `pop` that was needed, the value or the new `rsp`, while slice.py follows both. These are dynamic counts and include repeated visits to the same address.

At `0x68e587` and `0x68e58c` the VM reads two 64-bit operands through `rbp` and `rbp+8`. At `0x68e598` it adds `r11` to `rcx`. At `0x68e59d` it writes the sum to `[rbp+8]`. The sequence repeats every 22,547 instructions. On the ninth visit, the two slots at `0xeffff0` and `0xeffff8` hold 21 and 34. The sum, 55, passes through several other stack slots and is finally popped into `rbx` at `0x6f9032`. The tenth visit computes 89, which the caller never uses. This matches the source: `(a, b) = (b, a + b)`, and then `return a`.

Read [the value slice](10.value.tsv) backward from its last row. Each step is a zero-based instruction number. The consumers column points forward to the steps that use the definition. The last row is the boundary, before execution. Memory accesses give address and width in bytes. Post values show the containing register after the write. `--addresses` writes the larger slice, which includes how addresses were formed, to `10.address.tsv`.

The input also controls which iteration supplies the result. Inputs 10 and 11 first differ in the instruction address at step 245788. At step 245787, the indirect jump at `0x680d81` uses `r10` to select `0x67619d` or `0x635def`. `--compare` writes separate backward slices from that target to `10.dispatch.tsv` and `11.dispatch.tsv`. At step 235478, the 32-bit addition at `0x6922b0` produces `0xffffffff` or zero as `edx` changes from 10 to 11.

### Causal checks

`./fib 10 --bump 211493:rcx` increments `rcx` before step 211493, just after step 211492. All four runs start with n = 10.

| Step | Change | Result | Steps executed |
|---:|---|---:|---:|
| 31116 | increment the first sum | 89 | 253841 |
| 211492 | increment the ninth sum | 56 | 253841 |
| 234039 | increment the tenth sum | 55 | 253841 |
| 235478 | increment `edx` before the arithmetic of the loop decision | 89 | 276388 |

## Scope

`fibonacci` was compiled from [main.cpp](../fibonacci-hello/main.cpp) with `g++ -O2 -std=c++11 -no-pie -Wl,-z,noseparate-code` against VMProtect's SDK. VMProtect's loader needs the last two options, and the harness needs `-no-pie` as well.

`ultra` was made from a copy of `fibonacci` with VMProtect's command-line compiler, `vmprotect_con fibonacci ultra -pf project.vmp`, and [this project file](project.vmp). Its SHA-256 is `2f17e15e2833b8e8631f32d219e9e3a0ae6a0e531556f60dd2733d3c2bc2acc4`. Use this file, because another build has other addresses. It crashes when it is started as a program. Only its marked region is used here.

The harness supplies a synthetic stack, and the register state at `0x400738` on the path with an explicit argument. It models `VMProtectEnd` at `0x4006c0` with a `ret`, and stops at `0x400765`. In the original program the caller then moves `rbx` into `rcx` for printing. Startup, library calls and printing are outside the replay.

The slicer combines the operand metadata of iced-x86 with RAX's registers and code bytes before each instruction. It tracks overlapping register and memory bytes and flag masks. It approximates dependencies within an instruction, including conditional and multi-output writes. The value mode treats concrete addresses as given, and uses only the explicit register operands of instructions that access memory. Implicit inputs and conditional effects can be missed or counted too often. The comparison mode examines one observed decision. These graphs do not establish all control dependencies, minimality, or behavior on every possible path.

## The full check

```sh
for n in 0 1 2 5 10 11 20 93; do
  ./fib "$n" --trace "$n.trace" && .venv/bin/python slice.py "$n.trace" --sink rbx --symbolic || exit 1
done
.venv/bin/python slice.py 10.trace --sink rbx --addresses
.venv/bin/python slice.py 10.trace --compare 11.trace
.venv/bin/python slice.py 11.trace --compare 10.trace
.venv/bin/python verify.py
```

The recordings use about 545 MB together. `verify.py` compares the results with the native program, so it needs x86-64 Linux, a C compiler, and VMProtect's SDK library, which `fibonacci` is linked against. Put the directory with `libVMProtectSDK64.so` on `LD_LIBRARY_PATH`. The script also builds `factorial` again, so `git status` may list that file afterwards. Everything before the last line runs on any machine that can build the harness.
