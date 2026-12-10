import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('build_questions', ROOT / 'moodle/build_questions.py')
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


class Questions(unittest.TestCase):
    def test_synthetic_bank_preserves_expected_rows_and_partial_credit(self):
        quiz = ET.fromstring(exporter.build(ROOT / 'exercises'))
        self.assertEqual(len(quiz), 3)
        for question in quiz:
            self.assertEqual(question.findtext('allornothing'), '0')
            self.assertTrue(all(row.findtext('expected/text') for row in question.findall('testcases/testcase')))
        grouped = next(q for q in quiz if q.findtext('name/text') == 'Synthetic register offset')
        self.assertIn('Case 2:', grouped.findtext('testcases/testcase/expected/text'))

    def test_external_manifest_stays_external_and_keeps_blank_expected_for_validate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            exercise = root / 'example'
            exercise.mkdir()
            job = {'config':{'processor':'RV32_SS'}, 'tests':[{}]}
            (exercise / 'question.json').write_text(json.dumps(job))
            (exercise / 'reference.s').write_text('li a7,93\necall\n')
            (exercise / 'starter.s').write_text('')
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps([{'dir':'example','name':'Synthetic external fixture','text':'<p>External prompt</p>'}]))
            quiz = ET.fromstring(exporter.build(root, manifest))
            self.assertEqual(quiz[0].findtext('name/text'),'Synthetic external fixture')
            self.assertEqual(quiz[0].findtext('testcases/testcase/expected/text'),'')
            self.assertEqual(quiz[0].findtext('validateonsave'),'1')

    def test_manifest_cannot_escape_exercise_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / 'manifest.json'
            manifest.write_text('[{"dir":"../outside"}]')
            with self.assertRaisesRegex(ValueError,'inside the exercise root'):
                exporter.build(root, manifest)


if __name__ == '__main__':
    unittest.main()
