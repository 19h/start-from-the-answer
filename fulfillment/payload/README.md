# The packed build, captured in RAX

[Replay image](checkout.snapshot.elf) · [Hashes](SHA256SUMS) · [Expressions](results/formulas.txt) · [Comparison of the two builds](results/comparison.txt)

`checkout.protected` is packed: on disk there is no program to look at, only a loader and compressed data. We let the program run once as a Linux process inside RAX. At the entry to the marked calculation, RAX saved the restored program, the virtualized code, the protector's runtime, the writable data, the initialized heap and the registers.

The resulting file has 4,136,960 bytes and is a **replay image**. The calculation in it is still virtualized. The ELF file starts inside the application, so it is neither a program that you can start nor a complete checkpoint of a Linux process.

## Run it

The image is ready to use. First set up [experiment/](../../experiment/README.md#set-up). Then, from `fulfillment/`:

```sh
make snapshot-tools
./payload/replay
make snapshot-check
```

`snapshot-check` uses the image and the captured registers, and neither of the two other builds. It generates the test inputs, checks the seven outputs against Python, replays the mixed order a second time under RAX's Linux memory model, and runs the slices, the predictions and the credit probes. It writes about 1.4 GB.

To compare its results with those of `checkout.raw`, run both checks and then

```sh
python3 payload/compare.py
```

## Capture it again

The first command is for x86-64 Linux, the second for any other machine:

```sh
make recapture
make recapture SYSROOT=/the/root/of/a/linux/system
```

The packed program is linked dynamically. It needs the loader, the C library and the C++ library of an x86-64 Linux system. `SYSROOT` says where they are when the machine has none of its own. The root directory of an unpacked Ubuntu image will do, as long as its libraries are installed: `libc.so.6`, `libstdc++.so.6`, `libgcc_s.so.1` and `libdl.so.2`. RAX is the only thing that runs them.

The new capture goes to `recapture/`. [recapture.py](recapture.py) then replays both images and compares them step by step.

We did this on an Apple Silicon Mac, with the libraries of a different Linux installation. The capture took 20 seconds. Both replays visit the same address at every one of the 411,826 steps and give the same seven results. In about 3,200 records some register is different. A block that the protector's runtime allocates on the heap was 768 bytes further on, so every pointer into it differs, and a few hundred records follow an `rdtsc`, which reads the clock of the host.

`make snapshot` captures in the same way, and replaces the image in this directory and its checksums. That is how the image was made, on x86-64 Linux, in [35.82 seconds](entry.log).

### How it works

[checkout_capture.rs](../../experiment/src/bin/checkout_capture.rs) starts a RAX `LinuxProcess` with the packed program and the [mixed order](../mixed.txt) on its standard input. The startup runs without recording and without an instruction limit. Once the jump at the marker has been restored and execution has left the loader's range, deterministic scheduling allows a precise stop at `0x400957`, before the virtual machine calculates the quote. The addresses belong to this build.

[assemble.py](assemble.py) checks the hash of the program, the entry address, the bytes of the order, and two restored ranges against [measurements of the native program](native-reference.txt). GDB provided independent hashes and outputs only. All bytes of the image come from RAX. To reproduce the reference, run `gdb -nx -batch -x payload/validate.gdb checkout.protected` in `fulfillment/`.

| Guest address | Bytes | File |
|---|---:|---|
| `0x400000` | 12,288 | main.bin |
| `0x600000` | 1,372,160 | vm.bin |
| `0x800000` | 2,535,424 | runtime.bin |
| `0xc6a000` | 4,096 | data.bin |
| `0xc6b000` | 208,896 | heap.bin |

The ELF file adds 4,096 bytes of headers and keeps the original addresses. The hashes of the program and of the virtualized code cover 3,160 and 1,370,728 restored bytes. One pointer among them depends on the C library, the address of the heap block at `0x7404d7`. `assemble.py` puts back the value of the native run before it compares the hash, and leaves the image as it was captured. Data that belongs to the process may be different in another capture.

The first attempt left out the heap, and [failed](missing-heap.log) under real page permissions when it read `0xc7d140` at step 31,981. The flat harness had not noticed, because it treats unmapped memory as zero.

## Results

The [flat replay](replay) supplies a synthetic stack and `rdi`. The [replay as a Linux process](../../experiment/src/bin/checkout_replay.rs) restores the captured registers in a fresh guest. Both model `VMProtectEnd` with a `ret` and stop at `0x400ada`. They executed [the same address at every step](verification.log) and gave the same seven outputs. The 411,826 steps do not include unpacking and startup.

| Amount due, mixed order | `checkout.raw` | The captured build |
|---|---:|---:|
| Executed instructions | 403,518 | 411,826 |
| Backward value slice | 79,566 | 86,525 |
| Connected to named inputs | 1,214 | 1,190 |
| Arithmetic and bitwise operations | 40 | 40 |
| Due, in cents | 8,165 | 8,165 |

See the [operations](results/due.math.tsv), [30 cases](cases.tsv), [predictions](results/predictions.tsv) and [39 credit probes](results/credit-probes.tsv).

The four comparisons for stock, membership, remote delivery and credit first differ at a near return. The slicer follows the eight-byte destination at the shared `rsp` before the return. For credit, step 389544 selects [two different targets](results/credit-branch.log). At equality, the run has the length of the high-credit path, 411,935 instructions.

"The same formula" means here that the expressions print identically on the observed paths. It does not mean that the two virtual machines are the same, or that all control flow was recovered.
