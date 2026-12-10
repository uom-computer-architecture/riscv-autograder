#!/usr/bin/env python3
"""Writable, exact source snapshot for Ripes' in-source version generator."""
from pathlib import Path
import subprocess
import sys


def snapshot(source, destination):
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if not (destination / '.git').exists():
        subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', str(source), str(destination)], check=True)
        subprocess.run(['git', '-C', str(destination), 'checkout', '--quiet', '--detach', revision], check=True)
    actual = subprocess.check_output(['git', '-C', str(destination), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != revision:
        raise RuntimeError('Build source snapshot has another revision; use a new build directory')
    subprocess.run(['git', '-C', str(destination), 'diff', '--quiet', 'HEAD'], check=True)
    entries = subprocess.check_output(['git', '-C', str(source), 'ls-files', '--stage', '-z']).split(b'\0')
    for entry in entries:
        if entry.startswith(b'160000 '):
            relative = Path(entry.split(b'\t', 1)[1].decode())
            snapshot(source / relative, destination / relative)


if __name__ == '__main__':
    snapshot(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
