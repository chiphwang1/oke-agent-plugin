#!/usr/bin/env python3
"""Bounded anonymous-memory pressure workload for an isolated Kubernetes lab pod.
Dry run is portable. Real runs require Linux, an explicit lab run ID, and a
matching node identity supplied through the Kubernetes Downward API.
An external node-level stop mechanism is still required: a starved host may
not schedule this process promptly enough to honor its own deadline.
"""
import argparse
import datetime
import json
import mmap
import os
import signal
import sys
import time


def emit(event, **values):
    print(json.dumps(dict(event=event, utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                         monotonic=time.monotonic(), **values)), flush=True)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({'error': message}), file=sys.stderr)
        raise SystemExit(1)


def main():
    p = Parser(description=__doc__)
    p.add_argument('--run-id', required=True)
    p.add_argument('--expected-node', required=True)
    p.add_argument('--expected-namespace', required=True)
    p.add_argument('--namespace-file', default='/etc/oke-lab/namespace')
    p.add_argument('--target-mib', required=True, type=int)
    p.add_argument('--step-mib', type=int, default=32)
    p.add_argument('--interval-sec', type=float, default=5)
    p.add_argument('--duration-sec', required=True, type=int,
                   help='Total deadline including ramp and hold, maximum 10800 seconds')
    p.add_argument('--dry-run', action='store_true')
    args = p.parse_args()
    if not (1 <= args.target_mib <= 16384 and 1 <= args.step_mib <= args.target_mib
            and 0.1 <= args.interval_sec <= 60 and 1 <= args.duration_sec <= 10800):
        p.error('Invalid memory, interval or duration bounds')
    if args.dry_run:
        emit('dry-run', config=vars(args), allocated_bytes=0)
        return 0
    if sys.platform != 'linux':
        p.error('Real pressure runs are restricted to Linux lab pods')
    if os.environ.get('OKE_LAB_RUN_ID') != args.run_id:
        p.error('OKE_LAB_RUN_ID does not match')
    if os.environ.get('OKE_LAB_NODE') != args.expected_node:
        p.error('Downward API node name does not match the intended test node')
    if not args.expected_namespace.startswith('oke-memory-lab-'):
        p.error('Expected namespace must start with oke-memory-lab-')
    if os.environ.get('OKE_LAB_NAMESPACE') != args.expected_namespace:
        p.error('OKE_LAB_NAMESPACE does not match the intended test namespace')
    try:
        with open(args.namespace_file) as source:
            namespace = source.read().strip()
    except OSError:
        p.error('Downward API namespace identity file is missing or unreadable')
    if namespace != args.expected_namespace:
        p.error('Downward API namespace does not match the intended test namespace')
    stop = False
    def on_signal(signum, frame):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    blocks = []
    total = 0
    target = args.target_mib * 1024 * 1024
    step = args.step_mib * 1024 * 1024
    page = mmap.PAGESIZE
    deadline = time.monotonic() + args.duration_sec
    emit('start', config=vars(args), pid=os.getpid(), page_size=page)
    try:
        while not stop and time.monotonic() < deadline:
            if total < target:
                size = min(step, target - total)
                block = mmap.mmap(-1, size, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS,
                                  prot=mmap.PROT_READ | mmap.PROT_WRITE)
                blocks.append(block)
                for offset in range(0, size, page):
                    block[offset] = 1
                    if offset % (1024 * 1024) == 0 and (stop or time.monotonic() >= deadline):
                        break
                total += size
                emit('allocated', mapped_bytes=total)
            else:
                emit('holding', mapped_bytes=total)
            pause_until = min(time.monotonic() + args.interval_sec, deadline)
            while not stop and time.monotonic() < pause_until:
                time.sleep(min(0.2, max(0, pause_until - time.monotonic())))
    except (MemoryError, OSError) as exc:
        emit('allocation-failed', error=type(exc).__name__, detail=str(exc), mapped_bytes=total)
        return 1
    finally:
        for block in blocks:
            block.close()
        emit('released', mapped_bytes=0, stopped_by_signal=stop)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({'error': type(exc).__name__, 'detail': str(exc)}), file=sys.stderr)
        sys.exit(2)
