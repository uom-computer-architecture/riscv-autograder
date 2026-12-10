#!/usr/bin/env python3
"""Check matching public fixtures through the actual Jobe REST sandbox."""
import argparse
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SEPARATOR = '#<ab@17943918#@>#'


def submit(url, files):
    # Same stdlib Python harness uploaded by CodeRunner, executed by Jobe's
    # ordinary python3 language. No extra server code or environment overrides.
    source = ('from pathlib import Path\nimport sys\nfiles=' + repr(files) + '\n'
              'for name,text in files.items(): Path(name).write_text(text)\n'
              'sys.argv=["runner.py","--student","student.s","--job","job.json"]\n'
              'exec(compile(Path("runner.py").read_text(),"runner.py","exec"))\n')
    request = {'run_spec': {'language_id': 'python3', 'sourcefilename': 'submission.py',
                           'sourcecode': source, 'parameters': {'cputime': 60, 'memorylimit': 0, 'numprocs': 100}}}
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if os.environ.get('JOBE_API_KEY'):
        headers['X-API-KEY'] = os.environ['JOBE_API_KEY']
    with urllib.request.urlopen(urllib.request.Request(url.rstrip('/') + '/runs/',
                                 json.dumps(request).encode(), headers), timeout=100) as response:
        result = json.load(response)
    if result.get('outcome') not in (0, 15) or result.get('stderr', '').strip():
        raise RuntimeError(f"Jobe sandbox did not complete cleanly: {result}")
    blocks = [b.strip() for b in result['stdout'].split(SEPARATOR)]
    if any(any(marker in b for marker in ('GRADER INTERNAL ERROR', 'GRADER CONFIGURATION ERROR',
                                         'Not run:', 'GRADER TIMEOUT')) for b in blocks):
        raise RuntimeError('Jobe returned an infrastructure/skip diagnostic')
    return blocks


def verify(url):
    harness = {p.name: p.read_text() for p in (ROOT / 'harness').glob('*.py')}
    count = 0
    for name in ('demo_questions.xml',):
        for q in ET.parse(ROOT / 'moodle' / name).getroot():
            title = q.findtext('name/text')
            params = json.loads(q.findtext('templateparams'))
            cases = q.findall('testcases/testcase')
            job = {'config': params, 'tests': [json.loads(t.findtext('testcode/text')) for t in cases]}
            expected = [t.findtext('expected/text').strip() for t in cases]
            assert all(expected), f'Missing reference expected outputs: {title}'
            files = {**harness, 'student.s': q.findtext('answer'), 'job.json': json.dumps(job)}
            actual = submit(url, files)
            assert actual == expected, f'Reference output mismatch: {title}: {actual}'
            count += 1
            print('PASS Jobe reference:', title, flush=True)
    assert count == 3, f'Expected 3 synthetic references, got {count}'

    exercise = ROOT / 'exercises/demo_required_shift'
    job = json.loads((exercise / 'question.json').read_text())
    baseline = submit(url, {**harness, 'student.s': (exercise / 'reference.s').read_text(),
                            'job.json': json.dumps(job)})
    for name in ('reference.s', 'no_shift.s', 'dead_shift.s'):
        actual = submit(url, {**harness, 'student.s': ((exercise if name == 'reference.s' else exercise / 'samples') / name).read_text(),
                              'job.json': json.dumps(job)})
        if name == 'reference.s':
            assert actual == baseline, 'Allowed sll is not accepted identically to the reference'
        else:
            assert len(actual) == len(baseline)
            for got, expected in zip(actual, baseline):
                assert got.splitlines()[0] == expected.splitlines()[0], 'Negative control must compute the correct answer'
                assert 'none of' in got and 'retired during your run' in got, 'Absent/dead shift incorrectly qualifies'
        print('PASS Jobe instruction control:', name, flush=True)
    job['config']['source_prologue'] = job['config']['source_prologue'].replace('_grader_entry:',
                                                                      '_grader_entry:\n slli zero,zero,0')
    actual = submit(url, {**harness, 'student.s': (exercise / 'samples/no_shift.s').read_text(),
                          'job.json': json.dumps(job)})
    assert all('none of' in b for b in actual), 'Grader-only shift incorrectly qualifies'
    print('PASS Jobe grader-only instruction control', flush=True)
    for lab in ('demo_register_offset',):
        exercise = ROOT / 'exercises' / lab
        job = json.loads((exercise / 'question.json').read_text())
        source = (exercise / 'reference.s').read_text()
        baseline = submit(url, {**harness, 'student.s': source, 'job.json': json.dumps(job)})
        assert 'main:' in source
        for word in ('0x00000000', '0x00000013'):
            control = source.replace('main:', 'main:\n    .word ' + word + '\n')
            actual = submit(url, {**harness, 'student.s': control, 'job.json': json.dumps(job)})
            if word == '0x00000000':
                assert len(actual) == len(job['tests'])
                for block, expected, cases in zip(actual, baseline, job['tests']):
                    count = len(cases) if isinstance(cases, list) else 1
                    assert block.count('illegal instruction encoding') == count, block
                    assert block != expected, 'Illegal instruction earned reference output'
            else:
                assert actual == baseline, 'Valid raw instruction changed grading'
            print('PASS Jobe runtime control:', lab, word, flush=True)
    exercise = ROOT / 'exercises/demo_memory_checkpoints'
    job = json.loads((exercise / 'question.json').read_text())
    files = {**harness, 'job.json': json.dumps(job)}
    baseline = submit(url, {**files, 'student.s': (exercise / 'reference.s').read_text()})
    expected = [f"cell = 0\nCheckpoint stored (visit 1)\ncell = {case['seed'] + 9}"
                for case in job['tests']]
    assert baseline == expected, f'Checkpoint snapshot ordering is wrong: {baseline}'
    print('PASS Jobe checkpoint reference', flush=True)
    for name in ('wrong_intermediate.s', 'missing_marker.s'):
        actual = submit(url, {**files, 'student.s': ((exercise if name == 'reference.s' else exercise / 'samples') / name).read_text()})
        assert len(actual) == len(expected)
        for got, wanted in zip(actual, expected):
            assert got.startswith('cell = 0\n'), 'Control must have correct final memory'
            assert got != wanted, 'Checkpoint negative control earned reference output'
            if name == 'missing_marker.s':
                assert 'missing standalone comment' in got
        print('PASS Jobe checkpoint control:', name, flush=True)
    print('ALL JOBE CHECKS PASSED: 3 synthetic references, 4 instruction controls, 2 runtime controls, 3 checkpoint controls')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='Jobe REST base URL; key comes only from JOBE_API_KEY')
    parser.add_argument('--wait', type=int, default=0, help='Wait up to N seconds for a newly started local server')
    args = parser.parse_args()
    if args.wait:
        deadline = time.monotonic() + args.wait
        while True:
            try:
                headers = {'X-API-KEY': os.environ['JOBE_API_KEY']} if os.environ.get('JOBE_API_KEY') else {}
                with urllib.request.urlopen(urllib.request.Request(args.url.rstrip('/') + '/languages', headers=headers), timeout=5):
                    break
            except (OSError, urllib.error.URLError):
                if time.monotonic() >= deadline:
                    parser.exit(1, 'Jobe did not become ready\n')
                time.sleep(1)
    try:
        verify(args.url)
    except (AssertionError, KeyError, ValueError, OSError, urllib.error.URLError) as error:
        parser.exit(1, f'JOBE VERIFICATION FAILED: {error}\n')
