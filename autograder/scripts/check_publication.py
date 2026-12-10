#!/usr/bin/env python3
"""Reject assessment paths and common private-data patterns in tracked content."""
import base64
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = {'demo_register_offset', 'demo_required_shift', 'demo_memory_checkpoints'}
PATTERNS = [
    ('student identifier', re.compile(rb'\b\d{6}[A-Za-z]\b')),
    ('private key', re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')),
    ('access token', re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16})\b')),
]


def inspect(name, content):
    if name.startswith(('labs/', 'course/', 'docs/reports/', 'docs/reference/')):
        raise ValueError(f'Private-only path: {name}')
    if re.search(r'(?:^|/)(?:lab\d|midterm|midsem|submissions)(?:[^/]*)(?:/|$)', name, re.I):
        raise ValueError(f'Assessment path: {name}')
    if name.lower().endswith(('.pdf', '.csv', '.xlsx', '.zip', '.tar.gz')):
        raise ValueError(f'Unexpected data/archive file: {name}')
    if name.startswith('autograder/exercises/') and name.split('/')[2] not in EXAMPLES:
        raise ValueError(f'Unreviewed example: {name}')
    for label, pattern in PATTERNS:
        if pattern.search(content):
            # Report the path and category, never the sensitive value.
            raise ValueError(f'{label} pattern in {name}')
    if name.endswith('.xml'):
        for file in ET.fromstring(content).findall('.//file'):
            if file.attrib.get('encoding') == 'base64':
                for label, pattern in PATTERNS:
                    if pattern.search(base64.b64decode(file.text or '', validate=True)):
                        raise ValueError(f'{label} pattern in embedded XML file: {name}')


def check():
    entries = subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '--stage', '-z']).split(b'\0')
    count = 0
    for entry in entries:
        if not entry:
            continue
        metadata, raw = entry.split(b'\t', 1)
        name = raw.decode('utf-8')
        if metadata.startswith(b'160000 '):
            if name != 'autograder/ripes-src':
                raise ValueError(f'Unexpected submodule: {name}')
            continue
        content = (ROOT / name).read_bytes()
        inspect(name, content)
        count += 1
    files = ET.parse(ROOT / 'autograder/moodle/prototype_riscv_ripes.xml').getroot().findall('.//file')
    if {file.attrib['name'] for file in files} != {'runner.py','ripes_invoke.py','checks.py'}:
        raise ValueError('Unexpected prototype support files')
    for file in files:
        if base64.b64decode(file.text) != (ROOT / 'autograder/harness' / file.attrib['name']).read_bytes():
            raise ValueError('Prototype differs from maintained harness')
    print(f'Publication guard passed for {count} tracked files and embedded support files')


if __name__ == '__main__':
    try:
        check()
    except (ValueError, OSError, ET.ParseError) as error:
        sys.exit(str(error))
