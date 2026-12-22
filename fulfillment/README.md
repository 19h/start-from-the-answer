# The order-pricing program

An order goes in, seven numbers come out, and in between everything runs in a virtual machine. This directory has the source, two protected builds, the scripts that recover the formulas, and their results.

One order of four lines took **403,518 x86-64 instructions** in RAX. The backward slice of the amount due retained 79,566. With the observed decisions held fixed, following the input fields forward through that slice left 1,214 instructions. **40 of them are arithmetic and bitwise operations.** The other 1,174 move values. See the [40 operations](results/due.math.tsv), and the [expressions for all seven outputs and five other paths](results/formulas.txt).

| File | |
|---|---|
| [main.cpp](main.cpp) | the source |
| `checkout` | the program before protection |
| `checkout.raw`, [raw.vmp](raw.vmp) | protected, not packed. Most of the article uses this one |
| `checkout.protected`, [project.vmp](project.vmp) | protected and packed |
| [payload/](payload/README.md) | the packed build, captured at the entry of its virtual machine and ready to replay |
| [SHA256SUMS](SHA256SUMS) | identifies the exact binaries. Another build has other addresses, other instruction counts and another virtual machine |

## The order

The program accepts up to 12 lines, allocates the available stock, tracks backorders, applies discounts per line, and calculates shipping and credit. The input is a list of unsigned integers. First come the number of lines, the membership flag, the express flag, the remote flag and the credit in cents. Then, for each line: unit price in cents, units requested, units in stock, grams per unit, and whether the line is eligible for a discount. Flags are 0 or 1.

In [mixed.txt](mixed.txt), the first line ships two of three requested units. The third line is sold out. Only lines 1 and 4 earn the membership discount.

| Result | Observed |
|---|---:|
| Merchandise | $85.45 |
| Savings | $5.25 |
| Weight | 3,830 g |
| Backordered units | 3 |
| Freight | $13.45 |
| Credit applied | $12.00 |
| **Amount due** | **$81.65** |

## What the recording revealed

This is a hand-formatted reading of the [generated expressions](results/formulas.txt) for the mixed order. Line numbers start at one. Integer divisions round down.

```python
q1, q2, q4 = stock1, requested2, requested4
a, b, d = price1*q1, price2*q2, price4*q4
net = a + b + d - (a+4)//8 - (d+4)//8
grams = grams1*q1 + grams2*q2 + grams4*q4
freight = 995 + 175*((grams-1001)//1000)
due = net + freight - credit
```

The shipping expression holds for this weight tier and this choice of services. The machine code divides by 1,000 with shifts and the high half of a multiplication. The printer recognizes the reciprocal, and checks the bound on the rounding error before it writes a division.

Changing the price of the sold-out line to 999,999 cents had no effect. Raising the price of line 1 by 8 cents raised the total by 14 cents. On 12 held-out orders with other prices, stock, quantities, weights and credits, the same formulas predicted all 84 output fields. The [comparison table](results/predictions.tsv) also shows where the formula fails when it is applied to a different path.

### One decision, across two paths

At step 378,302, the mixed run and a run with a high credit first chose different targets for an indirect jump. The [high-credit path](results/credit-due.path.txt) simplifies to freight alone. From the two expressions, [credit_probe.py](credit_probe.py) tests one hypothesis: the switch happens where the formulas meet. The threshold it derives is merchandise less discounts, independent of freight. The resulting [rule for both paths](results/credit-rule.txt) is equivalent to `freight + max(net - credit, 0)` in this range.

| Credit | Amount due | Instructions |
|---:|---:|---:|
| $80.19 | $13.46 | 403,518 |
| $80.20 | $13.45 | 403,617 |
| $80.21 | $13.45 | 403,617 |

At equality both formulas give the same total, and the step count is that of the high-credit path. [39 probes](results/credit-probes.tsv) cover one cent below, at and above the predicted point, for 13 orders. Each compares the joined prediction, the packed program, RAX, and a reference in Python. The experiment supplied the choice of credit as the variable, and the hypothesis. Section 10 of the article gets this condition, and the other 24 of this run, out of the recording itself.

## Run it

First set up [experiment/](../experiment/README.md#set-up). Then, from this directory:

```sh
./replay --trace mixed.trace --dump 0x402280:56:mixed.out
od -An -tu8 mixed.out
```

The complete analysis writes about 1.5 GB of recordings and tables:

```sh
make replay-check
```

`make verify` does the same, and also compares every result with the two native programs. For that it needs x86-64 Linux, and VMProtect's SDK library for `checkout`. Put the directory with `libVMProtectSDK64.so` on `LD_LIBRARY_PATH`. The stored results come from `make verify`.

- [cases.py](cases.py) writes the input structs, and has an independent calculation in Python. [check.py](check.py) compares [30 cases](results/cases.tsv), among them empty orders, unavailable stock, and orders right at the discount and shipping boundaries.
- [slices.py](slices.py) runs the slicer once per output, and for other paths and their first divergent jumps. Steps are zero-based.
- [analyze.py](analyze.py) supplies the names of the input fields and the locations of the outputs. [path_expr.py](../experiment/path_expr.py) intersects the backward graph with what is reachable forward from the loads of the inputs. It follows producers through 64-bit transfers, checks intermediate values against the recording, and uses z3 bit-vectors. The expected output is used for validation only.
- The reduced model fixes addresses, saved flags and operands outside the selected graph to this one execution. It covers the aligned 64-bit operations that were observed. A field that it leaves out can still affect control flow. The operation counts exclude dispatch and do not establish minimality.

## Boundaries of the replay

[replay](replay) starts at `0x400957` with a synthetic stack, loads an order at `0x4022c0`, models the end marker at `0x400840` with a `ret`, and stops at `0x400ada`. The seven 64-bit outputs begin at `0x402280`. Reading the input and printing happen outside the region.

`checkout.raw` was only ever used for this region. `checkout.protected` runs as an ordinary Linux program.

## Building the programs

The [Makefile](Makefile) shows how the three binaries were built, with GCC and VMProtect's command-line compiler. You need your own copy of VMProtect for that, and you will get different binaries. All addresses in the article and in the scripts belong to the ones here.
