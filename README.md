# Start from the answer

This repository belongs to the article *Start from the answer* on [stack.int.mov](https://stack.int.mov). It has the programs, the recorded results and the source code behind it, and everything you need to repeat them.

The article is about getting a formula back out of a virtualized program without taking the virtual machine apart. Record one run in an emulator. Point at a value that the program computed. Walk backward through the recording to the instructions that made it, turn those into an expression, and test the expression against the program.

## What is here

| Directory | |
|---|---|
| [examples/](examples/) | The scripts that the article prints or quotes, from an 83-line slicer to a complete tracer. Its [README](examples/README.md) lists the commands, section by section. **Start here** if you come from the article. |
| [experiment/](experiment/) | The harness that runs protected code in RAX and records it, the slicer and lifters that came before the article, and the protected Fibonacci program. |
| [fulfillment/](fulfillment/) | The order-pricing program: source, a protected build, a protected and packed build, the packed build's [captured image](fulfillment/payload/), and the recovered formulas. |
| [fibonacci-hello/](fibonacci-hello/) | The source of the Fibonacci program. |
| [figures/](figures/) | The figures of the article, their data, and the script that draws them from the recordings. |
| [rax/](rax/), [linux-loader/](linux-loader/) | The emulator, at the exact version that was used, and one of its dependencies. See [VENDORED.md](VENDORED.md). |

The literature is in [REFERENCES.md](REFERENCES.md), and as BibTeX in [references.bib](references.bib).

## Try it

You need Rust 1.95 or later and Python 3.13. The commands below run nothing protected on your processor. Everything happens inside the emulator, so an Apple Silicon Mac will do. Two things in [fulfillment/](fulfillment/README.md#run-it) do start the packed program itself, on x86-64 Linux: `make verify`, and the GDB script that made the native reference.

```sh
cd experiment
cargo build --locked
python3 -m venv .venv
.venv/bin/pip install iced-x86==1.22.0 z3-solver==5.5.0.0

./fib 10 --trace 10.trace
.venv/bin/python slice.py 10.trace --sink rbx --symbolic
cat 10.value.expr.txt
```

The second-to-last command goes through a recording of 253,841 instructions and finds this in it:

```text
x, y = x0, y0
repeat 9 times:
    t = u64(x + y)
    x, y = y, t
return t
```

`10.value.expr.txt` is also a file in this repository. If `git status` stays quiet afterwards, you have the same result.

## What is not here

- **The table-driven engine** of sections 12 and 13. It is part of somebody else's program. The article describes what we learned from it, and this repository has a [toy with the same property](examples/toy_engine.py) instead.
- **The recordings.** They are large, up to 340 MB each, and take a second to make.
- **VMProtect.** You do not need it, unless you want to build and protect the two programs yourself, or to run the two checks that also start the unprotected programs (`make verify` and `verify.py`). Those load VMProtect's SDK library.

## The programs

Both protected programs are our own, written for these experiments and protected with VMProtect. The addresses, step counts and formulas in the article belong to exactly these files:

| File | SHA-256 |
|---|---|
| `experiment/ultra` | `2f17e15e2833b8e8631f32d219e9e3a0ae6a0e531556f60dd2733d3c2bc2acc4` |
| `fulfillment/checkout.raw` | `bd7e5f598687d805cf0817baae60c2d62e1084a34ea245596dbc2e9780516a93` |
| `fulfillment/checkout.protected` | `c844d46ed7d177a4e62316242b9f0edc42e0c57c420dabafaee41330e7be40fc` |
| `fulfillment/payload/checkout.snapshot.elf` | `be44fc7310f777b462d7cae9a05e869a67c3b3f158b4bd445f93ea5e30ba874e` |

## What was run where

The original recordings and their analysis were made on x86-64 Linux, where the native programs were also run for comparison. For the article, everything in [examples/](examples/) was run on an Apple Silicon Mac, from this repository's own copy of RAX. The recordings are the same, byte for byte, except where the program asks the processor for the time. The packed program was captured on both machines, and the [two captures](fulfillment/payload/README.md#capture-it-again) execute the same instructions.
