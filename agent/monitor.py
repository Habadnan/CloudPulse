"""Collect one network sample using the standard library and system ping."""

import argparse
from datetime import datetime, timezone
import json
import math
import os
import platform
import re
import subprocess
import sys
import time


def ping_check(host, count=4, timeout=10):
    """Return average RTT and packet loss; distinguish probe errors from loss."""
    result = {"target": host, "status": "error", "latency_ms": None,
              "packet_loss_percent": None}
    if platform.system() not in {"Darwin", "Linux"}:
        return {**result, "error": "Ping currently supports macOS and Linux."}
    try:
        process = subprocess.run(
            ["ping", "-n", "-c", str(count), "--", host],
            capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {**result, "error": str(exc)}
    # Permission/configuration failures must not look like an offline network.
    if process.stderr.strip():
        return {**result, "error": process.stderr.strip()}
    loss = re.search(r"([\d.]+)% packet loss", process.stdout)
    rtt = re.search(r"(?:round-trip|rtt).*?=\s*[\d.]+/([\d.]+)/", process.stdout)
    if not loss or process.returncode not in {0, 1, 2}:
        return {**result, "error": "Ping did not produce a valid summary."}
    result["packet_loss_percent"] = float(loss.group(1))
    result["latency_ms"] = float(rtt.group(1)) if rtt else None
    result["status"] = (
        "unreachable" if result["packet_loss_percent"] == 100
        else "degraded" if result["packet_loss_percent"] > 0 else "healthy"
    )
    return result


def dns_check(host, timeout=5):
    """Time the system resolver in a child process so lookup time is bounded."""
    script = (
        "import json,socket,sys,time; start=time.perf_counter(); "
        "addresses=sorted({r[4][0] for r in socket.getaddrinfo(sys.argv[1],None)}); "
        "print(json.dumps({'addresses':addresses,"
        "'resolution_ms':round((time.perf_counter()-start)*1000,3)}))"
    )
    result = {"target": host, "status": "error", "resolution_ms": None,
              "addresses": []}
    try:
        process = subprocess.run(
            [sys.executable, "-c", script, host], capture_output=True,
            text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {**result, "error": str(exc)}
    if process.returncode:
        return {**result, "error": process.stderr.strip().splitlines()[-1]
                if process.stderr.strip() else "DNS lookup failed."}
    return {**result, **json.loads(process.stdout), "status": "healthy"}


def positive_float(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite number greater than zero")
    return number


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return number


def target(value):
    if not value or value.startswith("-") or any(c.isspace() for c in value):
        raise argparse.ArgumentTypeError("must be a hostname or IP address")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--location", default="home")
    parser.add_argument("--ping-host", type=target, default="1.1.1.1")
    parser.add_argument("--dns-host", type=target, default="example.com")
    parser.add_argument("--count", type=positive_int, default=4)
    parser.add_argument("--timeout", type=positive_float, default=10,
                        help="total deadline in seconds for each check (default: 10)")
    parser.add_argument("--interval", type=positive_float,
                        help="repeat, waiting this many seconds after each sample")
    args = parser.parse_args()
    try:
        while True:
            sample = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "location": args.location,
                "ping": ping_check(args.ping_host, args.count, args.timeout),
                "dns": dns_check(args.dns_host, args.timeout),
            }
            print(json.dumps(sample, allow_nan=False), flush=True)
            if args.interval is None:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
