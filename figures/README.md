# The figures of the article

*Start from the answer* has eleven figures. Seven of them show a recorded run, and [make.py](make.py) draws those. In the article you can move along them and read step, address and instruction as you go. The other four are diagrams, written by hand.

Orange stands for what supplied the answer, and blue for what an input decides.

## Draw them again

```sh
python3 make.py      # from data/ and from the results in this repository
python make.py $T    # from the recordings: takes ten seconds and needs iced-x86
```

`$T` is the directory with the recordings from the [setup of the examples](../examples/README.md#set-up). The script reads three of them, `1.trace`, `10.trace` and `mixed.trace`. Either way it writes the same files that are already here. It compares its counts with the numbers in the article and stops if one of them is different.

## What they are drawn from

### Introduction: the trail

![51 lines, one for every thousand steps, with 46 marks on them](trail.png)

`fibonacci(1)`, all 50,918 instructions. The 46 that supplied the 1 are in [trail.tsv](data/trail.tsv).

### Section 1: the map

![A map of addresses against time, with a pattern that repeats ten times](map.png)

`fibonacci(10)`, 253,841 instructions. The map has 760 columns of 334 steps and 220 rows of 4.7 KB. A cell is lit if the processor was there at least once ([map.png](data/map.png)). Five steps are not on it, because they are outside the section that the protector added: the jump from the program into it, and the stubs of the two VMProtect markers.

[map.tsv](data/map.tsv) has the step that you read in each column. It is the one in the middle, or the addition if the column has one.

### Section 3: the stages

![Seven stages in a row, and two ways back](stages.png)

By hand.

### Section 7: what is left

![The same map, almost empty, with ten marks in a line](kept.png)

The same map with the slice alone ([kept.png](data/kept.png)). The slice is [10.value.tsv](../experiment/10.value.tsv), 4,180 steps. [kept.tsv](data/kept.tsv) has the ones that you can read in the figure.

### Section 8: the branch

![Two columns of values, one for n = 10 and one for n = 11](branch.png)

By hand, with the values that [branch.py](../examples/branch.py) found ([branch.txt](../examples/results/branch.txt)).

### Section 9: four questions

![Four strips over the time of the run, each with less on it](questions.png)

The pricing run, 403,518 instructions. A strip is 1,520 dots wide and 64 high, and it is filled column by column, so a dot is about four steps. In the third strip the dots are twice as wide and twice as high, or you would not see them. The forty operations are those of [due.math.tsv](../fulfillment/results/due.math.tsv).

### Section 10: the ways out

![One line for the run, with 25 forks](forks.png)

The conditions are in [conditions-mixed.txt](../examples/results/conditions-mixed.txt). The orders that z3 wrote, and what they cost, are in [explore.txt](../examples/results/explore.txt). The longer an exit is, the further its amount is from the recorded one.

### Section 11: two builds

![Two lines for two runs, and forty lines between them](builds.png)

The forty operations of the [raw build](../fulfillment/results/due.math.tsv) and of the [packed one](../fulfillment/payload/results/due.math.tsv).

### Section 12: the table

![A table of 256 bytes, with sixteen of them marked](lookup.png)

The [toy](../examples/toy_engine.py) adds the words `12345678h` and `0badf00dh` in sixteen rounds, and every round reads one cell of its [table](data/table.txt). The state and the two operands of each round are in [lookup.tsv](data/lookup.tsv).

### Section 13: the tree

![A line that parts in two, with four exits on each](tree.png)

By hand.

### Section 14: four ways to travel

![Four small drawings: data, address, control, code](links.png)

By hand.

## The cards

![The title of the article above a field of dots, and the Fibonacci numbers in a gap that runs through it](cards/start-from-the-answer.png)

This is the picture that a link to the article shows. The dots are the map of section 1 with fewer cells: 600 columns and 116 rows. It is parted at the ten additions to make room for their sums, and each sum stands at the time when the run computed it. The arrows lead back from the answer. Nothing reads the 89.

X gets [a card with one more line](cards/start-from-the-answer-x.png), because it prints no description next to a picture.

## The files

- `*.html` is what stands in the text of the article. These files have no style of their own. The blog's style sheet gives them their look.
- `*.png` are pictures of the finished figures, taken from the page.
- `data/` has what `make.py` takes from the recordings. The columns of the `.tsv` files are the step, the address, the instruction and a remark.
