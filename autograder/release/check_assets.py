#!/usr/bin/env python3
"""Verify downloaded assets and safely stage the runtime for install tests."""
import argparse
import json
from pathlib import Path, PurePosixPath
import tarfile

from package import sha256


def check(directory, stage):
    files = {}
    for line in (directory / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        assert Path(name).name == name and name not in files, 'Unsafe or duplicate checksum filename'
        assert sha256(directory / name) == digest, f'Checksum differs: {name}'
        files[name] = digest
    assert set(files) == {p.name for p in directory.iterdir() if p.is_file()} - {'SHA256SUMS'}
    metadata = json.loads((directory / 'release-manifest.json').read_text())
    runtime = directory / f'ripes-cli-jobe-{metadata["ripes_commit"][:7]}.tar.gz'
    stage.mkdir(parents=True, exist_ok=True)
    assert not any(stage.iterdir()), 'Staging directory must be empty'
    with tarfile.open(runtime) as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            assert not name.is_absolute() and '..' not in name.parts and '\\' not in member.name, 'Unsafe tar member'
            target = stage / member.name
            assert target.resolve().is_relative_to(stage.resolve()), 'Unsafe tar member'
            assert member.isfile() and (member.name == 'usr/local/bin/ripes-cli' or
                                        member.name.startswith('opt/qt/')), 'Unexpected runtime member'
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, target.open('wb') as output:
                output.write(source.read())
            target.chmod(member.mode)
    installed_metadata = json.loads((stage / 'opt/qt/release-manifest.json').read_text())
    assert installed_metadata == metadata, 'Installed manifest differs'
    for name, digest in metadata['payload_sha256'].items():
        assert sha256(stage / name) == digest, f'Payload differs: {name}'
    print(f'Asset checks passed: {metadata["tag"]}, Ripes {metadata["ripes_commit"]}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--stage', type=Path, required=True)
    args = parser.parse_args()
    check(args.directory.resolve(), args.stage.resolve())
