"""Draw the figures of the article that show a run.

usage: make.py                 draw them again from data/ and from the results in this repository
       make.py RECORDINGS      take the data from 1.trace, 10.trace and mixed.trace first

RECORDINGS is the directory $T of ../examples/README.md, which says how to make the three files.
Every number that the article prints is checked on the way, so a figure cannot disagree with it.
Drawing needs nothing but Python. Taking the data needs iced-x86.
"""

import base64
import csv
import re
import struct
import sys
import zlib
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
REPOSITORY = HERE.parent
RESULTS = REPOSITORY / "examples" / "results"

# The two maps have a cell for each of WIDE slices of time and TALL slices of the protector's section.
# A cell is one pixel of the page. The pictures have two dots to the pixel, for sharp screens.
WIDE, TALL = 760, 220
FIRST, END = 0x601040, 0x6ffce1             # the section .xyx0 of ../experiment/ultra
GRAIN = 2 * WIDE, 64                        # a strip of section 9, in dots
SOFT, ACCENT, BLUE = (bytes.fromhex(c) for c in ("9c8c83", "ff8b6a", "95c6f3"))

ONE, TEN, PRICE, PACKED = 50918, 253841, 403518, 411826         # steps of the four runs
LOOP, PERIOD, PART = 22624, 22547, 245788   # the loop of fibonacci(10): first step, one pass, end
SUMS = [31116 + PERIOD * i for i in range(10)]                  # its addition, once in every pass
FIBONACCI = [1, 2, 3, 5, 8, 13, 21, 34, 55, 89]


def tsv(name, rows=None):
    """Read a table from data/, or write one."""
    path = DATA / f"{name}.tsv"
    if rows is None:
        with open(path) as f:
            return list(csv.DictReader(f, delimiter="\t"))
    with open(path, "w", newline="") as f:
        out = csv.DictWriter(f, rows[0].keys(), delimiter="\t", lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def expect(what, found, wanted):
    if found != wanted:
        sys.exit(f"{what}: {found}, but the article says {wanted}")


def turn(step):
    """Which pass of the loop a step of fibonacci(10) belongs to, from 1 to 10, or 0."""
    return 10 - (PART - 1 - step) // PERIOD if LOOP <= step < PART else 0


def operations(build):
    """The forty operations of a build of the pricing program, as ../fulfillment/analyze.py found them."""
    with open(REPOSITORY / "fulfillment" / build / "results" / "due.math.tsv") as f:
        return list(csv.DictReader(f, delimiter="\t"))


# --- taking the data -------------------------------------------------------------------------

def png(dots, wide, tall, colour):
    """A picture with one bit for each dot, clear or coloured."""
    rows = [bytearray((wide + 7) // 8) for _ in range(tall)]
    for x, y in dots:
        if 0 <= x < wide and 0 <= y < tall:
            rows[y][x >> 3] |= 0x80 >> (x & 7)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", wide, tall, 1, 3, 0, 0, 0))
            + chunk(b"PLTE", bytes(3) + colour) + chunk(b"tRNS", b"\0")
            + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows), 9)) + chunk(b"IEND", b""))


class Recording:
    """One run: the state before every step, and the decoded instruction."""

    def __init__(self, path):
        import iced_x86
        sys.path.insert(0, str(REPOSITORY / "examples"))
        import mini_slice
        self.x86, self.m = iced_x86, mini_slice
        self.bytes = open(path, "rb").read()
        self.steps = len(self.bytes) // mini_slice.RECORD.size - 1

    def record(self, step):
        return self.m.RECORD.unpack_from(self.bytes, step * self.m.RECORD.size)

    def pc(self, step):
        return struct.unpack_from("<Q", self.bytes, step * self.m.RECORD.size)[0]

    def instruction(self, step):
        *regs, code = self.record(step)
        return self.x86.Decoder(64, code, ip=regs[0]).decode()

    def effects(self, step):
        return self.m.effects(self.instruction(step), self.record(step)[:-1])

    def slice(self, sink):
        kept, _ = self.m.backward(self.bytes, self.steps, sink)
        return sorted(step for step, _ in kept)

    def register(self, name):
        return self.m.lanes(getattr(self.x86.Register, name.upper()))

    def value(self, step, name):
        """A register after this step."""
        index = self.x86.RegisterExt.full_register(getattr(self.x86.Register, name.upper()))
        return self.record(step + 1)[1 + index - self.x86.Register.RAX]

    def text(self, step):
        """An instruction as the listings of the article print it."""
        ins = self.instruction(step)
        if ins.op_count == 1 and ins.op_kind(0) == self.x86.OpKind.NEAR_BRANCH64:
            return f"{str(ins).split()[0]} {ins.near_branch_target:x}"
        return str(ins)

    def row(self, step, note=""):
        return {"step": step, "address": f"{self.pc(step):x}", "instruction": self.text(step), "note": note}

    def cell(self, step):
        """Where this step is on a map."""
        return step * WIDE // self.steps, (self.pc(step) - FIRST) * TALL // (END - FIRST)


def take_trail(run):
    """Follow the 1 from the result back, copy by copy, to the instructions that made it."""
    expect("steps of fibonacci(1)", run.steps, ONE)
    wanted, step, copies = set(run.register("rbx")), run.steps, []
    while True:
        step -= 1
        reads, writes = run.effects(step)
        if not wanted & writes:
            continue
        if run.text(step).split()[0] not in ("mov", "push", "pop"):
            break
        copies.append(step)
        # The number is in the lower four bytes. Some of the copies are wider.
        wanted = set(sorted(b for b in reads if b not in run.m.STACK)[:4])
    maker = [16593, 16599, 16602, 16604, 16605, 16606]
    expect("copies of the 1, and the step before the first", (len(copies), step), (40, maker[-1]))

    rows = [run.row(s, f"-> {run.value(s, 'r9d') & 0xffffffff:08x}") for s in maker]
    for number, s in enumerate(reversed(copies), 1):
        place = min(b for side in run.effects(s) for b in side if b >= run.m.MEMORY) - run.m.MEMORY
        loads = run.text(s).startswith("pop") or "[" in run.text(s).partition(",")[2]
        rows.append(run.row(s, f"copy {number}, {'from' if loads else 'to'} [{place:x}]"))
    tsv("trail", rows)


def big(cells):
    return {(2 * x + i, 2 * y + j) for x, y in cells for i in (0, 1) for j in (0, 1)}


def take_map(run):
    """Where the processor was, for the whole run, and one reading for every column."""
    expect("steps of fibonacci(10)", run.steps, TEN)
    same = [run.pc(s) == run.pc(s + PERIOD) for s in range(run.steps + 1 - PERIOD)]
    expect("the loop repeats from, to", (all(same[LOOP:PART - PERIOD]), same[LOOP - 1], same[PART - PERIOD]),
           (True, False, False))
    cells = {run.cell(s) for s in range(run.steps)}
    (DATA / "map.png").write_bytes(png(big(cells), 2 * WIDE, 2 * TALL, SOFT))
    # the step in the middle of the column, or the addition if it is in there
    column = {x: int((x + 0.5) * run.steps / WIDE) for x in range(WIDE)}
    for step, n in zip(SUMS, FIBONACCI):
        expect("the addition", (run.text(step), run.value(step, "rcx")), ("add rcx,r11", n))
        column[step * WIDE // run.steps] = step
    tsv("map", [run.row(s, f"pass {turn(s)}" if turn(s) else "") for s in column.values()])


def take_kept(run):
    """What supplied the result, and one reading for every column that has any of it."""
    kept = run.slice(run.register("rbx"))
    late = [s for s in kept if s >= 21726]
    expect("the slice of fibonacci(10), and its part from step 21,726", (len(kept), len(late)), (4180, 607))
    sums = [s for s in late if run.text(s).startswith("add")]
    expect("additions", sums, SUMS[:9])
    (DATA / "kept.png").write_bytes(png(big({run.cell(s) for s in kept}), 2 * WIDE, 2 * TALL, ACCENT))
    column = {}
    for s in kept:
        x = s * WIDE // run.steps
        if x not in column or s in sums:
            column[x] = s
    tsv("kept", [run.row(s) for s in sorted({*column.values(), SUMS[9]})])


def take_questions(run):
    """The pricing run: what supplied the amount due, and which of that depends on the order."""
    expect("steps of the pricing run", run.steps, PRICE)
    base = run.m.MEMORY
    due, order = range(base + 0x4022b0, base + 0x4022b8), range(base + 0x4022c0, base + 0x4022c0 + 65 * 8)
    supplied = run.slice(due)

    # The same walk, but not through a saved flags word (section 9 of the article).
    live, kept, saved = set(due), [], []
    for step in range(run.steps - 1, -1, -1):
        reads, writes = run.effects(step)
        if hit := live & writes:
            live -= writes
            if run.text(step) == "pushfq":
                saved.append(step)
                continue
            if run.instruction(step).stack_pointer_increment and hit & run.m.STACK:
                reads |= run.m.STACK
            live |= reads
            kept.append(step)
    # Then forward: which of those an input reaches.
    reached, path = set(order), []
    for step in sorted(kept + saved):
        reads, writes = run.effects(step)
        if step in saved or reached.isdisjoint(reads):
            reached -= writes
        else:
            reached |= writes
            path.append(step)
    expect("steps that supplied the amount, and those on a path from an input", (len(supplied), len(path)), (79566, 1214))
    expect("the arithmetic among them", [s for s in path if run.text(s).split()[0] not in ("mov", "push", "pop")],
           [int(r["step"]) for r in operations("")])

    # A strip is filled column by column, so that a dot stands for the same four instructions in each of them.
    wide, tall = GRAIN
    def dots(steps):
        return {divmod(s * wide * tall // run.steps, tall) for s in steps}
    (DATA / "supplied.png").write_bytes(png(dots(supplied), wide, tall, ACCENT))
    (DATA / "path.png").write_bytes(png({(x + i, y + j) for x, y in dots(path) for i in (0, 1) for j in (0, 1)}, wide, tall, BLUE))


def take_lookup():
    """The table of the toy in section 12, and what it reads for the two words of ../examples/toy_engine.py."""
    sys.path.insert(0, str(REPOSITORY / "examples"))
    import toy_engine as toy
    a, b = toy.encode(0x12345678, 0x0BADF00D)
    state, rows = 0, []
    for i in range(16):
        rows.append({"i": i, "state": state, "a": a[i], "b": b[i]})
        state = toy.TABLE_BYTES[state << 4 | a[i] << 2 | b[i]] >> 2
    cells = [r["state"] << 4 | r["a"] << 2 | r["b"] for r in rows]
    result = toy.decode(a, b, [toy.TABLE_BYTES[c] & 3 for c in cells])
    expect("the word that comes out, and the cells it came from", (hex(result), len(set(cells))), ("0x1de24685", 16))
    tsv("lookup", rows)
    (DATA / "table.txt").write_text("".join(toy.TABLE_BYTES[n:n + 16].hex(" ") + "\n" for n in range(0, 256, 16)))


# --- drawing ---------------------------------------------------------------------------------

def percent(part):
    return f"{100 * part:.3f}".rstrip("0").rstrip(".") + "%"


def listing(row, note=None, side="<"):
    """One line of a listing: step, address, instruction and a comment. The comment begins in a column
    that is off the first line on a phone, and stays together with its semicolon. A line that stands
    alone begins at the edge. With side=">" the steps of two lines end in the same column."""
    note = row.get("note") if note is None else note
    text = f"{row['step']:{side}6}  {row['address']}  {row['instruction']}"
    return f"{text:<42};\u00a0{note}" if note else text


def picture(name, wide, tall):
    """An image from data/, inside the page. Browsers ignore the ends of lines in its address."""
    text = base64.b64encode((DATA / f"{name}.png").read_bytes()).decode()
    lines = "\n".join(text[i:i + 160] for i in range(0, len(text), 160))
    return f'<img src="data:image/png;base64,\n{lines}" width="{wide}" height="{tall}" alt="">'


def height(text, width, hang):
    """How many lines a reading takes where `width` letters fit into the first, and `hang` fewer into the others."""
    count = 0
    for line in text.split("\n"):
        count, used = count + 1, 0
        for gap, word in re.findall(r"( *)([^ ]+)", line):
            room = width - hang if count > 1 else width
            if used + len(gap) + len(word) > room:
                count, used, room, gap = count + 1, 0, width - hang, ""
            used += len(gap) + len(word)
            count, used = count + (used - 1) // room, (used - 1) % room + 1
    return count


def longest(texts, hang):
    """A text that takes as much room as the largest reading, in a window of any width: the reading
    that comes closest to it, with letters added where it is too short."""
    most = {w: max(height(t, w, hang) for t in texts) for w in range(18, 100)}
    made = []
    for text in sorted(set(texts), key=lambda t: (len(t), t))[-40:]:
        while any(height(text, w, hang) < most[w] for w in most):
            text += "x"
        made.append(text)
    return min(made, key=lambda t: sum(height(t, w, hang) for w in most))


def plot(label, places, now, inside, kind="", extra="", language="asm", hang=0):
    """The part of a drawing that can be read along. `places` are (x, y, text), x and y from 0 to 1.
    With hang=8, everything after the first line of a reading stays to the right of the step."""
    x, y, text = places[now]
    lines = "\n".join(f"{round(10000 * x)} {round(10000 * y)}|" + escape(text).replace("\n", "\\n") for x, y, text in places)
    return (f'<div class="{f"plot {kind}".strip()}" role="img" aria-label="{label}" '
            f'style="--x:{percent(x)};--y:{percent(y)}" data-now="{now}"{extra} data-readings="\n{lines}">\n{inside}\n</div>\n',
            f'<div class="reading{" hang" if hang else ""}" data-longest="{escape(longest([t for _, _, t in places], hang))}">'
            f'<code class="language-{language}">{escape(text)}</code></div>')


def marks(items, now, tag="div"):
    """One element for each place, the chosen one marked."""
    items = [i.replace(">", ' class="now">', 1) if n == now else i for n, i in enumerate(items)]
    return f'<{tag} class="marks">{" ".join(items)}</{tag}>'


def spans(total, *parts):
    """Stretches of a run with their names: (first step, end, name)."""
    out = " ".join(f'<span style="left:calc({percent(a / total)} + 1px);width:calc({percent((b - a) / total)} - 2px)">{name}</span>'
                   for a, b, name in parts)
    return f'<div class="spans" aria-hidden="true">{out}</div>\n'


def names(places, first=""):
    """The parts of the forty operations, each name around the middle of its part."""
    parts = [(0, 7, "line 1"), (7, 11, "line 2"), (11, 18, "line 4"), (18, 25, "net"), (25, 32, "freight"), (32, 40, "credit")]
    out = " ".join(f'<span style="left:{percent((places[a][0] + places[b - 1][0]) / 2)}">{name}</span>' for a, b, name in parts)
    return f'<div class="names" aria-hidden="true">{first}{out}</div>\n'


def ends(total):
    return f'<div class="ends"><span>step 0</span> <span>{total:,}</span></div>\n'


def draw(name, *parts):
    text = '<div class="panel">\n' + "".join(parts) + "\n</div>\n"
    if "\n\n" in text:
        sys.exit(f"{name}: an empty line would end the drawing in Markdown")
    (HERE / f"{name}.html").write_text(text, encoding="utf-8")
    print(f"{name}.html  {len(text):,}")


def draw_trail():
    line, rows = 1000, tsv("trail")
    count = -(-ONE // line)
    places = [(int(r["step"]) % line / line, (int(r["step"]) // line + 0.07) / count, listing(r)) for r in rows]
    lines = "<i></i>" * (count - 1) + f'<i style="width:{percent(ONE % line / line)}"></i>'
    tens = " ".join(f'<span style="top:{percent((k + 0.07) / count)}">{k * line:,}</span>' for k in range(0, count, 10))
    now = len(places) - 1
    drawing, reading = plot(
        f"The run as a page of {count} lines, with {len(places)} marks on it", places, now,
        f'<div class="lines">{lines}</div>\n<div class="tens" aria-hidden="true">{tens}</div>\n'
        + marks([f'<b style="left:{percent(x)};top:{percent(y)}"></b>' for x, y, _ in places], now), "page", " data-rows")
    draw("trail", drawing, reading)


PASSES = [(max(LOOP, PART - (11 - k) * PERIOD), PART - (10 - k) * PERIOD, k) for k in range(1, 11)]


def on_map(row, note=None):
    return int(row["step"]) / TEN, (int(row["address"], 16) - FIRST) / (END - FIRST), listing(row, note)


def draw_map():
    rows, places = tsv("map"), []
    for r in rows:
        step = int(r["step"])
        places.append(on_map(r, f"{r['note']}, the sum is {FIBONACCI[SUMS.index(step)]}" if step in SUMS else r["note"]))
    now = [int(r["step"]) for r in rows].index(SUMS[8])
    dots = "".join(f'<i class="again" style="left:{percent(s / TEN)};top:{percent(places[now][1])}"'
                   f'{" hidden" if s == SUMS[8] else ""}></i>' for s in SUMS)
    drawing, reading = plot(
        "A map of the run, with time to the right and addresses down", places, now, f'{picture("map", WIDE, TALL)}\n{dots}',
        extra=f' data-loop="{100 * LOOP / TEN:.4f} {100 * PERIOD / TEN:.4f} {100 * PART / TEN:.4f}"')
    draw("map", spans(TEN, *PASSES), drawing, ends(TEN), reading)


def draw_kept():
    rows, places = tsv("kept"), []
    for r in rows:
        step = int(r["step"])
        note = "" if step not in SUMS else "89, which nothing reads" if step == SUMS[9] else f"the sum is {FIBONACCI[SUMS.index(step)]}"
        places.append(on_map(r, note))
    now = [int(r["step"]) for r in rows].index(SUMS[8])
    sums = " ".join(f'<b class="sum{" dead" if n == 89 else ""}" style="left:{percent(s / TEN)};top:{percent(places[now][1])}">{n}</b>'
                    for s, n in zip(SUMS, FIBONACCI))
    drawing, reading = plot("The same map with only the steps that supplied the result", places, now,
                            f'{picture("kept", WIDE, TALL)}\n{sums}')
    draw("kept", spans(TEN, *PASSES), drawing, ends(TEN), reading)


# What each of the forty operations does, in the words of section 9. The formula is checked against the recorded value.
MEANING = [
    ("price1 * stock1", ""), ("price1 * stock1", "subtotal"), ("grams1 * stock1", ""), ("grams1 * stock1", "weight"),
    ("2998 + 4", ""), ("3002 >> 3", ""), ("0 + 375", "savings"),
    ("price2 * requested2", ""), ("2998 + 4350", "subtotal"), ("grams2 * requested2", ""), ("1700 + 1680", "weight"),
    ("price4 * requested4", ""), ("7348 + 1197", "subtotal"), ("grams4 * requested4", ""), ("3380 + 450", "weight"),
    ("1197 + 4", ""), ("1201 >> 3", ""), ("375 + 150", "savings"),
    ("~8545", ""), ("~8545", ""), ("~8545", ""), ("~8545 + 525", ""), ("8545 - 525", ""), ("8545 - 525", ""),
    ("8545 - 525", "net price"),
    ("3830 - 1001", ""), ("2829 >> 3", ""), ("353 * 0x20c49ba5e353f7cf >> 64", ""), ("45 >> 4", "kilograms to pay for"),
    ("2 * 175", ""), ("350 + 0", ""), ("350 + 995", "freight, express"),
    ("8020 + 1345", ""),
    ("~9365", ""), ("~9365", ""), ("~9365", ""), ("~9365 + 1200", ""), ("9365 - 1200", ""), ("9365 - 1200", ""),
    ("9365 - 1200", "the amount due"),
]
ORDER = dict(price1=1499, stock1=2, grams1=850, price2=725, requested2=6, grams2=280,
             price4=399, requested4=3, grams4=150)                         # ../fulfillment/mixed.txt


def meanings(rows):
    for r, (formula, name) in zip(rows, MEANING, strict=True):
        value = eval(formula, {}, ORDER) % 2**64
        expect(f"step {r['step']}, {formula}", int(r["value"]), value)
        text = formula if "~" in formula else f"{value} = {formula}"
        yield f"{text}, {name}" if name else text


def operation(row, note, side="<"):
    return listing({"step": row["step"], "address": row["pc"], "instruction": row["operation"]}, note, side)


def draw_questions():
    rows = operations("")
    places = [(int(r["step"]) / PRICE, 0, operation(r, note)) for r, note in zip(rows, meanings(rows))]
    ticks = marks([f'<b style="left:{percent(x)}"></b>' for x, _, _ in places], 0)

    def question(count, text, strip, kind="strip"):
        return f'<p><b>{count:,}</b> <span class="note">{text}</span></p>\n<div class="{kind}">{strip}</div>'

    drawing, reading = plot(
        "Four strips over the time of the run, each with less on it than the one above", places, 0, "\n".join([
            question(PRICE, "instructions ran", "", "strip all"),
            question(79566, "supplied the amount due", picture("supplied", WIDE, 32)),
            question(1214, "are on a path from an input", picture("path", WIDE, 32)),
            question(40, "do arithmetic or logic", ticks)]), "strips")
    draw("questions", drawing, names(places), reading)


# The 25 branches of section 10, in the words of its list. The five without an order come with the reason.
NET = ("price1*stock1 + price2*requested2 + price4*requested4 - (u64((4 + price1*stock1)) // 8)"
       " - (u64((4 + price4*requested4)) // 8)")
WEIGHT = "grams1*stock1 + grams2*requested2 + grams4*requested4"
FORKS = [
    (9446, "count != 0", ""), (21716, "(0x4022c0 | member) > 0", "a decoy: always true, and the other way is a detour"),
    (45291, "stock1 < requested1", ""), (63027, "stock1 != 0", ""), (84088, "eligible1 != 0", ""), (91455, "member != 0", ""),
    (111758, "0x4022e8 != 0x4022c0 + 40*count", ""), (127056, "stock2 >= requested2", ""),
    (137536, "requested2 != 0", "cannot fail: no order line is for zero units"), (158597, "eligible2 == 0", ""),
    (169689, "0x402310 != 0x4022c0 + 40*count", ""), (184987, "stock3 < requested3", ""), (202723, "stock3 == 0", ""),
    (213888, "0x402338 != 0x4022c0 + 40*count", ""), (229186, "stock4 >= requested4", ""),
    (239666, "requested4 != 0", "cannot fail: no order line is for zero units"), (260727, "eligible4 != 0", ""),
    (268094, "member != 0", "cannot fail: decided at step 91455"), (288397, "0x402360 == 0x4022c0 + 40*count", ""),
    (299781, "weight != 0", "cannot fail: something ships"), (311515, "net > 7499", ""), (324067, "weight > 2000", ""),
    (350355, "express != 0", ""), (365096, "remote == 0", ""), (378278, "net > credit", ""),
]
GROUPS = [(33500, 113700, "line 1"), (113700, 171700, "line 2"), (171700, 215900, "line 3"), (215900, 290400, "line 4"),
          (290400, 367100, "freight"), (367100, PRICE, "credit")]


def draw_forks():
    listed = dict(re.findall(r"^ *(\d+)  \w+ not \w+   (.*)$", (RESULTS / "conditions-mixed.txt").read_text(), re.M))
    orders = {step: rest for step, *rest in re.findall(
        r"^ *(\d+)  .*?((?:, |\w+ \d+ -> )[\w ,>-]*?) +parts at (\d+); due (\d+)$", (RESULTS / "explore.txt").read_text(), re.M)}
    expect("branches, and orders from z3", (len(listed), len(orders)), (25, 20))
    due, tall, up = 8165, 136, False
    places, items = [], []
    for step, condition, reason in FORKS:
        full = re.sub(r"\bnet\b", NET, re.sub(r"\bweight\b", WEIGHT, condition))
        full = re.sub(r"^0x(\w+)(?= [!=]=)", lambda m: str(int(m[1], 16)), full).replace("| member) > 0", "| member (32 bits) > (signed) 0").lstrip("(")
        expect(f"condition at {step}", full, listed[str(step)])
        expect(f"an order for {step}", str(step) in orders, not reason)
        at = f"left:{percent(step / PRICE)}"
        if reason:
            # a stub keeps away from the exit before it
            kind = "decoy" if "decoy" in reason else "shut" if up else "shut over"
            items.append(f'<i class="{kind}" style="{at}"></i>')
            what, y = reason, 0.5
        else:
            change, parts, amount = orders[str(step)]
            change = re.sub(r"(\w+) (\d+) -> (\d+)", "\\1\u00a0\\2\u00a0->\u00a0\\3", change)       # in one piece
            what = f"{change}\nparts at {parts}, due {amount}"
            off = 16 + 44 * (abs(int(amount) - due) / due) ** 0.5
            up = int(amount) > due
            items.append(f'<i class="exit {"up" if up else "down"}" style="{at};height:{off:.0f}px"></i>')
            y = 0.5 + (-off if up else off) / tall
        places.append((step / PRICE, y, f"{step:<6}  {condition}\n{what}"))
    now = [s for s, _, _ in FORKS].index(324067)
    items[now] = items[now].replace('class="', 'class="now ')
    drawing, reading = plot("One line for the run, with 25 forks: 20 exits, four that are shut, and a detour", places, now,
                            f'<div class="marks way">{"".join(items)}</div>', "forks", language="text", hang=8)
    draw("forks", spans(PRICE, *GROUPS), drawing, ends(PRICE), reading)


def draw_builds():
    raw, packed = operations(""), operations("payload")
    pairs = list(zip(raw, packed, strict=True))
    expect("operations with the same value, and with the same formula",
           [sum(a[k] == b[k] for a, b in pairs) for k in ("value", "expression")], [40, 40])
    places, lines = [], []
    for (a, b), note in zip(pairs, meanings(raw)):
        x, y = int(a["step"]) / PRICE, int(b["step"]) / PACKED
        places.append((x, y, operation(a, "", ">") + "\n" + operation(b, note, ">")))
        lines.append(f'<path d="M{round(10000 * x)} 0L{round(10000 * y)} 100"/>')
    expect("lines in order, above and below", [sorted(p) == p for p in ([x for x, _, _ in places], [y for _, y, _ in places])], [True, True])
    lines[0] = lines[0].replace("<path", '<path class="now"')
    drawing, reading = plot(
        "Two runs as two lines, and forty lines between them. No two of those cross.", places, 0,
        '<svg viewBox="0 0 10000 100" preserveAspectRatio="none" fill="none" stroke="currentColor" aria-hidden="true">'
        f'<g class="marks">{"".join(lines)}</g></svg>', "pairs")
    draw("builds", names(places, '<span class="first">raw build</span> '), drawing,
         '<div class="ends"><span class="first">packed build</span></div>\n', reading)


def draw_lookup():
    table = [line.split() for line in (DATA / "table.txt").read_text().splitlines()]
    places, read = [], []
    for r in tsv("lookup"):
        i, state, a, b = (int(r[k]) for k in ("i", "state", "a", "b"))
        x, y, cell = ((a << 2 | b) + 0.5) / 16, (state + 0.5) / 16, table[state][a << 2 | b]
        value = int(cell, 16)
        places.append((x, y, f"cell = t[{state} << 4 | {a} << 2 | {b}] = 0x{cell}\n"
                             f"out[{i}] = 0x{cell} & 3 = {value & 3}\nstate = 0x{cell} >> 2 = {value >> 2}"))
        read.append(f'<b style="left:{percent(x)};top:{percent(y)}">{cell}</b>')
    cells = "\n".join(" ".join(f"<i>{cell}</i>" for cell in row) for row in table)
    now = 6
    drawing, reading = plot(
        "The table of the toy as a dump, and the sixteen cells that one run reads", places, now,
        f'<div class="cells" aria-hidden="true">\n{cells}\n</div>\n{marks(read, now)}\n'
        '<span class="row"><span>state<span class="note">picks the row</span></span></span>\n'
        '<span class="column"><span>a[i], b[i] <span class="note">pick the column</span></span></span>\n'
        '<span class="out"><span class="tip">out[i]<span class="note">gets the value</span></span></span>',
        "lookup", " data-rows", "c")
    draw("lookup", drawing, reading)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        DATA.mkdir(exist_ok=True)
        where = Path(sys.argv[1])
        ten = Recording(where / "10.trace")
        take_trail(Recording(where / "1.trace"))
        take_map(ten)
        take_kept(ten)
        take_questions(Recording(where / "mixed.trace"))
        take_lookup()
    draw_trail()
    draw_map()
    draw_kept()
    draw_questions()
    draw_forks()
    draw_builds()
    draw_lookup()
