"""Standalone local agent: probes the LAN and sends telemetry to CloudPulse."""
import argparse
from datetime import datetime, timezone
import fcntl
from queue import SimpleQueue
import signal
from pathlib import Path
import threading
import time
from uuid import uuid4
from functools import partial
from cloudpulse.credentials import read_agent, validate_api_url

from agent.discovery import discover
from agent.monitor import dns_check, ping_check, positive_float, target
from agent.transport import Outbox, request, upload_loop


def run_workers(workers, stop):
    """Stop on signals/failure, then wait for active work to finish enqueueing.

    Uploads need not drain: committed events remain for the next start. SIGKILL,
    power failure, or a failed disk write cannot preserve an unfinished sample.
    """
    failures = SimpleQueue()

    def guarded(worker):
        try:
            worker()
            if not stop.is_set():
                raise RuntimeError('Agent worker exited unexpectedly')
        except BaseException as exc:
            failures.put(exc)
            stop.set()

    previous = {}
    threads = []
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, lambda signum, frame: stop.set())
        for worker in workers:
            thread = threading.Thread(target=guarded, args=(worker,), daemon=False)
            thread.start()
            threads.append(thread)
        stop.wait()
    finally:
        stop.set()
        # Do not abandon active probes or SQLite commits after a one-second join.
        for thread in threads:
            thread.join()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    if not failures.empty():
        failure = failures.get()
        raise RuntimeError(f'Agent worker failed: {failure}') from failure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', type=validate_api_url, help='Must match the enrolled API URL')
    parser.add_argument('--credentials', type=Path, default=Path(__file__).parent / 'data/credentials.json')
    parser.add_argument('--location', help='Optional check against the operator-assigned location')
    parser.add_argument('--ping-host', type=target, default='1.1.1.1')
    parser.add_argument('--dns-host', type=target, default='example.com')
    parser.add_argument('--interval', type=positive_float, default=30)
    parser.add_argument('--outbox', type=Path, default=Path(__file__).parent / 'data/outbox.sqlite3')
    parser.add_argument('--no-devices', action='store_true', help='Disable macOS device discovery')
    args = parser.parse_args()
    credentials = read_agent(args.credentials)
    if args.api_url is not None and args.api_url != credentials['api_url']:
        parser.error('--api-url must match the enrollment; use separate credentials and outbox for another API')
    if args.location is not None and args.location != credentials['location']:
        parser.error('--location must match the operator-assigned location')
    args.api_url = credentials['api_url']
    args.location = credentials['location']
    signed_request = partial(request, token=credentials['token'])
    if not 1 <= args.interval <= 86400:
        parser.error('--interval must be between 1 and 86400 seconds')
    args.outbox.parent.mkdir(parents=True, exist_ok=True)
    lock = args.outbox.with_suffix('.lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error('An agent is already using this outbox')
    outbox = Outbox(args.outbox, credentials['agent_id'], args.api_url)
    stop = threading.Event()

    def envelope():
        return dict(event_id=str(uuid4()), location=args.location, ping_host=args.ping_host,
                    dns_host=args.dns_host, interval=args.interval)

    def metrics():
        while not stop.is_set():
            started = time.monotonic()
            ping = ping_check(args.ping_host, count=4, timeout=10)
            dns = dns_check(args.dns_host, timeout=5)
            outbox.put('/api/v1/metrics', {**envelope(),
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'ping': ping, 'dns': dns, 'interrupted': time.monotonic()-started > 20})
            stop.wait(args.interval)

    def devices():
        next_scan = 0
        handled = None
        while not stop.is_set():
            requested = None
            try:
                requested = signed_request(args.api_url, '/api/v1/agent/commands')['scan_request']
            except Exception:
                pass  # Collection continues even if the API is down.
            if stop.is_set():
                break
            if time.monotonic() >= next_scan or (requested is not None and requested != handled):
                event = {**envelope(), 'request_id': requested}
                try:
                    if args.no_devices:
                        raise RuntimeError('Device discovery is disabled on this agent.')
                    event['scan'] = discover()
                except Exception as exc:
                    event['error'] = str(exc)[:4000]
                outbox.put('/api/v1/devices', event)
                handled = requested
                next_scan = time.monotonic() + 120
            stop.wait(5)

    def heartbeat():
        while not stop.is_set():
            try:
                signed_request(args.api_url, '/api/v1/heartbeat', {})
            except Exception:
                print('Heartbeat unavailable; retrying in 30 seconds.', flush=True)
            stop.wait(30)

    print(f'CloudPulse agent → {args.api_url}. Ctrl+C to stop; unsent events remain on disk.', flush=True)
    try:
        run_workers([metrics, devices, heartbeat, lambda: upload_loop(outbox, args.api_url, stop, signed_request)], stop)
    finally:
        lock.close()


if __name__ == '__main__':
    main()
