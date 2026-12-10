#!/usr/bin/env python3
"""Create the previous native Jobe handover from a tested Ubuntu 22.04 build."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


def integration_files():
    """Select tracked engine files and reviewed synthetic fixtures only."""
    import sys
    sys.path.insert(0, str(ROOT / 'scripts'))
    from check_publication import EXAMPLES, inspect
    names = subprocess.check_output(['git', '-C', str(ROOT.parent), 'ls-files', '-z']).decode().split('\0')
    for name in names:
        if not name.startswith('autograder/'):
            continue
        relative = name.removeprefix('autograder/')
        path = ROOT / relative
        include = any(relative.startswith(directory + '/') for directory in
                      ('harness', 'moodle/patches', 'release', 'scripts'))
        include = include and path.suffix in ('.py', '.sh', '.s', '.json', '.txt', '.patch', '.md')
        include = include or relative in ('moodle/prototype_riscv_ripes.xml', 'moodle/demo_questions.xml',
                                          'moodle/template_riscv_ripes.py', 'moodle/patches/coderunner-revision')
        include = include or (relative.startswith('exercises/') and relative.split('/')[1] in EXAMPLES
                              and path.suffix in ('.s', '.json', '.md'))
        if include:
            inspect(name, path.read_bytes())
            yield path


def command(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def sha256(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hash_stream(file)


def hash_stream(file):
    digest = hashlib.sha256()
    for block in iter(lambda: file.read(1024 * 1024), b''):
        digest.update(block)
    return digest.hexdigest()


def archive(tree, output):
    # Explicit root-relative members, root ownership, no host user identifiers.
    with tarfile.open(output, 'w:gz') as tar:
        for path in sorted(tree.rglob('*')):
            if path.is_dir():
                continue
            info = tar.gettarinfo(str(path), arcname=path.relative_to(tree).as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = 'root'
            info.mtime = 0
            info.mode = 0o755 if os.access(path, os.X_OK) and not path.is_symlink() else 0o644
            if info.isreg():
                with path.open('rb') as file:
                    tar.addfile(info, file)
            else:
                tar.addfile(info)


def export_git(repo, destination):
    """Export only tracked files, recursively including pinned submodules."""
    entries = subprocess.check_output(['git', '-C', str(repo), 'ls-files', '--stage', '-z']).split(b'\0')
    for entry in entries:
        if not entry:
            continue
        metadata, name = entry.split(b'\t', 1)
        relative = Path(os.fsdecode(name))
        source, target = repo / relative, destination / relative
        if metadata.startswith(b'160000 '):
            export_git(source, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_symlink():
                target.symlink_to(os.readlink(source))
            else:
                shutil.copy2(source, target)


def runtime_closure(binary, qt, stage):
    versions = command('readelf', '--version-info', str(binary))
    required_glibc = [tuple(map(int, v.split('.'))) for v in re.findall(r'GLIBC_(\d+\.\d+)', versions)]
    if required_glibc and max(required_glibc) > (2, 35):
        raise RuntimeError('Binary requires newer glibc than Ubuntu 22.04; rebuild on 22.04')
    target = stage / 'usr/local/bin/ripes-cli'
    target.parent.mkdir(parents=True)
    shutil.copy2(binary, target)
    subprocess.run(['strip', '--strip-unneeded', str(target)], check=True)
    target.chmod(0o755)
    plugins = stage / 'opt/qt/plugins/platforms'
    plugins.mkdir(parents=True)
    shutil.copy2(qt / 'plugins/platforms/libqoffscreen.so', plugins / 'libqoffscreen.so')
    libraries = stage / 'opt/qt/lib'
    libraries.mkdir(parents=True)
    env = {**os.environ, 'LD_LIBRARY_PATH': str(qt / 'lib')}
    for elf in (binary, qt / 'plugins/platforms/libqoffscreen.so'):
        output = command('/usr/bin/ldd', str(elf), env=env)
        if 'not found' in output:
            raise RuntimeError(output)
        for soname, file in re.findall(r'^\s*(\S+)\s+=>\s+(\S+)\s+\(', output, re.M):
            path = Path(file)
            if path.resolve().is_relative_to(qt.resolve()):
                shutil.copyfile(path, libraries / soname)
    # Fail closed if we accidentally pick distro Qt or omit the bundled ICU.
    for name in ('libQt6Core.so.6', 'libQt6Gui.so.6', 'libQt6Widgets.so.6',
                 'libQt6Charts.so.6', 'libicuuc.so.73', 'libicui18n.so.73', 'libicudata.so.73'):
        if not (libraries / name).is_file():
            raise RuntimeError(f'Missing required bundled library: {name}')


def download_sources(output, cache):
    cache.mkdir(parents=True, exist_ok=True)
    descriptions = json.loads((HERE / 'sources.json').read_text())
    for item in descriptions:
        cached = cache / item['name']
        if not cached.exists() or sha256(cached) != item['sha256']:
            temporary = cached.with_suffix(cached.suffix + '.partial')
            print('Downloading corresponding source:', item['name'], flush=True)
            with urllib.request.urlopen(item['url'], timeout=120) as response, temporary.open('wb') as file:
                shutil.copyfileobj(response, file)
            if sha256(temporary) != item['sha256']:
                raise RuntimeError(f'Source checksum mismatch: {item["name"]}')
            temporary.replace(cached)
        shutil.copyfile(cached, output / item['name'])
    return descriptions


def licenses_from_sources(output, destination):
    destination.mkdir(parents=True, exist_ok=True)
    # Preserve official notices for Qt modules and bundled ICU, without extracting
    # arbitrary archive paths or copying the entire source tree into the runtime.
    for name in ('qt-everywhere-src-6.10.3.tar.xz', 'icu4c-73_2-src.tgz'):
        with tarfile.open(output / name) as tar:
            for member in tar:
                if not member.isfile():
                    continue
                parts = Path(member.name).parts
                leaf = parts[-1].lower()
                if 'licenses' in (p.lower() for p in parts) or leaf.startswith(('license', 'copying')):
                    target = destination / name.split('.')[0] / Path(*parts[1:])
                    if not target.resolve().is_relative_to(destination.resolve()):
                        raise RuntimeError('Unsafe license archive member')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as source, target.open('wb') as file:
                        shutil.copyfileobj(source, file)


def validate_prototype():
    files = ET.parse(ROOT / 'moodle/prototype_riscv_ripes.xml').getroot().findall('.//file')
    expected = {'runner.py', 'ripes_invoke.py', 'checks.py'}
    if {f.attrib['name'] for f in files} != expected:
        raise RuntimeError('Unexpected prototype support files')
    for file in files:
        if base64.b64decode(file.text) != (ROOT / 'harness' / file.attrib['name']).read_bytes():
            raise RuntimeError(f'Embedded harness differs: {file.attrib["name"]}')


def package(build, qt, output, cache, tag):
    repo = ROOT.parent
    ripes = ROOT / 'ripes-src'
    revision = command('git', '-C', str(ripes), 'rev-parse', 'HEAD')
    parent = command('git', '-C', str(repo), 'rev-parse', 'HEAD')
    expected = command('git', '-C', str(repo), 'ls-tree', 'HEAD', 'autograder/ripes-src').split()[2]
    if revision != expected:
        raise RuntimeError('Ripes source does not match the parent gitlink')
    subprocess.run(['git', '-C', str(ripes), 'diff', '--exit-code', 'HEAD'], check=True)
    if not re.fullmatch(r'(v\d+\.\d+\.\d+|ci-[A-Za-z0-9._-]+)', tag):
        raise ValueError('Use a stable vX.Y.Z tag or a ci- preview name')
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise RuntimeError('Output directory must be empty; do not mix release versions')
    validate_prototype()
    sources = download_sources(output, cache)
    with tempfile.TemporaryDirectory(prefix='ripes-package-') as temporary:
        workspace = Path(temporary)
        runtime, integration, source_tree = (workspace / name for name in ('runtime', 'integration', 'source'))
        runtime_closure(build / 'Ripes', qt, runtime)
        notices = runtime / 'opt/qt/licenses'
        licenses_from_sources(output, notices)
        shutil.copyfile(ripes / 'LICENSE', notices / 'Ripes-MIT.txt')
        shutil.copyfile(repo / 'LICENSE', notices / 'grader-MIT.txt')
        (notices / 'README.txt').write_text((HERE / 'THIRD-PARTY-NOTICES.txt').read_text())
        manifest = {
            'schema_version': 1, 'tag': tag, 'autograder_commit': parent, 'ripes_commit': revision,
            'qt_version': '6.10.3', 'architecture': 'x86_64', 'minimum_ubuntu': '22.04',
            'coderunner_commit': (ROOT / 'moodle/patches/coderunner-revision').read_text().strip(),
            'compiler': command('g++-11', '--version').splitlines()[0],
            'submodules': command('git', '-C', str(ripes), 'submodule', 'status', '--recursive').splitlines(),
            'corresponding_sources': sources,
            'build_dependencies': {p.name: command('git', '-C', str(p), 'rev-parse', 'HEAD')
                                   for p in sorted((build / '_deps').glob('*-src'))},
            'payload_sha256': {p.relative_to(runtime).as_posix(): sha256(p) for p in sorted(runtime.rglob('*')) if p.is_file()},
        }
        metadata = runtime / 'opt/qt/release-manifest.json'
        metadata.write_text(json.dumps(manifest, indent=2) + '\n')
        shutil.copyfile(metadata, output / 'release-manifest.json')
        runtime_name = f'ripes-cli-jobe-{revision[:7]}.tar.gz'
        archive(runtime, output / runtime_name)

        # A tracked-file allowlist also excludes private, untracked local inputs.
        for file in integration_files():
            target = integration / 'autograder' / file.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)
        shutil.copyfile(repo / 'LICENSE', integration / 'LICENSE')
        archive(integration, output / f'moodle-integration-{tag}.tar.gz')

        export_git(ripes, source_tree / 'Ripes')
        for dependency in sorted((build / '_deps').glob('*-src')):
            export_git(dependency, source_tree / 'build-dependencies' / dependency.name)
        recipes = source_tree / 'build-recipes'
        recipes.mkdir(parents=True)
        for file in HERE.iterdir():
            if file.is_file():
                shutil.copyfile(file, recipes / file.name)
        shutil.copyfile(repo / 'LICENSE', recipes / 'LICENSE')
        archive(source_tree, output / f'ripes-corresponding-source-{revision[:7]}.tar.gz')
        shutil.copyfile(repo / 'LICENSE', output / 'LICENSE')
        notice_text = (HERE / 'THIRD-PARTY-NOTICES.txt').read_text()
        (output / 'THIRD-PARTY-NOTICES.txt').write_text(notice_text)
        # Keep verify.sh standalone, as in the previous delivery. The maintained
        # Python implementation is embedded, not a hidden extra download for IT.
        (output / 'verify.sh').write_text("#!/bin/sh\nset -eu\nexec python3 - \"$@\" <<'PY_VERIFY'\n" +
                                         (HERE / 'verify_runtime.py').read_text() + '\nPY_VERIFY\n')
        (output / 'verify.sh').chmod(0o755)
        guide = (HERE / 'readme.template.txt').read_text()
        for key, value in {'@TAG@': tag, '@RIPES@': revision, '@PARENT@': parent,
                           '@ARCHIVE@': runtime_name, '@SHA256@': sha256(output / runtime_name)}.items():
            guide = guide.replace(key, value)
        (output / 'readme.txt').write_text(guide)
    checksums = ''.join(f'{sha256(p)}  {p.name}\n' for p in sorted(output.iterdir()) if p.is_file())
    (output / 'SHA256SUMS').write_text(checksums)
    print(f'Packaged {tag}: Ripes {revision}, parent {parent}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--qt', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-cache', type=Path, required=True)
    parser.add_argument('--tag', required=True)
    args = parser.parse_args()
    package(args.build.resolve(), args.qt.resolve(), args.output.resolve(), args.source_cache.resolve(), args.tag)
