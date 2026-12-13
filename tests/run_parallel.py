"""Run every test_*.py file in its own process, several at once.

    python tests/run_parallel.py            # all test files, workers = half the cores (min 2)
    python tests/run_parallel.py -j 4       # 4 at a time
    python tests/run_parallel.py test_a.py test_b.py

Each file gets a fresh Python (like running it alone), so one file's imports or globals can't
leak into another. Longest files start first, using tests/timings.json from earlier runs (new
files count as slow so they start early). A file slower than --split-over seconds is split into
one process per test class (tests inside a class keep their order and setUpClass), so one long
file doesn't set the total time. The browser timing benchmark test_web_load_time.py runs after
the parallel pool drains so other browser tests can't distort its measurement. A part's output
is printed in one block when it ends.
Exit code 1 if any file failed or timed out. --write-timings saves this run's times.
"""
import argparse
import json
import os
os.environ.setdefault("HANDSOFF_NO_WIKIPEDIA", "1")  # tests never look firms up on Wikipedia
os.environ.setdefault("HANDSOFF_NO_NEWS", "1")  # ... nor fetch firm headlines
os.environ.setdefault("HANDSOFF_NO_AI", "1")  # ... nor call the AI
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMINGS = Path(__file__).resolve().parent / "timings.json"
UNKNOWN = 120.0  # seconds assumed for a file with no timing yet

LIST_JS = r"""
import sys, unittest
def walk(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from walk(t)
        else:
            yield t.id()
for i in walk(unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])):
    print(i)
"""


def parts_of(path):
    """The file's test classes when it has more than one, else [] (= run the file whole)."""
    try:
        p = subprocess.run([sys.executable, "-c", LIST_JS, path.stem], cwd=ROOT, timeout=120,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ids = [l for l in p.stdout.decode().split() if l.startswith(path.stem + ".")]
    except (OSError, subprocess.SubprocessError):
        return []
    classes = sorted({i.rsplit(".", 1)[0] for i in ids})
    return classes if len(classes) > 1 else []


def load_timings():
    try:
        return {k: float(v) for k, v in json.loads(TIMINGS.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def run_one(name, target, timeout):
    start = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "unittest", target], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        code, out = p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        code, out = -1, (e.stdout or b"").decode("utf-8", "replace") + f"\nTIMED OUT after {timeout}s\n"
    return name, target, code, out, time.monotonic() - start


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("-j", "--jobs", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    ap.add_argument("--timeout", type=int, default=900, help="seconds per file")
    ap.add_argument("--split-over", type=float, default=90.0, help="split files slower than this")
    ap.add_argument("--write-timings", action="store_true")
    a = ap.parse_args(argv)

    files = [ROOT / f for f in a.files] if a.files else sorted(ROOT.glob("test_*.py"))
    timings = load_timings()
    units = []  # (estimated seconds, file name, unittest target)
    for f in files:
        est = timings.get(f.name, UNKNOWN)
        parts = parts_of(f) if est > a.split_over else []
        if parts:
            units += [(est / len(parts), f.name, t) for t in parts]
        else:
            units.append((est, f.name, f.stem))
    units.sort(key=lambda u: -u[0])
    print(f"{len(files)} test files as {len(units)} parts, {a.jobs} at a time", flush=True)

    # R25 measures browser startup time; competing Playwright processes make the result
    # describe test-runner contention rather than the app's startup. Keep the same unittest
    # process and assertions, but run this file after all parallel test processes finish.
    parallel_units = [u for u in units if u[1] != "test_web_load_time.py"]
    exclusive_units = [u for u in units if u[1] == "test_web_load_time.py"]
    t0 = time.monotonic()
    results = []

    def record(result):
        name, target, code, out, secs = result
        results.append((name, code, secs))
        mark = "ok" if code == 0 else ("TIMEOUT" if code == -1 else "FAILED")
        print(f"\n===== {target}: {mark} ({secs:.0f}s)", flush=True)
        if code != 0 or os.environ.get("RUN_PARALLEL_VERBOSE"):
            print(out, flush=True)
        else:
            tail = [l for l in out.strip().splitlines() if l.startswith(("Ran ", "OK"))]
            print("  " + " | ".join(tail), flush=True)

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        futs = [pool.submit(run_one, n, t, a.timeout) for _, n, t in parallel_units]
        for fut in as_completed(futs):
            record(fut.result())

    for _, name, target in exclusive_units:
        record(run_one(name, target, a.timeout))

    bad = sorted({n for n, c, _ in results if c != 0})
    print(f"\n{len(results)} parts in {time.monotonic() - t0:.0f}s, {len(bad)} failed", flush=True)
    for n in bad:
        print("  FAILED:", n)
    if a.write_timings:
        per_file = {}
        for n, _, secs in results:
            per_file[n] = per_file.get(n, 0.0) + secs
        timings.update({n: round(v, 1) for n, v in per_file.items()})
        TIMINGS.write_text(json.dumps(dict(sorted(timings.items())), indent=1) + "\n", encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
