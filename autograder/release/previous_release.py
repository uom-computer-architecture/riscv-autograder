#!/usr/bin/env python3
"""Fetch the previous runtime with GitHub authentication and verify its hash."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

from package import sha256


def download(repo, directory):
    directory.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(['gh', 'api', f'repos/{repo}/releases/latest'], capture_output=True, text=True)
    if result.returncode:
        if 'HTTP 404' in result.stderr:
            print('No previous published release: exercise the prior-layout backup/restore control')
            return
        raise RuntimeError(result.stderr)
    release = json.loads(result.stdout)
    runtimes = [a for a in release['assets'] if re.fullmatch(r'ripes-cli-jobe-[a-f0-9]{7}\.tar\.gz', a['name'])]
    sums = [a for a in release['assets'] if a['name'] == 'SHA256SUMS']
    if len(runtimes) != 1 or len(sums) != 1:
        raise RuntimeError('Previous release does not have one compatible runtime and checksums')
    for asset in [*runtimes, *sums]:
        # Browser download URLs require a separate authenticated session for
        # private repositories. Use gh's existing API credentials for both
        # metadata and asset bytes; never skip the real upgrade on failure.
        with (directory / asset['name']).open('wb') as output:
            result = subprocess.run(['gh', 'api', f'repos/{repo}/releases/assets/{asset["id"]}',
                                     '-H', 'Accept: application/octet-stream'],
                                    stdout=output, stderr=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError(f'Cannot download previous release asset: {asset["name"]}: '
                               + result.stderr.decode(errors='replace'))
    entries = dict(line.split('  ', 1)[::-1] for line in (directory / 'SHA256SUMS').read_text().splitlines())
    runtime = directory / runtimes[0]['name']
    if entries.get(runtime.name) != sha256(runtime):
        raise ValueError('Previous runtime checksum mismatch')
    print(f'Previous release downloaded and verified: {release["tag_name"]}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY'), required=not os.environ.get('GITHUB_REPOSITORY'))
    args = parser.parse_args()
    download(args.repo, args.directory)
