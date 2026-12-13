#!/usr/bin/env python3
"""Extract candidate runtime/memory events from journal JSONL or ISO-prefixed text.
No automatic causal diagnosis or cross-host recovery-interval calculation is made.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

ISO = re.compile(r'^\s*(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?)')


def timestamp(value):
    # Python 3.9 (common on operator hosts) needs a colon in timezone offsets.
    value = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', value.replace('Z', '+00:00'))
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError('timezone required')
    return parsed.astimezone(timezone.utc)


def labels(message):
    lower = message.lower()
    signals = []
    if 'oom-kill:' in lower:
        if 'constraint=constraint_memcg' in lower:
            signals.append('cgroup_oom')
        elif 'global_oom' in lower or 'constraint=constraint_none' in lower:
            signals.append('global_oom')
        else:
            signals.append('oom_scope_unresolved')
    if 'killed process ' in lower:
        signals.append('oom_victim_record' if 'out of memory' in lower else 'process_kill_record')
    if 'invoked oom-killer' in lower:
        signals.append('oom_invocation_scope_unresolved')
    if 'watchdog timeout' in lower:
        signals.append('watchdog_timeout')
    if 'signal sigabrt' in lower:
        signals.append('sigabrt_logged')
    if 'stop-sigabrt' in lower and 'timed out' in lower:
        signals.append('abort_stop_timeout')
    if 'main process exited' in lower:
        signals.append('service_process_exit')
    if 'started container runtime' in lower:
        signals.append('runtime_active')
    if 'nodenotready' in lower or 'node became not ready' in lower:
        signals.append('node_not_ready')
    elif 'nodeready' in lower or 'node became ready' in lower:
        signals.append('node_ready')
    if 'pleg is not healthy' in lower:
        signals.append('pleg_unhealthy')
    if 'must evict pod' in lower or 'pods ranked for eviction' in lower:
        signals.append('eviction_decision')
    if 'evicted' in lower:
        signals.append('eviction_mention_requires_confirmation')
    if 'exitcode=137' in lower or 'exit code 137' in lower or 'exitcode": 137' in lower:
        signals.append('exit_137_cause_unresolved')
    return signals


def extract(paths, start=None, end=None):
    events, undated, errors = [], [], []
    lines_read = 0
    for path in paths:
        with Path(path).open(encoding='utf-8', errors='strict') as source:
            for line_number, line in enumerate(source, 1):
                lines_read += 1
                if not line.strip():
                    continue
                record, message, when = {}, line.rstrip(), None
                if line.lstrip().startswith('{'):
                    try:
                        record = json.loads(line)
                        if not isinstance(record, dict) or not isinstance(record.get('MESSAGE'), str):
                            raise ValueError('expected journal object with string MESSAGE')
                        message = record['MESSAGE']
                        raw_time = record.get('__REALTIME_TIMESTAMP')
                        if raw_time is not None:
                            when = datetime.fromtimestamp(int(raw_time) / 1000000, timezone.utc)
                    except (ValueError, TypeError, OverflowError, OSError) as exc:
                        errors.append({'source': str(path), 'line': line_number, 'error': str(exc)})
                else:
                    match = ISO.match(line)
                    if match:
                        try:
                            when = timestamp(match.group(1))
                        except ValueError:
                            pass
                tags = labels(message)
                if not tags:
                    continue
                item = dict(source=str(path), line=line_number, utc=when.isoformat() if when else None,
                            host=record.get('_HOSTNAME'), boot_id=record.get('_BOOT_ID'),
                            monotonic_usec=record.get('__MONOTONIC_TIMESTAMP'),
                            unit=record.get('_SYSTEMD_UNIT'), signals=tags, message=message)
                if when is None:
                    undated.append(item)
                elif (start is None or when >= start) and (end is None or when <= end):
                    events.append(item)
    events.sort(key=lambda item: item['utc'])
    return dict(events=events, undated_candidates=undated, parse_errors=errors, lines_read=lines_read,
                note='Candidate signals, not a diagnosis. Duplicates retained; group by host/boot before calculating intervals. No matching event does not establish absence.')


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({'error': message}), file=sys.stderr)
        raise SystemExit(1)


def main():
    parser = Parser(description=__doc__)
    parser.add_argument('inputs', nargs='+', type=Path)
    parser.add_argument('--start')
    parser.add_argument('--end')
    args = parser.parse_args()
    try:
        start, end = timestamp(args.start) if args.start else None, timestamp(args.end) if args.end else None
        if start and end and end < start:
            raise ValueError('end must not precede start')
        result = extract(args.inputs, start, end)
    except (OSError, ValueError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    if result['parse_errors'] or result['undated_candidates']:
        print(json.dumps({'error': 'partial parse; inspect parse_errors and undated_candidates'}), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({'error': type(exc).__name__, 'detail': str(exc)}), file=sys.stderr)
        sys.exit(2)
