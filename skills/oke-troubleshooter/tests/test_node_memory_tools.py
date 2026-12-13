"""Offline regression tests. No Kubernetes/OCI calls or real memory pressure."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


class Tools(unittest.TestCase):
    def test_inventory_paths_links_bounds_and_no_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root / 'bundle.zip', 'w') as archive:
                archive.writestr('../escape.txt', 'x')
                archive.writestr('C:\\escape.txt', 'x')
                archive.writestr('safe/kubelet.log', 'sample')
            with tarfile.open(root / 'bundle.tar.gz', 'w:gz') as archive:
                link = tarfile.TarInfo('link');link.type = tarfile.SYMTYPE;link.linkname = '/etc/passwd';archive.addfile(link)
                data = tarfile.TarInfo('safe.log');data.size = 1;archive.addfile(data, io.BytesIO(b'x'))
            (root / 'outside-link').symlink_to('/does-not-exist')
            before = sorted(root.iterdir())
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/archive_inventory.py'), str(root)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            out = json.loads(result.stdout);self.assertFalse(out['extracted'])
            self.assertEqual(before, sorted(root.iterdir()))
            rows = {Path(row['path']).name: row for row in out['files']}
            self.assertEqual([row['unsafe_path'] for row in rows['bundle.zip']['members']], [True, True, False])
            self.assertEqual(rows['bundle.tar.gz']['members'][0]['kind'], 'symlink')
            self.assertEqual(rows['outside-link']['kind'], 'symlink')
            self.assertTrue(all(row['role'] == 'unknown' for row in rows.values()))
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/archive_inventory.py'), str(root / 'bundle.zip'), '--max-members', '1'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout)['files'][0]['complete'])

    def test_corrupt_archive_does_not_hide_other_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp);(root / 'bad.zip').write_text('not zip');(root / 'good.txt').write_text('text')
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/archive_inventory.py'), str(root)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(len(json.loads(result.stdout)['files']), 2)

    def test_scope_exit137_duplicates_and_identity(self):
        events = module('runtime_events')
        self.assertEqual(events.labels('exit code 137'), ['exit_137_cause_unresolved'])
        self.assertEqual(events.labels('oom-kill:constraint=CONSTRAINT_MEMCG,task=python3'), ['cgroup_oom'])
        self.assertEqual(events.labels('oom-kill:constraint=CONSTRAINT_NONE,global_oom,task=agent'), ['global_oom'])
        self.assertEqual(events.labels('Eviction manager: must evict pod(s) to reclaim'), ['eviction_decision'])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'journal.jsonl'
            row = {'__REALTIME_TIMESTAMP': '1800000000000000', '_HOSTNAME': 'node-a', '_BOOT_ID': 'boot-a', 'MESSAGE': 'Memory cgroup out of memory: Killed process 42 (python3)'}
            path.write_text(json.dumps(row)+'\n'+json.dumps(row)+'\n')
            result = events.extract([path])
            self.assertEqual(len(result['events']), 2)
            self.assertTrue(all(row['host'] == 'node-a' and row['boot_id'] == 'boot-a' for row in result['events']))

    def test_timezones_unparsed_and_malformed_records(self):
        events = module('runtime_events')
        with self.assertRaises(ValueError):events.timestamp('2026-01-01T00:00:00')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'text.log'
            path.write_text('2026-01-01T01:00:00+0100 node crio.service: Watchdog timeout\n2026-01-01T00:00:00 node exit code 137\n{broken json\n')
            result = events.extract([path], events.timestamp('2026-01-01T00:00:00Z'), events.timestamp('2026-01-01T00:01:00Z'))
            self.assertEqual(result['events'][0]['utc'], '2026-01-01T00:00:00+00:00')
            self.assertEqual(len(result['undated_candidates']), 1)
            self.assertEqual(len(result['parse_errors']), 1)

    def test_allocator_dry_run_and_identity_guards_before_allocation(self):
        allocator = module('memory_pressure')
        args = ['memory_pressure.py', '--run-id', 'test-run', '--expected-node', 'test-node', '--expected-namespace', 'oke-memory-lab-test', '--target-mib', '16', '--step-mib', '16', '--duration-sec', '1']
        with patch.object(sys, 'argv', args+['--dry-run']), patch.object(allocator.mmap, 'mmap', side_effect=AssertionError('must not allocate')), patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(allocator.main(), 0)
            self.assertEqual(json.loads(output.getvalue())['allocated_bytes'], 0)
        with patch.object(sys, 'argv', args), patch.object(sys, 'platform', 'linux'), patch.dict(allocator.os.environ, {}, clear=True), patch.object(allocator.mmap, 'mmap', side_effect=AssertionError('must not allocate')), patch('sys.stderr', new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as raised:allocator.main()
            self.assertEqual(raised.exception.code, 1)
        with tempfile.TemporaryDirectory() as tmp:
            identity = Path(tmp) / 'namespace';identity.write_text('production')
            env = dict(OKE_LAB_RUN_ID='test-run', OKE_LAB_NODE='test-node', OKE_LAB_NAMESPACE='oke-memory-lab-test')
            with patch.object(sys, 'argv', args+['--namespace-file', str(identity)]), patch.object(sys, 'platform', 'linux'), patch.dict(allocator.os.environ, env, clear=True), patch.object(allocator.mmap, 'mmap', side_effect=AssertionError('must not allocate')), patch('sys.stderr', new_callable=io.StringIO):
                with self.assertRaises(SystemExit) as raised:allocator.main()
                self.assertEqual(raised.exception.code, 1)

    def test_collector_preserves_errors_and_cached_pid_on_timeout(self):
        collector = module('collect_node_memory')
        with patch.object(collector, 'read', return_value={'error': 'unavailable'}), patch.object(collector.subprocess, 'run', side_effect=subprocess.TimeoutExpired('systemctl', 3)), patch.object(collector.Path, 'exists', return_value=False):
            row = collector.sample(['crio.service'], ['system.slice'], 1, ['42'])
            self.assertTrue(row['services']['using_cached_pids'])
            self.assertEqual(row['services']['42']['status'], {'error': 'unavailable'})
            self.assertIn('cgroup_error', row)


if __name__ == '__main__':
    unittest.main()
