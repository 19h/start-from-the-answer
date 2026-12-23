# The scripts of the article

These are the programs that *Start from the answer* prints or takes its numbers from. They were written for the article. The tools that came before them are in [experiment/](../experiment/) and [fulfillment/](../fulfillment/).

Nothing here executes a protected program on your processor. Everything runs inside an emulator.

## Set up

From this directory, in bash or zsh, with Rust 1.95 or later and Python 3.13:

```sh
python3 -m venv /tmp/devirt && . /tmp/devirt/bin/activate
pip install iced-x86==1.22.0 z3-solver==5.5.0.0 unicorn==2.1.4
cargo build --release --locked --manifest-path ../experiment/Cargo.toml

E=$PWD/../experiment  L=$PWD/../fulfillment  T=$(mktemp -d)
H=$E/target/release/fib-trace

fib()   { "$H" "$E/${FIB:-ultra}" --start 0x400738 --stop 0x400765 --stub 0x4006c0 --reg rax=$1 \
              --reg rbx=$1 --reg rbp=$1 --reg rdi=0x4008fd --result rbx "${@:2}"; }
price() { "$H" "$L/$1" --start 0x400957 --stop 0x400ada --stub 0x400840 --reg rdi=0x400d9c \
              --load "0x4022c0:$L/orders/mixed.bin" --result 0x4022b0:8 "${@:2}"; }

for n in 0 1 2 5 10 11 20 93; do fib $n --trace $T/$n.trace; done
price checkout.raw --trace $T/mixed.trace
price payload/checkout.snapshot.elf --trace $T/packed.trace
```

The release build takes about a minute and a half and 0.7 GB in `experiment/target`. The recordings take about 680 MB in `$T`. Delete them when you are done.

The harness takes the time for `rdtsc` from the host. Two recordings with `n` = 0 can therefore differ in 10 records, and two of the packed build differ in about 260. All of these follow an `rdtsc`, and none of them changes an address. The other recordings contain no `rdtsc` and are the same everywhere.

`conditions.py` needs names for the 65 fields of an order, in the order of the C++ struct. Four lines are enough for the mixed order:

```sh
FIELDS="count member express remote credit $(for i in 1 2 3 4; do echo price$i requested$i stock$i grams$i eligible$i; done)"
```

In zsh, write `$=FIELDS` instead of `$FIELDS` below.

## Which command produces what

Times are from an Apple M4 Max.

| Section | What | Command |
|---|---|---|
| Introduction | the instructions that produce the 1 | `python anatomy.py $T/1.trace rbx 16593 16619` |
| 1 | one handler, every instruction marked | `python anatomy.py $T/10.trace rbx 211488 211524` |
| 1 | properties of the run, and jumps that never change direction | `python census.py $T/{10,0,1,2,5,11,20}.trace` |
| 4 | an intervention | `fib 10 --bump 211493:rcx` |
| 4 | RAX and Unicorn, timed | `time (fib 93)`, the same with `--trace FILE`, and [uc_trace.c](uc_trace.c), see below |
| 4 | a second opinion | `python second_opinion.py $T/10.trace $E/ultra rbx 0x4006c0=c3` (5 s) |
| | | `python second_opinion.py $T/mixed.trace $L/checkout.raw 0x4022b0:8 0x400840=c3 0x4022c0:$L/orders/mixed.bin` (9 s) |
| | | `python second_opinion.py $T/packed.trace $L/payload/checkout.snapshot.elf 0x4022b0:8 0x400840=c3` (9 s) |
| 4 | every disagreement classified | `python undefined.py` with the same arguments, but without the sink (`rbx` or `0x4022b0:8`) |
| 5 | where two runs part | `python branch.py $T/10.trace $T/11.trace 235478` |
| 6 | the slices | `python mini_slice.py $T/10.trace rbx`, `python mini_slice.py $T/mixed.trace 0x4022b0:8` |
| 6 | value, addresses, control, junk | `python junk.py $T/10.trace rbx`, and the same for the two pricing recordings with `0x4022b0:8` |
| 7 | the last 607 steps of the slice, by kind | `awk 'NR > 1 && $1 >= 21726 && $3 != "boundary" {n[$3]++} END {for (k in n) print n[k], k}' $E/10.value.tsv` |
| 7 | the lifted additions | `python mini_lift.py $T/10.trace rbx 21726` |
| 7 | the five interventions | `fib 10 --bump` with `22343:rcx`, `21727:rcx`, `31117:rcx`, `211493:rcx` and `234040:rcx` |
| 8 | the decision, two runs side by side | `python branch.py $T/10.trace $T/11.trace 235478` |
| 8, 9, 10, 12, 15, 16 | all the short z3 fragments | `python snippets.py` |
| 9 | a constant on its way from the bytecode to the shift | `python anatomy.py $T/mixed.trace 0x4022b0:8 98104 98233` (5 s). The article shows the nine lines that handle `cl` |
| 9 | what the constants cost | `python constants.py $T/mixed.trace 0x4022b0:8 95265:rcx 98232:cl 336077:rax 338470:rax 354000:rcx` (8 s) |
| 10 | the moment the VM branches | `python anatomy.py $T/mixed.trace 0x4022b0:8 378278 378303` (5 s) |
| 10 | the branches of a run | `python conditions.py $T/10.trace $E/ultra rax=n rbx=n rbp=n` (3 s) |
| | | `python conditions.py $T/mixed.trace $L/checkout.raw 0x4022c0:$L/orders/mixed.bin $FIELDS` (11 s) |
| | | `python conditions.py $T/packed.trace $L/payload/checkout.snapshot.elf 0x4022c0:$L/orders/mixed.bin $FIELDS` |
| 10 | the same list from the unprotected program | [see below](#the-two-lists-of-section-10) |
| 10 | conditions from the gates | `python decisions.py` |
| 10 | orders written by z3, and the exploration | `mkdir $T/work; python explore.py $H $L $T/work` (42 s) |
| 10 | is the exploration complete, and the decoy | `python completeness.py $H $L $T/work` (47 s) |
| 10 | the recovered routine against the protected program | `python recovered.py $H $L $T/work` (8 s) |
| 11 | memory that nobody loaded | `python unloaded.py $T/packed.trace $L/payload/checkout.snapshot.elf`, and the same with `0xc6b000:0xc9e000` at the end to treat the heap as missing (2 s) |
| 11 | a Windows program for the harness | `python pe2elf.py PROGRAM.exe OUT.elf` |
| 12 | the table-driven toy | `python toy_engine.py $H toy.o`, see below |
| 13 | in one piece, by cut points, and a proof that must fail | `python cutpoints.py whole 4`, `python cutpoints.py cuts 80`, `python cutpoints.py cuts 80 bug` |
| 13 | without the partial sums | `python cutpoints.py cuts 16 total` (about 100 s), and the same without `total` (0.2 s) |
| 15 | inputs that the slice did not reach | `python frontier.py $T/10.trace $E/ultra rbx rax rbx rbp` |
| 15 | what the slice was made from | `python frontier.py $T/mixed.trace $L/checkout.raw 0x4022b0:8` (8 s) |
| 15 | mixed Boolean-arithmetic | `python mba.py` (30 s, all of it z3 giving up) |
| 18 | instruction counts before protection | `FIB=fibonacci fib 10 --stub 0x4006e0`, `price checkout --stub 0x400800` |

`explore.py`, `completeness.py` and `recovered.py` start eight processes. The scripts read whole recordings into memory.

What these commands printed here is in [results/](results/), one file for each command, so you can compare, or look without running anything.

### The two lists of section 10

The unprotected builds run in the harness as well. They call one more function that has to be stubbed, `VMProtectBeginUltra`, which the protector replaces by its jump into the VM.

```sh
price checkout --stub 0x400800 --trace $T/plain.trace
ORDER=0x4022c0:$L/orders/mixed.bin
python conditions.py $T/plain.trace $L/checkout     $ORDER $FIELDS | sed '$d' | cut -c30- > $T/unprotected.txt
python conditions.py $T/mixed.trace $L/checkout.raw $ORDER $FIELDS | sed '$d' | cut -c30- > $T/protected.txt
diff $T/unprotected.txt $T/protected.txt
```

`sed` drops the last line, which counts the steps, and `cut` drops step numbers and addresses.

### From the tools that came before

The recovered loop in section 7 comes from [slice.py](../experiment/slice.py) with `--symbolic`. These parts of sections 9 to 11 come from `make replay-check` and `make snapshot-check` in [fulfillment/](../fulfillment/README.md): the seven outputs with their slices and the 40 operations, the twelve orders with new numbers, the 39 credit probes, and the comparison of the two builds. Compact copies of the results are in [fulfillment/results/](../fulfillment/results/), [fulfillment/payload/results/](../fulfillment/payload/results/) and [experiment/](../experiment/).

### Not reproducible from here

- The measurements on the table-driven engine, in the introduction and in sections 4, 5, 12, 13, 16 and 18. It belongs to somebody else's program, and its files are not published.
- The native runs that the article compares with. They need x86-64 Linux.

A second capture of the packed program (section 11) is possible on other machines too, but it needs the files of an x86-64 Linux system. See [the captured build](../fulfillment/payload/README.md#capture-it-again). The image that is included is ready to use.

## Programs to compile

**The complete tracer** of section 4 is a crate of its own, [mini/](mini/src/main.rs). The harness's lock file keeps it on the versions that were tested:

```sh
cp ../experiment/Cargo.lock mini/
cargo run --release --manifest-path mini/Cargo.toml -- $E/ultra 10 $T/mini.trace
cmp $T/mini.trace $T/10.trace
```

**The toy**, [toy.c](toy.c), is compiled for x86-64 on any machine with clang, and runs in RAX. Vectorizing and unrolling are switched off so that the machine code looks like the source:

```sh
clang --target=x86_64-unknown-linux-gnu -O1 -ffreestanding -fno-vectorize -fno-unroll-loops -c toy.c -o toy.o
```

**The same tracer on Unicorn.** The Python package brings the header and the library:

```sh
U=$(python -c 'import os, unicorn; print(os.path.dirname(unicorn.__file__))')
cc -O2 uc_trace.c -o uc_trace -I$U/include -L$U/lib -lunicorn -Wl,-rpath,$U/lib
time ./uc_trace $E/ultra 93 regs
```

## How they fit together

[mini_slice.py](mini_slice.py) is the slicer that the article prints. Most of the others import its record format and its table of what an instruction reads and writes. [junk.py](junk.py) adds address and jump dependences, [conditions.py](conditions.py) goes forward instead of backward, and [explore.py](explore.py) and [completeness.py](completeness.py) drive the harness with what `conditions.py` finds. [recovered.py](recovered.py) has the result, a readable routine, and compares it with the protected program.

`explore.py`, `completeness.py` and `recovered.py` are written for the pricing program, `toy_engine.py` for the toy, and `decisions.py` and `snippets.py` repeat expressions that the recordings showed. The others get everything about the program from their arguments. `conditions.py` knows the instructions that these recordings needed, about thirty. The result of any other instruction gets a name of its own, and the script refuses to print a condition that contains such a name.
