from concurrent.futures import ThreadPoolExecutor
from subprocess import check_call
import sys
from pathlib import Path
from analyze import names


def capture(job):
    name, source, options = job
    with open(f"results/{name}.log", "w") as f:
        check_call(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "experiment" / "slice.py"),
                source + ".trace",
                "-o",
                f"results/{name}.tsv",
                *options,
            ],
            stdout=f,
        )


if __name__ == "__main__":
    Path("results").mkdir(exist_ok=True)
    jobs = [
        (n, "mixed", ["--sink", hex(0x402280 + i * 8) + ":8"])
        for i, n in enumerate(names)
    ]
    for case in ("guest", "credit", "stock", "remote", "bulk"):
        jobs.append((case + "-due", case, ["--sink", "0x4022b0:8"]))
        if case != "bulk":
            jobs.append((case + "-branch", "mixed", ["--compare", case + ".trace"]))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(capture, jobs))
