"""M0: one hook that runs when a job ends, for features that want to look at the finished job.

apply.set_result calls after(folder, job). Each name in LISTENERS is a module with `on_job_end(folder, job)`.
A missing module is skipped. Any error is swallowed (one line to stderr) so a listener can never change
the status or stop a run. Does not import paths.py.
"""
import importlib
import sys

LISTENERS = ("essay_log", "fill_stats")


def after(folder, job):
    for name in LISTENERS:
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        except Exception as e:  # a listener that fails on import is skipped too
            print(f"job_end: {name} failed to load: {type(e).__name__}", file=sys.stderr)
            continue
        try:
            fn = getattr(mod, "on_job_end", None)
            if fn:
                fn(folder, job)
        except Exception as e:
            print(f"job_end: {name} failed: {type(e).__name__}: {e}", file=sys.stderr)
