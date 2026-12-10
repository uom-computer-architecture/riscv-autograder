#!/usr/bin/env python3
"""Export external question definitions without embedding a course in the engine."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SEPARATOR = '#<ab@17943918#@>#'


def element(parent, name, value='', **attrs):
    node = ET.SubElement(parent, name, attrs)
    node.text = str(value)
    return node


def build(exercises, manifest=None, run_references=False, image=None):
    entries = json.loads(manifest.read_text()) if manifest else [
        {'dir': p.name} for p in sorted(exercises.iterdir()) if (p / 'question.json').is_file()]
    quiz = ET.Element('quiz')
    for entry in entries:
        directory = (exercises / entry['dir']).resolve()
        if not directory.is_relative_to(exercises.resolve()):
            raise ValueError('Question directory must stay inside the exercise root')
        job = json.loads((directory / 'question.json').read_text(encoding='utf-8'))
        expected = job.get('expected', [])
        answer = (directory / entry.get('reference', 'reference.s')).read_text(encoding='utf-8')
        if run_references:
            args = [sys.executable, str(ROOT / 'harness/runner.py'), '--student',
                    str(directory / entry.get('reference', 'reference.s')), '--job', str(directory / 'question.json')]
            if image:
                relative = directory.relative_to(exercises.resolve()).as_posix()
                args = ['docker', 'run', '--rm', '-v', f'{ROOT}:/engine:ro',
                        '-v', f'{exercises.resolve()}:/exercises:ro', image,
                        'python3', '/engine/harness/runner.py', '--student',
                        f'/exercises/{relative}/' + entry.get('reference', 'reference.s'),
                        '--job', f'/exercises/{relative}/question.json']
            result = subprocess.run(args, capture_output=True, text=True, check=True)
            if result.stderr.strip():
                raise ValueError('Reference execution wrote stderr')
            expected = [block.strip() for block in result.stdout.split(SEPARATOR)]
            if any('***' in block or 'Not run:' in block for block in expected):
                raise ValueError('Reference execution returned a grading diagnostic')
        if expected and len(expected) != len(job['tests']):
            raise ValueError('Expected outputs must match the number of rows')
        q = element(quiz, 'question', type='coderunner')
        element(element(q, 'name'), 'text', entry.get('name', job.get('title', entry['dir'])))
        prompt = entry.get('text', job.get('prompt', ''))
        if any(isinstance(row, list) for row in job['tests']):
            prompt += '<p>All inputs within a row must pass to earn that row\'s mark. Partial credit is between rows.</p>'
        element(element(q, 'questiontext', format='html'), 'text', prompt)
        values = {'defaultgrade':job.get('defaultgrade', len(job['tests'])), 'penalty':0,
                  'hidden':0, 'coderunnertype':'riscv_ripes', 'prototypetype':0,
                  'allornothing':0, 'penaltyregime':'10, 20, ...', 'precheck':2,
                  'displayfeedback':1, 'answerboxlines':entry.get('answerboxlines', 24),
                  'acelang':'', 'templateparams':json.dumps(job['config']), 'answer':answer,
                  'answerpreload':(directory / entry.get('starter','starter.s')).read_text(encoding='utf-8'),
                  'validateonsave':1}
        for key, value in values.items():
            element(q, key, value)
        tests = element(q, 'testcases')
        for i, row in enumerate(job['tests']):
            test = element(tests, 'testcase', testtype='0', useasexample=str(int(i < 2)),
                           hiderestiffail='0', mark='1.0000000')
            for key, value in {'testcode':json.dumps(row), 'stdin':'',
                               'expected':expected[i] if expected else '', 'extra':'',
                               'display':'SHOW' if i < 2 else 'HIDE'}.items():
                element(element(test,key),'text',value)
    ET.indent(quiz)
    return ET.tostring(quiz, encoding='unicode', xml_declaration=True) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercises', type=Path, default=ROOT / 'exercises')
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--output', type=Path, default=ROOT / 'moodle/demo_questions.xml')
    parser.add_argument('--run-references', action='store_true')
    parser.add_argument('--image', help='Optional local Jobe image used only with --run-references')
    args = parser.parse_args()
    if args.image and not args.run_references:
        parser.error('--image requires --run-references')
    xml = build(args.exercises.resolve(), args.manifest, args.run_references, args.image)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(xml, encoding='utf-8', newline='\n')
    print(f'Wrote {args.output}')
