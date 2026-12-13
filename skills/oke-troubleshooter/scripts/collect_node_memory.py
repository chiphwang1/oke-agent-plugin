#!/usr/bin/env python3
"""Read-only bounded Linux host sampler. JSONL stdout; no remote execution/install.
Some process evidence needs root. Record unavailable fields instead of hiding gaps.
"""
import argparse
from datetime import datetime, timezone
import itertools
import json
from pathlib import Path, PurePosixPath
import re
import socket
import subprocess
import sys
import time


def read(path):
    try:
        with Path(path).open() as source:
            value = source.read(1024 * 1024 + 1)
        if len(value) > 1024 * 1024:
            return {'error': 'field exceeds 1 MiB read bound'}
        return value
    except OSError as exc:
        return {'error': str(exc)}


def sample(services, cgroups, max_scopes, cached_pids):
    row = {'utc': datetime.now(timezone.utc).isoformat(), 'monotonic': time.monotonic(),
           'host': socket.gethostname(), 'boot_id': read('/proc/sys/kernel/random/boot_id'),
           'cgroups': {}, 'services': {}, 'pod_scopes': {}}
    for name in ('uptime', 'meminfo', 'vmstat', 'diskstats', 'loadavg'):
        row[name] = read('/proc/' + name)
    row['psi'] = {name: read('/proc/pressure/' + name) for name in ('memory', 'io', 'cpu')}
    root = Path('/sys/fs/cgroup')
    if not (root / 'cgroup.controllers').exists():
        row['cgroup_error'] = 'cgroup v2 hierarchy unavailable; adapt collection for v1'
    else:
        for group in cgroups:
            row['cgroups'][group] = {name: read(root / group / name) for name in
                ('memory.current', 'memory.min', 'memory.low', 'memory.max', 'memory.events', 'memory.stat')}
        scopes = list(itertools.islice((root / 'kubepods.slice').glob('*/*/crio-*.scope'), max_scopes + 1))
        row['pod_scopes_truncated'] = len(scopes) > max_scopes
        for scope in scopes[:max_scopes]:
            row['pod_scopes'][str(scope.relative_to(root))] = {name: read(scope / name) for name in
                ('memory.current', 'memory.max', 'memory.events', 'cpu.stat', 'cpu.max')}
    try:
        result = subprocess.run(['systemctl', 'show', *services, '-p', 'Id', '-p', 'MainPID',
            '-p', 'ActiveState', '-p', 'SubState', '-p', 'Result', '-p', 'NRestarts',
            '-p', 'StateChangeTimestampMonotonic'], capture_output=True, text=True, timeout=3)
        row['services'].update(systemctl=result.stdout, returncode=result.returncode, stderr=result.stderr)
        if result.returncode == 0:
            cached_pids[:] = [line.split('=', 1)[1] for line in result.stdout.splitlines()
                             if re.fullmatch(r'MainPID=[1-9][0-9]*', line)]
        else:
            row['services']['using_cached_pids'] = True
    except (subprocess.TimeoutExpired, OSError) as exc:
        row['services'].update(error=str(exc), using_cached_pids=True)
    for pid in cached_pids:
        row['services'][pid] = {name: read('/proc/' + pid + '/' + name)
                                for name in ('status', 'wchan', 'stat', 'stack')}
    return row


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({'error': message}), file=sys.stderr)
        raise SystemExit(1)


def main():
    parser = Parser(description=__doc__)
    parser.add_argument('--duration-sec', type=float, required=True)
    parser.add_argument('--interval-sec', type=float, default=5)
    parser.add_argument('--service', action='append')
    parser.add_argument('--cgroup', action='append')
    parser.add_argument('--max-scopes', type=int, default=1000)
    args = parser.parse_args()
    if sys.platform != 'linux':
        print(json.dumps({'error': 'Linux host required'}), file=sys.stderr)
        return 1
    services = args.service or ['crio.service', 'kubelet.service']
    cgroups = args.cgroup or ['system.slice', 'system.slice/crio.service', 'system.slice/kubelet.service', 'kubepods.slice']
    if (not 0 < args.duration_sec <= 10800 or not 0.1 <= args.interval_sec <= 60
        or not 1 <= args.max_scopes <= 10000
        or any(not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*', name) for name in services)
        or any(PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts for name in cgroups)):
        print(json.dumps({'error': 'invalid sampling bounds or service/cgroup names'}), file=sys.stderr)
        return 1
    deadline = time.monotonic() + args.duration_sec
    cached_pids = []
    while time.monotonic() < deadline:
        begin = time.monotonic()
        print(json.dumps(sample(services, cgroups, args.max_scopes, cached_pids)), flush=True)
        time.sleep(max(0, min(deadline - time.monotonic(), args.interval_sec - (time.monotonic() - begin))))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({'error': type(exc).__name__, 'detail': str(exc)}), file=sys.stderr)
        sys.exit(2)
