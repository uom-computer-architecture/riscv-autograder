#!/usr/bin/env python3
"""Exercise backup, overlay upgrade and complete rollback in a disposable tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile

from verify_runtime import verify


def extract(file, root):
    with tarfile.open(file) as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            if name.is_absolute() or '..' in name.parts or '\\' in member.name:
                raise ValueError('Unsafe backup/archive path')
            if member.isdir():
                continue
            if not member.isfile() or not (member.name == 'usr/local/bin/ripes-cli' or member.name.startswith('opt/qt/')):
                raise ValueError('Unexpected previous-runtime or backup member')
            target = root / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)
            target.chmod(member.mode)


def hashes(root):
    return {p.relative_to(root).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mode & 0o777)
            for p in root.rglob('*') if p.is_file()}


def basic_old_check(root):
    with tempfile.TemporaryDirectory() as temporary:
        source, output = Path(temporary) / 'old.s', Path(temporary) / 'result.json'
        source.write_text('li a0,7\nli a7,93\necall\n')
        env = {'HOME': temporary, 'QT_QPA_PLATFORM': 'offscreen',
               'LD_LIBRARY_PATH': str(root / 'opt/qt/lib'), 'QT_PLUGIN_PATH': str(root / 'opt/qt/plugins')}
        subprocess.run([str(root / 'usr/local/bin/ripes-cli'), '--mode', 'cli', '--t', 'asm',
                        '--src', str(source), '--proc', 'RV32_SS', '--json', '--all',
                        '--max-cycles', '500', '--output', str(output)], env=env, check=True,
                       capture_output=True, timeout=30)
        assert int(json.loads(output.read_text())['regs']['x10']) == 7


def check(candidate, previous=None):
    with tempfile.TemporaryDirectory(prefix='ripes-upgrade-') as directory:
        base = Path(directory)
        root = base / 'installed'
        if previous:
            extract(previous, root)
            basic_old_check(root)
        else:
            shutil.copytree(candidate, root)
            (root / 'opt/qt/prior-layout-marker').write_text('backup must restore this')
        before = hashes(root)
        backup = base / 'backup.tar.gz'
        # Use the documented GNU tar backup, preserving existing permissions;
        # release packaging intentionally normalises modes and is not a backup.
        subprocess.run(['tar', 'czf', str(backup), '-C', str(root),
                        'usr/local/bin/ripes-cli', 'opt/qt'], check=True)
        shutil.copytree(candidate, root, dirs_exist_ok=True)
        verify(root)
        # Match the documented rollback: quarantine the changed installation
        # before restoring, so newly introduced files/metadata cannot survive.
        root.rename(base / 'failed-installation')
        extract(backup, root)
        assert hashes(root) == before, 'Rollback did not restore exact files and permissions'
        basic_old_check(root)
        print('PASS upgrade and exact backup/restore:', previous.name if previous else 'prior-layout control')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True, help='Extracted candidate runtime')
    parser.add_argument('--previous', type=Path, help='Previously verified native tarball')
    args = parser.parse_args()
    check(args.candidate.resolve(), args.previous.resolve() if args.previous else None)
