#!/usr/bin/env python3
"""
Small load test for a running Runcify API (no dependencies).

    python tools/loadtest.py https://your-host/api/healthz/ --requests 500 --concurrency 20

Reports throughput and latency percentiles, and exits 1 if any request failed
or p95 exceeds --max-p95-ms.
"""

import argparse
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def hit(url, timeout):
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            response.read()
            ok = 200 <= response.status < 400
    except Exception:
        ok = False
    return ok, (time.perf_counter() - start) * 1000


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--max-p95-ms", type=float, default=1000)
    args = parser.parse_args()

    started = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as pool:
        results = list(pool.map(lambda _: hit(args.url, args.timeout), range(args.requests)))
    elapsed = time.perf_counter() - started
    times = sorted(t for _, t in results)
    failed = sum(1 for ok, _ in results if not ok)
    p = lambda q: times[min(len(times) - 1, int(len(times) * q))]  # noqa: E731
    print(f"{args.requests} requests, {args.concurrency} at a time, {elapsed:.1f}s ({args.requests / elapsed:.0f}/s)")
    print(f"failed {failed}  mean {statistics.mean(times):.0f}ms  p50 {p(.5):.0f}ms  p95 {p(.95):.0f}ms  p99 {p(.99):.0f}ms")
    sys.exit(1 if failed or p(.95) > args.max_p95_ms else 0)


if __name__ == "__main__":
    main()
