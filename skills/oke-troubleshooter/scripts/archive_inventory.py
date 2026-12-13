#!/usr/bin/env python3
"""Inventory files and ZIP/TAR members without extraction or nested decompression."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tarfile
import zipfile


def unsafe_name(name):
    normalized = name.replace('\\', '/')
    path = PurePosixPath(normalized)
    return bool(path.parts) and (path.is_absolute() or '..' in path.parts or ':' in path.parts[0])


def purpose(name):
    lower = name.lower()
    if lower.endswith(('.zip', '.tar', '.tar.gz', '.tgz', '.tar.xz', '.tar.bz2')):
        return 'archive (nested members require separate inspection)'
    if lower.endswith(('.journal', '.journal~')):
        return 'binary systemd journal; compatible journalctl required'
    if 'pcp' in lower or lower.endswith(('.meta', '.index')):
        return 'possible PCP archive/metadata; confirm contents and units'
    if 'kubelet' in lower:
        return 'possible kubelet log/configuration'
    if 'crio' in lower or 'cri-o' in lower:
        return 'possible container-runtime evidence'
    return 'unclassified; inspect contents'


def member(name, size, kind):
    return dict(name=name, bytes=size, kind=kind, unsafe_path=bool(unsafe_name(name)),
                purpose_hint=purpose(name))


def inventory_file(path, limit, do_hash):
    result = dict(path=str(path), role='unknown', purpose_hint=purpose(path.name))
    if path.is_symlink():
        result.update(kind='symlink', inspected=False)
        return result
    if not path.is_file():
        raise ValueError('not a regular file; not opened')
    result.update(kind='file', bytes=path.stat().st_size)
    if do_hash:
        digest = hashlib.sha256()
        with path.open('rb') as source:
            for block in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(block)
        result['sha256'] = digest.hexdigest()
    lower = path.name.lower()
    is_tar = lower.endswith(('.tar', '.tar.gz', '.tgz', '.tar.xz', '.tar.bz2'))
    if lower.endswith('.zip'):
        result.update(archive='zip', members=[], complete=True)
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            result['member_count'] = len(infos)
            result['complete'] = len(infos) <= limit
            for item in infos[:limit]:
                kind = 'symlink' if stat.S_ISLNK(item.external_attr >> 16) else ('directory' if item.is_dir() else 'file')
                row = member(item.filename, item.file_size, kind)
                row.update(compressed_bytes=item.compress_size, encrypted=bool(item.flag_bits & 1))
                result['members'].append(row)
            if any(m['encrypted'] for m in result['members']):
                result['payload_note'] = 'Encrypted payloads not read; member metadata only'
    elif is_tar:
        result.update(archive='tar', members=[], complete=True)
        with tarfile.open(path, 'r|*') as archive:
            for index, item in enumerate(archive):
                if index >= limit:
                    result['complete'] = False
                    break
                kind = ('file' if item.isfile() else 'directory' if item.isdir() else
                        'symlink' if item.issym() else 'hardlink' if item.islnk() else 'special')
                result['members'].append(member(item.name, item.size, kind))
        result['listed_member_count'] = len(result['members'])
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({'error': message}), file=sys.stderr)
        raise SystemExit(1)


def main():
    parser = Parser(description=__doc__)
    parser.add_argument('inputs', nargs='+', type=Path)
    parser.add_argument('--max-members', type=int, default=10000)
    parser.add_argument('--no-hash', action='store_true')
    args = parser.parse_args()
    if args.max_members < 1:
        print(json.dumps({'error': 'max-members must be positive'}), file=sys.stderr)
        return 1
    files, errors, seen = [], [], set()
    for source in args.inputs:
        if not source.exists() and not source.is_symlink():
            errors.append({'path': str(source), 'error': 'not found'})
            continue
        candidates = [source]
        if source.is_dir() and not source.is_symlink():
            candidates = []
            for directory, dirs, names in os.walk(source, followlinks=False):
                for name in dirs + names:
                    path = Path(directory) / name
                    if path.is_symlink() or path.is_file():
                        candidates.append(path)
        for path in sorted(candidates):
            identity = str(path.absolute())
            if identity in seen:
                continue
            seen.add(identity)
            try:
                row = inventory_file(path, args.max_members, not args.no_hash)
                files.append(row)
                if row.get('complete') is False:
                    errors.append({'path': str(path), 'error': 'member listing truncated at configured bound'})
            except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
                files.append({'path': str(path), 'role': 'unknown', 'complete': False, 'error': str(exc)})
                errors.append({'path': str(path), 'error': str(exc)})
    print(json.dumps({'files': files, 'errors': errors, 'extracted': False,
                      'note': 'Purpose hints are filename guesses; roles, hosts and time windows require content evidence.'}, indent=2))
    if errors:
        print(json.dumps({'error': 'inventory incomplete', 'count': len(errors)}), file=sys.stderr)
    return 1 if errors else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({'error': type(exc).__name__, 'detail': str(exc)}), file=sys.stderr)
        sys.exit(2)
