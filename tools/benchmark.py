"""Synthetic parser, thermal eligibility and solver benchmark. No network or database."""
from pathlib import Path
import hashlib
import io
import json
import math
import os
import platform
import resource
import statistics
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
for name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[name] = "1"
import numpy as np
from lab.intake import UEV, inspect_scan
from tools.intake_fixtures import manifest

SIZES = (1_601, 100_000, 1_000_000)


def generate(n: int) -> tuple[bytes, bytes]:
    # Logistic step measured with a synthetic 8 mK kernel. No refit.
    stream = io.BytesIO()
    stream.write(b"offset_uev,t_norm,r_norm\n")
    for i in range(n):
        x = -40 + 80 * i / (n - 1)
        t = 1 / (1 + math.exp(-2 * (x - .5)))
        r = 1 / (1 + math.exp(-2 * (x - 1.1)))
        stream.write(f"{x * UEV:.17g},{t:.17g},{r:.17g}\n".encode())
    data = stream.getvalue()
    return data, json.dumps(manifest(f"bench-{n}", data, n), sort_keys=True).encode()


def run(n: int):
    if n not in SIZES:
        raise ValueError(n)
    data, meta = generate(n)
    from lab.physics import analyze
    timings, fits, total = [], [], []
    for _ in range(3):
        t0 = time.perf_counter()
        report, samples = inspect_scan(data, meta)
        t1 = time.perf_counter()
        timings.append(t1 - t0)
        if report["outcome"] != "ready" or samples.shape != (n, 3):
            raise RuntimeError(report["reason"])
        result = analyze(samples, report["error_abs"], direction=report["metadata"]["direction"])
        t2 = time.perf_counter()
        fits.append(t2 - t1)
        total.append(t2 - t0)
        outcome = result["outcome"]
        if outcome != "model-supported":
            raise RuntimeError(result["reason"])
        del samples, result
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    mib = rss / (1024**2 if platform.system() == "Darwin" else 1024)
    print(f"{n:,} rows • {len(data):,} bytes • {outcome} • {mib:.2f} MiB peak RSS")
    for label, values in [("intake", timings), ("solver", fits), ("total", total)]:
        print(f"  {label:6} median {statistics.median(values):.5f} s • trials", ", ".join(f"{x:.5f}" for x in values))
    print("  raw SHA-256", hashlib.sha256(data).hexdigest())


def main():
    cpu = platform.processor()
    if Path("/proc/cpuinfo").exists():
        cpu = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                    if s.startswith("model name")), cpu)
    print("Private transport workbench • synthetic eligibility and solver")
    print(cpu, "• logical CPUs visible", os.cpu_count())
    print(platform.platform(), "• Python", platform.python_version(), "• NumPy", np.__version__)
    from importlib.metadata import version
    print("SciPy", version("scipy"), "• BLAS and OpenMP thread limits set to 1")
    for name in ("intake", "physics"):
        print(name, "source SHA-256", hashlib.sha256((BASE / f"lab/{name}.py").read_bytes()).hexdigest())
    print("Fresh process per size. Three wall times each, raw bytes and metadata already in memory.")
    print("Peak RSS includes interpreter and fixture generation. No API, storage, job startup or PDF time.")
    print("Synthetic asymmetric DC steps with 0.0005 absolute error. First solve includes cold quadrature caches.", flush=True)
    for n in SIZES:
        subprocess.run([sys.executable, __file__, str(n)], check=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        run(int(sys.argv[1]))
