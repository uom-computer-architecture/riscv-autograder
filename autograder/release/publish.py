#!/usr/bin/env python3
"""Publish a verified stable tag, without overwriting a published release."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

from package import sha256


def gh(*args):
    return subprocess.check_output(['gh', *args], text=True).strip()


def tag_commit(repo, tag):
    data = json.loads(gh('api', f'repos/{repo}/git/ref/tags/{tag}'))['object']
    while data['type'] == 'tag':
        data = json.loads(gh('api', f'repos/{repo}/git/tags/{data["sha"]}'))['object']
    if data['type'] != 'commit':
        raise ValueError('Release tag does not resolve to a commit')
    return data['sha']


def publish(directory, repo, tag):
    if not re.fullmatch(r'v\d+\.\d+\.\d+', tag):
        raise ValueError('Only stable vX.Y.Z tags can publish Latest')
    manifest = json.loads((directory / 'release-manifest.json').read_text())
    if manifest['tag'] != tag or manifest['autograder_commit'] != tag_commit(repo, tag):
        raise ValueError('Artifact tag/source differs from the existing repository tag')
    listed = {}
    for line in (directory / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        if Path(name).name != name or name in listed:
            raise ValueError('Unsafe/duplicate checksum filename')
        listed[name] = digest
        if sha256(directory / name) != digest:
            raise ValueError(f'Artifact checksum mismatch: {name}')
    actual = {p.name for p in directory.iterdir() if p.is_file()} - {'SHA256SUMS'}
    if actual != set(listed):
        raise ValueError('Release has unlisted or missing files')
    if any(p.stat().st_size >= 2 * 1024**3 for p in directory.iterdir() if p.is_file()):
        raise ValueError('Release asset exceeds GitHub size limit')
    result = subprocess.run(['gh', 'api', f'repos/{repo}/releases/tags/{tag}'], capture_output=True, text=True)
    if result.returncode == 0:
        release = json.loads(result.stdout)
        if not release['draft']:
            raise ValueError('This version is already published; create a new version tag')
        # Refuse mixing files from a different source in a resumed draft.
        if release['target_commitish'] not in (manifest['autograder_commit'], tag):
            raise ValueError('Existing draft targets another source revision')
    elif 'HTTP 404' in result.stderr:
        gh('release', 'create', tag, '--repo', repo, '--verify-tag', '--draft',
           '--target', manifest['autograder_commit'], '--title', f'RISC-V autograder {tag}')
    else:
        raise RuntimeError(f'Cannot inspect existing release: {result.stderr}')
    runtime = f'ripes-cli-jobe-{manifest["ripes_commit"][:7]}.tar.gz'
    notes = (f'Native Jobe delivery for Ubuntu 22.04+ x86-64. Ripes `{manifest["ripes_commit"]}`; '
             f'auto-grader `{manifest["autograder_commit"]}`; Qt `{manifest["qt_version"]}`.\n\n'
             f'IT: download **readme.txt**, **{runtime}**, **verify.sh**, and **SHA256SUMS**. '
             'Follow readme.txt to back up, upgrade the existing installation and verify the actual sandbox.\n\n'
             f'Moodle administrators: use **moodle-integration-{tag}.tar.gz** for matching prototype/support files '
             'and compatible CodeRunner patches; update the existing prototype in place.\n\n'
             'Matching sources, license notices and the release manifest are attached. '
             'GitHub\'s automatic Source code archives are not the compiled runtime. '
             'No production deployment or historical regrade is performed by this workflow.\n')
    notes_file = directory.parent / 'release-notes.txt'
    notes_file.write_text(notes)
    gh('release', 'edit', tag, '--repo', repo, '--notes-file', str(notes_file))
    files = sorted(str(p) for p in directory.iterdir() if p.is_file())
    gh('release', 'upload', tag, *files, '--repo', repo, '--clobber')
    # Uploads only replace files in a draft. Publication occurs last, after all
    # build/install/sandbox jobs succeeded, compatible with immutable releases.
    gh('release', 'edit', tag, '--repo', repo, '--draft=false', '--latest')
    print(f'Published {repo} {tag}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY'))
    args = parser.parse_args()
    if not args.repo:
        parser.error('--repo or GITHUB_REPOSITORY is required')
    publish(args.directory.resolve(), args.repo, args.tag)
