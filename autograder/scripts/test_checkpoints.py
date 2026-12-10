#!/usr/bin/env python3
"""Checkpoint integration tests against a real ripes-cli, including pipelines."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
import checks
import runner
from ripes_invoke import RunSpec, run

PROCESSORS = (
    "RV32_SS", "RV32_5MC_2M", "RV32_5MC_1M", "RV32_5S_NO_FW_HZ",
    "RV32_5S_NO_HZ", "RV32_5S_NO_FW", "RV32_5S",
    "RV64_SS", "RV64_5MC", "RV64_5MC_1M", "RV64_5S_NO_FW_HZ",
    "RV64_5S_NO_HZ", "RV64_5S_NO_FW", "RV64_5S",
)
# Ripes places .data at 0x10000000. Use one LUI because a two-instruction
# la itself has a dependency on models without forwarding or hazard detection.
NOPS = "nop\n" * 8
EXIT = "li a7,93\n" + NOPS + "ecall\n"
SOURCE = (".data\nbuf: .word 0, -8\n.text\nlui t0,0x10000\n" + NOPS +
          "li t1,7\n" + NOPS + "sw t1,0(t0)\n"
          "# @checkpoint saved\nsw zero,0(t0)\n" + NOPS + EXIT)
CONFIG = {"lane": "abi", "processor": "RV32_5S", "max_cycles": 500,
          "outputs": {"buf": {"type": "word"}},
          "checkpoints": {"saved": {"outputs": {"buf": {"type": "word_array", "max": 2}}}}}


class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / "student.s"

    def simulate(self, source=SOURCE, processor="RV32_5S", checkpoints=None, **kwargs):
        self.source.write_bytes(source.encode())
        return run(RunSpec(str(self.source), processor, max_cycles=500,
                           checkpoints=checkpoints if checkpoints is not None else ["saved=buf:2"],
                           **kwargs)).telemetry

    def test_snapshot_precedes_marked_store_and_survives_later_writes(self):
        for processor in PROCESSORS:
            with self.subTest(processor=processor):
                result = self.simulate(processor=processor, memdumps=["buf:2"])
                self.assertEqual(result["status"], "ok", result)
                self.assertEqual(result["exit"]["reason"], "normal")
                saved = result["checkpoints"]["saved"]
                self.assertEqual(saved["state"], "captured")
                self.assertEqual([checks.to_signed32(x) for x in saved["mem"]["buf"]], [7, -8])
                self.assertEqual(int(result["mem"]["buf"][0]), 0)

    def test_observation_does_not_change_cycles_registers_or_memory(self):
        for processor in PROCESSORS:
            with self.subTest(processor=processor):
                observed = self.simulate(processor=processor, memdumps=["buf:2"])
                plain = self.simulate(processor=processor, checkpoints=[], memdumps=["buf:2"])
                for key in ("regs", "mem", "cycles", "iret", "exit", "instruction_histogram"):
                    self.assertEqual(observed.get(key), plain.get(key), key)

    def test_flushed_instruction_does_not_trigger(self):
        source = ".data\nbuf: .word 7\n.text\nj done\n# @checkpoint saved\nnop\ndone: " + EXIT
        for processor in PROCESSORS:
            with self.subTest(processor=processor):
                result = self.simulate(source, processor)
                self.assertEqual(result["checkpoints"]["saved"]["state"], "unreached")

    def test_visit_selection_in_loop(self):
        source = (".data\nbuf: .word 0\n.text\nlui t0,0x10000\nli t2,3\nli t1,0\n" + NOPS +
                  "loop: addi t1,t1,1\n" + NOPS + "sw t1,0(t0)\n"
                  "# @checkpoint saved\nnop\naddi t2,t2,-1\n" + NOPS +
                  "bnez t2,loop\n" + NOPS + EXIT)
        for processor in PROCESSORS:
            with self.subTest(processor=processor):
                result = self.simulate(source, processor, checkpoints=["saved@2=buf"])
                saved = result["checkpoints"]["saved"]
                self.assertEqual(saved["state"], "captured", result)
                self.assertEqual(int(saved["mem"]["buf"][0]), 2)
                missing = self.simulate(source, processor, checkpoints=["saved@4=buf"])
                self.assertEqual(missing["checkpoints"]["saved"]["state"], "unreached")

    def test_pseudo_instruction_is_one_location_and_compressed_source_maps(self):
        for instruction, extensions in (("li a0,100000", []), ("c.nop", ["C"])):
            source = ".data\nbuf: .word 7\n.text\n# @checkpoint saved\n" + instruction + "\n" + EXIT
            for processor in PROCESSORS:
                with self.subTest(processor=processor, instruction=instruction):
                    result = self.simulate(source, processor, isa_exts=extensions)
                    self.assertEqual(result["checkpoints"]["saved"]["state"], "captured", result)
                    result = self.simulate(source, processor, checkpoints=["saved@2=buf"], isa_exts=extensions)
                    self.assertEqual(result["checkpoints"]["saved"]["state"], "unreached")

    def test_markers_crlf_multiple_names_and_prologue(self):
        source = SOURCE.replace("# @checkpoint saved", "# @checkpoint other\n\n# @checkpoint saved")
        result = self.simulate(source.replace("\n", "\r\n"), checkpoints=["saved=buf", "other=buf:2"])
        self.assertEqual(int(result["checkpoints"]["saved"]["mem"]["buf"][0]), 7)
        self.assertEqual(result["checkpoints"]["other"]["state"], "captured")
        self.source.write_text(SOURCE)
        wrapped = runner._apply_prologue(str(self.source), "nop\nnop\n")
        self.addCleanup(Path(wrapped).unlink)
        text = runner._run_test(wrapped, CONFIG, {}, line_offset=2)
        self.assertEqual(text, "buf = 0\nCheckpoint saved (visit 1)\nbuf = [7, -8]")

    def test_missing_malformed_duplicate_and_dangling_markers(self):
        result = self.simulate(SOURCE.replace("# @checkpoint saved", "# no marker"))
        self.assertEqual(result["checkpoints"]["saved"]["state"], "missing_marker")
        for source in (SOURCE + "# @checkpoint saved\n", SOURCE + "# @checkpoint dangling\n",
                       SOURCE.replace("# @checkpoint saved", "# @checkpoint saved extra")):
            with self.subTest(source=source[-60:]):
                spec = ["dangling=buf"] if "dangling" in source else ["saved=buf"]
                result = self.simulate(source, checkpoints=spec)
                self.assertEqual(result["kind"], "invalid_checkpoint_source", result)

    def test_bounded_cli_validation(self):
        for spec in ("saved=buf:0", "saved=buf:257", "saved@0=buf", "saved@10001=buf",
                     "saved=buf,buf", "saved=buf,", "saved=buf:-1"):
            with self.subTest(spec=spec):
                result = self.simulate(checkpoints=[spec])
                self.assertEqual(result["status"], "input_error")
                self.assertEqual(result["kind"], "invalid_checkpoint_config")
        result = self.simulate(checkpoints=["saved=buf", "saved=buf"])
        self.assertEqual(result["kind"], "invalid_checkpoint_config")
        result = self.simulate(checkpoints=["saved=absent"])
        self.assertEqual(result["kind"], "unknown_symbol")

    def test_unsupported_models_fail_closed(self):
        for processor in ("RV32_6S_DUAL", "RV64_6S_DUAL"):
            result = self.simulate(processor=processor)
            self.assertEqual(result["status"], "infrastructure_error")
            self.assertEqual(result["kind"], "checkpoint_observation_unsupported")

    def test_intermediate_wrong_answer_fails_even_when_final_memory_matches(self):
        self.source.write_text(SOURCE)
        good = runner._run_test(str(self.source), CONFIG, {})
        self.source.write_text(SOURCE.replace("li t1,7", "li t1,9"))
        bad = runner._run_test(str(self.source), CONFIG, {})
        self.assertEqual(good.splitlines()[0], bad.splitlines()[0])
        self.assertNotEqual(good, bad)
        self.assertIn("buf = [9, -8]", bad)
        self.source.write_text(SOURCE.replace("# @checkpoint saved", ""))
        self.assertIn("missing standalone comment", runner._run_test(str(self.source), CONFIG, {}))

    def test_invalid_question_config_and_missing_telemetry_fail_closed(self):
        for checkpoint in ({"visit": 0, "outputs": {"buf": {"type": "word"}}},
                           {"outputs": {"buf": {"type": "word_array", "max": 0}}},
                           {"outputs": {"buf": {"type": "word_array", "max": 4, "length_from": "absent"}}},
                           {"outputs": {}, "typo": True}):
            config = copy.deepcopy(CONFIG)
            config["checkpoints"]["saved"] = checkpoint
            self.assertRaises(ValueError, runner._build_run_spec, "unused", config, {})
        for report in (None, {}, {"state": "captured", "visit": 1, "mem": {}},
                       {"state": "captured", "visit": 1, "mem": {"buf": ["bad", 2]}}):
            self.assertIn("GRADER INTERNAL ERROR", checks.render_checkpoint("saved", CONFIG["checkpoints"]["saved"], report))


if __name__ == "__main__":
    unittest.main()
