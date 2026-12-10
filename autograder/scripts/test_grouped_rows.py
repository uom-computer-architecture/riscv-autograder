#!/usr/bin/env python3
"""Row alignment and budget regressions; no simulator or Docker required."""
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
import runner


class GroupedRows(unittest.TestCase):
    def test_grouped_fixtures_require_different_answers_in_every_row(self):
        root = Path(__file__).resolve().parents[1]
        fixtures = (("demo_questions.xml", "Synthetic register offset", "demo_register_offset"),)
        for xml, name, directory in fixtures:
            with self.subTest(question=name):
                job = json.loads((root / "exercises" / directory / "question.json").read_text())
                question = next(q for q in ET.parse(root / "moodle" / xml).getroot()
                                if q.findtext("name/text") == name)
                rows = question.findall("testcases/testcase")
                self.assertEqual(len(rows), len(job["tests"]))
                self.assertEqual(float(question.findtext("defaultgrade")), job.get("defaultgrade", len(job["tests"])))
                for row, group in zip(rows, job["tests"]):
                    self.assertEqual(json.loads(row.findtext("testcode/text")), group)
                    first, second = row.findtext("expected/text").split("\nCase 2:\n")
                    self.assertTrue(first.startswith("Case 1:\n"))
                    self.assertNotEqual(first.removeprefix("Case 1:\n"), second)

    def test_plain_row_retains_its_output_and_source_coordinates(self):
        with patch.object(runner, "_run_test", return_value="line 2: bad operand") as run:
            output = runner._run_row("wrapped.s", {}, {"a1": 7}, float("inf"),
                                     line_offset=5)
        self.assertEqual(output, "line 2: bad operand")
        run.assert_called_once_with("wrapped.s", {}, {"a1": 7},
                                    line_offset=5)

    def test_budget_is_checked_between_cases_inside_a_row(self):
        with patch.object(runner.time, "monotonic", side_effect=[0, 2]), \
                patch.object(runner, "_run_test", return_value="a0 = 1") as run:
            output = runner._run_row("student.s", {}, [{"a1": 7}, {"a1": 4}], 1)
        self.assertEqual(run.call_count, 1)
        self.assertIn("Case 1:\na0 = 1\nCase 2:\n*** Not run:", output)
        self.assertNotIn(runner.DEFAULT_SEPARATOR, output)

    def test_failure_preserves_later_cases_and_one_output_block(self):
        with patch.object(runner, "_run_test", side_effect=["a0 = 1", ValueError("bad"), "a0 = 0"]):
            output = runner._run_row("student.s", {}, [{}, {}, {}], float("inf"))
        self.assertIn("Case 2:\n*** GRADER INTERNAL ERROR", output)
        self.assertTrue(output.endswith("Case 3:\na0 = 0"))
        self.assertNotIn(runner.DEFAULT_SEPARATOR, output)

    def test_bad_group_is_a_configuration_error_without_running_student(self):
        for row in ([], [1], [[{}]], None, "input"):
            with self.subTest(row=row), patch.object(runner, "_run_test") as run:
                output = runner._run_row("student.s", {}, row, float("inf"))
                self.assertIn("GRADER CONFIGURATION ERROR (not your fault)", output)
                run.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
