#!/usr/bin/env python3
"""Real ripes-cli regressions. Run inside the Jobe image with the repo mounted.

docker run --rm -v "$PWD:/repo:ro" IMAGE python3 /repo/autograder/scripts/test_diagnostics.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
import checks
import runner
from ripes_invoke import DataInit, RIPES_CLI, RunSpec, run


PROCESSORS = (
    "RV32_SS", "RV32_5MC_2M", "RV32_5MC_1M", "RV32_5S_NO_FW_HZ",
    "RV32_5S_NO_HZ", "RV32_5S_NO_FW", "RV32_5S", "RV32_6S_DUAL",
    "RV64_SS", "RV64_5MC", "RV64_5MC_1M", "RV64_5S_NO_FW_HZ",
    "RV64_5S_NO_HZ", "RV64_5S_NO_FW", "RV64_5S", "RV64_6S_DUAL",
)


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / "student.s"

    def simulate(self, source, processor="RV32_SS", **kwargs):
        self.source.write_bytes(source.encode())
        return run(RunSpec(str(self.source), processor, max_cycles=200, **kwargs)).telemetry

    def test_upstream_isa_simulator_fails_closed_without_retirement_evidence(self):
        for processor in ("RV32_ISS", "RV64_ISS"):
            with self.subTest(processor=processor):
                result = self.simulate("li a7,93\necall\n", processor)
                self.assertEqual(result["status"], "infrastructure_error")
                self.assertEqual(result["kind"], "runtime_observation_unsupported")

    def test_upstream_expression_precedence_and_alignment(self):
        source = (".data\nfirst: .byte 1\n.align 2\nnext: .word 7\n"
                  ".text\nla a0,first\nla a1,next\nsub a0,a1,a0\n"
                  "addi a1,zero,10-2-3\nli a7,93\necall\n")
        result = self.simulate(source)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["exit"]["reason"], "normal")
        self.assertEqual(int(result["regs"]["x10"]), 4)
        self.assertEqual(int(result["regs"]["x11"]), 5)

    def test_return_to_zero_is_observed_on_every_processor(self):
        for processor in PROCESSORS:
            for ret, extensions in (("ret", []), ("c.jr ra", ["C"])):
                with self.subTest(processor=processor, ret=ret):
                    result = self.simulate("addi a0,a0,1\n" + ret + "\n", processor,
                                           isa_exts=extensions)
                    self.assertEqual(result["status"], "ok")
                    self.assertEqual(result["exit"]["reason"], "max_cycles")
                    observation = result["exit"]["return_to_zero"]
                    self.assertEqual(int(observation["pc"]), 4)
                    self.assertEqual(observation["target"], 0)
                    self.assertEqual(observation["line"], 2)
                    self.assertGreater(int(observation["count"]), 0)

    def test_dead_return_and_ordinary_jump_do_not_trigger_hint(self):
        for processor in PROCESSORS:
            for source in ("loop: j loop\nret\n", "j loop\nret\nloop: j loop\n"):
                with self.subTest(processor=processor, source=source):
                    result = self.simulate(source, processor)
                    self.assertEqual(result["exit"]["reason"], "max_cycles")
                    self.assertNotIn("return_to_zero", result["exit"])

    def test_valid_call_return_and_prologue_do_not_change(self):
        for processor in PROCESSORS:
            with self.subTest(processor=processor):
                # Nops make this valid even on models without hazard detection.
                source = ("jal ra,main\n" + "nop\n" * 8 +
                          "li a7,93\n" + "nop\n" * 8 + "ecall\n" +
                          "main: li a0,7\n" + "nop\n" * 8 + "ret\n")
                result = self.simulate(source, processor)
                self.assertEqual(result["exit"]["reason"], "normal")
                self.assertNotIn("return_to_zero", result["exit"])
                self.assertEqual(int(result["regs"]["x10"]), 7)

    def test_return_to_zero_can_still_finish_normally(self):
        source = ("bnez a0,done\nli a0,1\nret\n"
                  "done: li a7,93\necall\n")
        for processor in ("RV32_SS", "RV32_5S", "RV32_5S_NO_FW", "RV32_6S_DUAL"):
            with self.subTest(processor=processor):
                result = self.simulate(source, processor)
                self.assertEqual(result["exit"]["reason"], "normal")
                self.assertNotIn("return_to_zero", result["exit"])

    def test_multicycle_mixed_instruction_widths(self):
        # Both transitions matter: 32-bit -> 16-bit and 16-bit -> 32-bit.
        source = ("li a0,1\nc.addi a0,2\naddi a0,a0,4\nc.addi a0,8\n"
                  "li a7,93\necall\n")
        for processor in ("RV32_5MC_2M", "RV32_5MC_1M", "RV64_5MC", "RV64_5MC_1M"):
            with self.subTest(processor=processor):
                result = self.simulate(source, processor, isa_exts=["C"])
                self.assertEqual(result["exit"]["reason"], "normal")
                self.assertEqual(int(result["regs"]["x10"]), 15)

    def test_runtime_line_offsets_use_core_source_mapping(self):
        self.source.write_bytes(b".text\r\nmain: addi a0,a0,1\r\nret\r\n")
        prologue = ".text\nnop\n"
        wrapped = runner._apply_prologue(str(self.source), prologue)
        self.addCleanup(lambda: Path(wrapped).unlink(missing_ok=True))
        result = runner._run_test(wrapped, {"processor": "RV32_SS", "max_cycles": 200}, {},
                                  line_offset=runner._prologue_lines(prologue))
        self.assertIn("ret on line 3", result)

    def test_execution_operand_includes_forwarding_and_hazards(self):
        # ra is immediately changed before ret. Looking at architectural ra in
        # an earlier pipeline stage would report a false return to zero.
        for processor in ("RV32_5S", "RV32_5S_NO_FW", "RV32_6S_DUAL"):
            with self.subTest(processor=processor):
                result = self.simulate("la ra,loop\nret\nloop: j loop\n", processor)
                self.assertEqual(result["exit"]["reason"], "max_cycles")
                self.assertNotIn("return_to_zero", result["exit"])

    def test_standalone_return_and_function_return_contract(self):
        self.source.write_text(".globl main\nmain: addi a0,a1,11\nret\n")
        config = {"lane":"registers", "processor":"RV32_SS", "max_cycles":100,
                  "reg_outputs":["a0"]}
        rendered = runner._run_test(str(self.source), config, {})
        self.assertIn("simulator observed ret", rendered)
        self.assertIn("a7 = 93 followed by ecall", rendered)
        root = Path(__file__).resolve().parents[1] / "exercises/demo_register_offset"
        job = json.loads((root / "question.json").read_text())
        prologue = job["config"]["source_prologue"]
        wrapped = runner._apply_prologue(str(root / "reference.s"), prologue)
        self.addCleanup(lambda: Path(wrapped).unlink(missing_ok=True))
        rendered = runner._run_test(wrapped, job["config"], job["tests"][0][0],
                                    line_offset=runner._prologue_lines(prologue))
        self.assertEqual(rendered, "a0 = 13")

    def test_grouped_cases_start_in_fresh_simulators(self):
        self.source.write_text(".globl main\nmain: add a0,a0,a1\nret\n")
        root = Path(__file__).resolve().parents[1] / "exercises"
        config = json.loads((root / "demo_register_offset/question.json").read_text())["config"]
        wrapped = runner._apply_prologue(str(self.source), config["source_prologue"])
        self.addCleanup(lambda: Path(wrapped).unlink(missing_ok=True))
        rendered = runner._run_row(wrapped, config, [{"a1": 7}, {"a1": 4}], float("inf"))
        self.assertEqual(rendered, "Case 1:\na0 = 7\nCase 2:\na0 = 4")

    def test_old_assembler_issues_stay_fixed(self):
        cases = (
            ("li a0,input_n", "needs a number"),
            ("li a2,zero", "To copy a register"),
            ("li a2,a2,1", "number or constant"),
            ("bgt t0", "takes 3 operands"),
            ("rem a0,a1,a2", "M extension"),
            ("bge t1,", "operand 2"),
            ("sll a4,a1,2", "operand 3"),
            ("lw t2,a0(t1)", "is a register"),
            ("addi a6,zero,input_n", "is a label"),
            (":count", "no label name"),
            ("j done:", "labels must come first"),
            ("add a0,a1,a2,a3", "takes 3 operands"),
            ("ecall a0", "takes 0 operands"),
        )
        for source, message in cases:
            with self.subTest(source=source):
                result = self.simulate(".data\ninput_n: .word 0\n.text\n" + source + "\n")
                self.assertEqual(result["status"], "assembly_error")
                self.assertEqual(result["errors"][0]["line"], 4)
                self.assertIn(message, result["errors"][0]["message"])
        result = self.simulate("li a0,1\r\nli a2,zero\r\n")
        self.assertEqual(result["errors"][0]["line"], 2)
        result = self.simulate('add a0,a1,a2# unmatched " in comment\nli a7,93\necall\n')
        self.assertEqual(result["status"], "ok")
        result = self.simulate("rem a0,a1,a2\nli a7,93\necall\n", isa_exts=["M"])
        self.assertEqual(result["status"], "ok")

    def test_missing_contract_and_syscalls_are_structured(self):
        result = self.simulate("li a7,93\necall\n", data_init=[DataInit("input_n", [1])])
        self.assertEqual(result, {"status": "input_error", "kind": "unknown_symbol",
                                  "symbol": "input_n"})
        for number in (5, 97, 63):
            with self.subTest(syscall=number):
                result = self.simulate(f"li a0,0\nli a1,0x10000000\nli a2,4\nli a7,{number}\necall\n")
                reason = "input_requested" if number == 63 else "unsupported_syscall"
                self.assertEqual(result["exit"]["reason"], reason)
                self.assertEqual(result["exit"]["syscall"], number)
                self.assertLess(int(result["exit"]["cycles"]), 200)
                rendered = checks.exit_problem(result["exit"], "RV32_5S")
                self.assertNotIn("no hazard detection", rendered)
                rendered = checks.exit_problem(result["exit"], "RV32_5S_NO_HZ")
                self.assertIn("no hazard detection", rendered)

    def test_malformed_li_numbers_do_not_prescribe_la(self):
        for operand in ("1;", "a1;", "0xGG", "0b102", "missing_constant"):
            with self.subTest(operand=operand):
                result = self.simulate("li a0," + operand + "\n")
                self.assertEqual(result["status"], "assembly_error")
                error = result["errors"][0]
                self.assertEqual(error["line"], 1)
                self.assertNotIn("use 'la'", error["message"])
                if ";" in operand:
                    self.assertIn("Unexpected ';': this Ripes assembler", error["message"])
                else:
                    self.assertIn("'li' needs a number", error["message"])
                    self.assertIn("defined constant", error["message"])
        result = self.simulate("li a0,input_n\n.data\ninput_n: .word 0\n")
        self.assertIn("it is a label", result["errors"][0]["message"])
        self.assertIn("use 'la'", result["errors"][0]["message"])
        result = self.simulate(".equ value,7\nli a0,value\nli a7,93\necall\n")
        self.assertEqual(result["exit"]["reason"], "normal")
        self.assertEqual(int(result["regs"]["x10"]), 7)

    def test_symbol_expressions_keep_the_original_operand(self):
        prefix = ".data\ninput_n: .word 0\n.text\n"
        # The operand parser removes the outer grouping parentheses; nested
        # expressions use a grouped operand to distinguish address syntax.
        for operand, expression in (("input_n+4", "input_n+4"),
                                    ("(input_n+4)", "input_n+4"),
                                    ("(input_n+(2*4))", "input_n+(2*4)"),
                                    ("input_n-4", "input_n-4")):
            with self.subTest(operand=operand):
                result = self.simulate(prefix + "addi a0,zero," + operand + "\n")
                error = result["errors"][0]
                self.assertEqual(error["line"], 4)
                self.assertIn(expression, error["message"])
                self.assertIn("uses label 'input_n'", error["message"])
                self.assertIn("0x100000", error["message"])
                self.assertNotIn("Immediate value '", error["message"])
        result = self.simulate("addi a0,zero,4096\n")
        self.assertNotIn("label", result["errors"][0]["message"])

    def test_retired_histogram_on_every_processor_and_compressed_encoding(self):
        for processor in PROCESSORS:
            for shift, extensions in (("slli a0,a0,1", []), ("c.slli a0,1", ["C"])):
                with self.subTest(processor=processor, shift=shift):
                    result = self.simulate(shift + "\n" + "nop\n" * 8 +
                                           "li a7,93\n" + "nop\n" * 8 + "ecall\n",
                                           processor, isa_exts=extensions,
                                           require_any_instruction=["sll", "slli"])
                    self.assertEqual(result["exit"]["reason"], "normal")
                    histogram = result["instruction_histogram"]
                    self.assertTrue(histogram["supported"])
                    self.assertEqual(int(histogram["counts"]["slli"]), 1)
                    self.assertNotIn("c.slli", histogram["counts"])
                    self.assertEqual(sum(map(int, histogram["counts"].values())),
                                     int(result["iret"]))
                    self.assertEqual(int(histogram["by_line"]["1"]["slli"]), 1)
                    self.assertEqual(histogram["unmapped"], {})
                    verdict = result["instruction_requirement"]
                    self.assertEqual(verdict["status"], "met")
                    self.assertEqual(int(verdict["counts"]["slli"]), 1)
                    self.assertEqual(int(verdict["counts"]["sll"]), 0)

    def test_dead_and_flushed_shifts_do_not_retire(self):
        for processor in PROCESSORS:
            for source in ("j exit\nslli a0,a0,1\nexit:\n",
                           "j exit\nc.slli a0,1\nexit:\n"):
                with self.subTest(processor=processor, source=source):
                    extensions = ["C"] if "c.slli" in source else []
                    result = self.simulate(source + "nop\n" * 8 + "li a7,93\n" +
                                           "nop\n" * 8 + "ecall\n", processor,
                                           isa_exts=extensions,
                                           require_any_instruction=["sll", "slli"])
                    self.assertEqual(result["exit"]["reason"], "normal")
                    self.assertNotIn("slli", result["instruction_histogram"]["counts"])
                    self.assertEqual(result["instruction_requirement"]["status"], "not_met")

    def test_stalls_do_not_count_a_shift_twice(self):
        source = (".data\nv: .word 3\n.text\nla t0,v\n" + "nop\n" * 8 +
                  "lw a0,0(t0)\nslli a0,a0,1\n" + "nop\n" * 8 +
                  "li a7,93\n" + "nop\n" * 8 + "ecall\n")
        for processor in ("RV32_5S", "RV32_5S_NO_FW", "RV32_6S_DUAL",
                          "RV64_5S", "RV64_5S_NO_FW", "RV64_6S_DUAL"):
            with self.subTest(processor=processor):
                result = self.simulate(source, processor, require_any_instruction=["slli"])
                self.assertEqual(result["exit"]["reason"], "normal")
                self.assertEqual(int(result["regs"]["x10"]), 6)
                self.assertEqual(int(result["instruction_histogram"]["counts"]["slli"]), 1)
                self.assertEqual(int(result["instruction_requirement"]["counts"]["slli"]), 1)

    def test_dual_issue_counts_both_lanes_at_the_end_of_text(self):
        for processor in ("RV32_6S_DUAL", "RV64_6S_DUAL"):
            with self.subTest(processor=processor):
                result = self.simulate("lw a1,0(zero)\naddi a0,zero,1\n", processor)
                self.assertEqual(result["exit"]["reason"], "normal")
                self.assertEqual(int(result["iret"]), 2)
                self.assertEqual({k: int(v) for k, v in
                                  result["instruction_histogram"]["counts"].items()},
                                 {"lw": 1, "addi": 1})

    def test_self_modification_does_not_change_captured_retired_encoding(self):
        source = ("la t0,victim\nli t1,0x00001013\n" + "nop\n" * 8 +
                  "sw t1,0(t0)\nvictim: addi zero,zero,0\n" + "nop\n" * 8 +
                  "li a7,93\n" + "nop\n" * 8 + "ecall\n")
        result = self.simulate(source, "RV32_5S", memdumps=["victim"],
                               require_any_instruction=["slli"])
        self.assertEqual(result["exit"]["reason"], "normal")
        self.assertEqual(int(result["mem"]["victim"][0]), 0x00001013)
        self.assertNotIn("slli", result["instruction_histogram"]["counts"])
        self.assertEqual(result["instruction_requirement"]["status"], "not_met")

    def test_requirement_excludes_the_grader_prologue_and_accepts_raw_encodings(self):
        self.source.write_text("addi a0,zero,7\nli a7,93\necall\n")
        prologue = ".text\nslli zero,zero,1\n"
        wrapped = runner._apply_prologue(str(self.source), prologue)
        self.addCleanup(lambda: Path(wrapped).unlink(missing_ok=True))
        config = {"processor": "RV32_SS", "lane": "registers", "reg_outputs": ["a0"],
                  "max_cycles": 200, "require_any_instruction": ["slli"]}
        rendered = runner._run_test(wrapped, config, {},
                                    line_offset=runner._prologue_lines(prologue))
        self.assertIn("none of slli retired", rendered)
        self.source.write_text(".word 0x00151513\nli a7,93\necall\n")
        wrapped_raw = runner._apply_prologue(str(self.source), prologue)
        self.addCleanup(lambda: Path(wrapped_raw).unlink(missing_ok=True))
        rendered = runner._run_test(wrapped_raw, config, {},
                                    line_offset=runner._prologue_lines(prologue))
        self.assertIn("required instruction: yes", rendered)

    def test_missing_or_error_verdict_is_an_infrastructure_error(self):
        for verdict in (None, {}, {"status": "unexpected"}, {"status": "not_met"},
                        {"status": "error", "reason": "retirement_unsupported"},
                        {"status": "error", "reason": "source_unmapped"},
                        {"status": "error", "reason": "source_ambiguous"}):
            with self.subTest(verdict=verdict):
                self.assertIn("GRADER INTERNAL ERROR (not your fault)",
                              checks.render_instruction_requirement(verdict))

    def test_register_shift_meets_requirement_on_every_processor(self):
        for processor in PROCESSORS:
            with self.subTest(processor=processor):
                result = self.simulate("li a1,1\n" + "nop\n" * 8 +
                                       "sll a0,a0,a1\n" + "nop\n" * 8 +
                                       "li a7,93\n" + "nop\n" * 8 + "ecall\n",
                                       processor, require_any_instruction=["sll", "slli"])
                self.assertEqual(result["exit"]["reason"], "normal")
                self.assertEqual(result["instruction_requirement"]["status"], "met")
                self.assertEqual(int(result["instruction_requirement"]["counts"]["sll"]), 1)

    def cli_requirement(self, *options):
        self.source.write_text("slli a0,a0,1\nli a7,93\necall\n")
        output = Path(self.tmp.name) / "result.json"
        proc = subprocess.run([RIPES_CLI, "--mode", "cli", "--t", "asm", "--proc",
                               "RV32_SS", "--src", str(self.source), "--json",
                               "--output", str(output), "--max-cycles", "200", *options],
                              capture_output=True, text=True, timeout=20,
                              env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        return proc.returncode, json.loads(output.read_text())

    def test_requirement_enables_collection_without_histogram_report(self):
        code, result = self.cli_requirement("--require-any-instruction", "sll,slli")
        self.assertEqual(code, 0)
        self.assertEqual(result["instruction_requirement"]["status"], "met")
        self.assertNotIn("instruction_histogram", result)
        code, result = self.cli_requirement("--require-any-instruction", "slli",
                                            "--instruction-source-start", "2")
        self.assertEqual(code, 0)
        self.assertEqual(result["instruction_requirement"]["status"], "not_met")

    def test_invalid_requirements_and_boundaries_are_configuration_errors(self):
        for flags in (("--require-any-instruction", ""),
                      ("--require-any-instruction", "slli,"),
                      ("--require-any-instruction", "madeup"),
                      ("--require-any-instruction", "li"),
                      ("--require-any-instruction", "mul"),
                      ("--require-any-instruction", "c.slli", "--isaexts", "C"),
                      ("--require-any-instruction", "slli", "--instruction-source-start", "2", "--t", "bin"),
                      ("--instruction-source-start", "2"),
                      *(("--require-any-instruction", "slli", "--instruction-source-start", n)
                        for n in ("0", "-1", "x", "999", "18446744073709551616"))):
            with self.subTest(flags=flags):
                code, result = self.cli_requirement(*flags)
                self.assertEqual(code, 1)
                self.assertEqual(result["status"], "input_error")
                self.assertEqual(result["kind"], "invalid_instruction_requirement")
                self.assertTrue(result["message"])
        self.source.write_text("slli a0,a0,1\nli a7,93\necall\n")
        config = {"processor": "RV32_SS", "require_any_instruction": ["madeup"]}
        self.assertIn("GRADER CONFIGURATION ERROR (not your fault)",
                      runner._run_test(str(self.source), config, {}))

    def test_requirement_uses_enabled_isa_definitions(self):
        result = self.simulate("mul a0,a1,a2\nli a7,93\necall\n", isa_exts=["M"],
                               require_any_instruction=["mul"])
        self.assertEqual(result["instruction_requirement"]["status"], "met")
        self.assertEqual(int(result["instruction_requirement"]["counts"]["mul"]), 1)
        code, result = self.cli_requirement("--require-any-instruction", "sll, slli,slli")
        self.assertEqual(code, 0)
        self.assertEqual(result["instruction_requirement"]["requested"], ["sll", "slli"])

    def test_source_operands_survive_pseudo_expansion_and_memory_parsing(self):
        cases = (("bgt 0,t3,done\ndone: nop", "operand 1 of 'bgt'"),
                 ("ble t2,0,done\ndone: nop", "operand 2 of 'ble'"),
                 ("li to,0", "operand 1 of 'li'"),
                 ("sw a0,a0,1", "operand 3 of 'sw'"),
                 ("addi a0,1,0", "operand 2 of 'addi'"),
                 ("lw a0,0(input_n)", "base register in operand 2 of 'lw'"),
                 ("lw a0,0 (input_n)", "base register in operand 2 of 'lw'"),
                 ("lw a0 0 invalid", "operand 3 of 'lw'"),
                 ("lw a0", "expected register, offset(base register)"),
                 ("lw a0,0(a1);", "Unexpected ';': this Ripes assembler"))
        for source, expected in cases:
            with self.subTest(source=source):
                result = self.simulate("# original source\n" + source)
                self.assertEqual(result['status'], 'assembly_error')
                error = result['errors'][0]
                self.assertEqual(error['line'], 2)
                self.assertIn(expected, error['message'])
                self.assertNotIn('Put the number', error['message'])
                self.assertNotIn('immediate form', error['message'])
        result = self.simulate('.data\ns: .string "data;inside"\n.text\nli a7,93\necall\n')
        self.assertEqual(result['exit']['reason'], 'normal')

    def test_illegal_encodings_fault_on_every_model_and_valid_raw_words_work(self):
        tail = 'nop\n' * 8 + 'li a7,93\n' + 'nop\n' * 8 + 'ecall\n'
        for processor in PROCESSORS:
            for source, extensions, encoding in (('.word 0', [], 0),
                                                   ('.word 0xffffffff', [], 0xffffffff),
                                                   ('.half 0', ['C'], 0),
                                                   ('.word 0x02c58533', [], 0x02c58533)):
                with self.subTest(processor=processor, source=source):
                    result = self.simulate(source + '\n' + tail, processor, isa_exts=extensions)
                    self.assertEqual(result['status'], 'runtime_error')
                    self.assertEqual(result['exit']['reason'], 'illegal_instruction')
                    fault = result['exit']['instruction']
                    self.assertEqual(int(fault['pc']), 0)
                    self.assertEqual(int(fault['encoding']), encoding)
                    self.assertEqual(fault['line'], 1)
            for source, extensions in (('.word 0x00000013', []),
                                       ('.half 0x0001', ['C']),
                                       ('.word 0x02c58533', ['M'])):
                with self.subTest(processor=processor, valid=source):
                    result = self.simulate(source + '\n' + tail, processor, isa_exts=extensions)
                    self.assertEqual(result['status'], 'ok')
                    self.assertEqual(result['exit']['reason'], 'normal')

    def test_unreachable_and_flushed_invalid_words_do_not_fault(self):
        for processor in PROCESSORS:
            for directive, extensions in (('.word 0', []), ('.half 0', ['C'])):
                with self.subTest(processor=processor, directive=directive):
                    source = ('j done\n' + directive + '\ndone: ' + 'nop\n' * 8 +
                              'li a7,93\n' + 'nop\n' * 8 + 'ecall\n')
                    result = self.simulate(source, processor, isa_exts=extensions)
                    self.assertEqual(result['status'], 'ok')
                    self.assertEqual(result['exit']['reason'], 'normal')

    def test_fault_is_reported_without_optional_telemetry_and_exits_nonzero(self):
        self.source.write_text('.word 0\n')
        output = Path(self.tmp.name) / 'fault.json'
        result = subprocess.run([RIPES_CLI, '--mode', 'cli', '--t', 'asm', '--proc',
                                 'RV32_SS', '--src', str(self.source), '--json',
                                 '--output', str(output), '--max-cycles', '200'],
                                capture_output=True, text=True, timeout=20,
                                env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
        self.assertEqual(result.returncode, 1)
        fault = json.loads(output.read_text())
        self.assertEqual(fault['status'], 'runtime_error')
        self.assertEqual(fault['exit']['reason'], 'illegal_instruction')

    def test_instruction_fault_uses_captured_encoding_under_self_modification(self):
        prefix = 'la t0,victim\nli t1,0\n' + 'nop\n' * 8 + 'sw t1,0(t0)\n'
        tail = 'victim: nop\n' + 'nop\n' * 8 + 'li a7,93\n' + 'nop\n' * 8 + 'ecall\n'
        captured = self.simulate(prefix + tail, 'RV32_5S', memdumps=['victim'])
        self.assertEqual(int(captured['mem']['victim'][0]), 0)
        self.assertEqual(captured['exit']['reason'], 'normal')
        modified = self.simulate(prefix + 'nop\n' * 8 + tail, 'RV32_5S')
        self.assertEqual(modified['exit']['reason'], 'illegal_instruction')
        self.assertEqual(int(modified['exit']['instruction']['encoding']), 0)

    def test_grader_fault_is_not_attributed_to_student(self):
        self.source.write_text('li a7,93\necall\n')
        prologue = '.text\n.word 0\n'
        wrapped = runner._apply_prologue(str(self.source), prologue)
        self.addCleanup(lambda: Path(wrapped).unlink(missing_ok=True))
        config = {'processor': 'RV32_SS', 'lane': 'registers', 'reg_outputs': ['a0']}
        rendered = runner._run_test(wrapped, config, {}, line_offset=2)
        self.assertIn('GRADER INTERNAL ERROR (not your fault)', rendered)
        self.assertIn("grader's code", rendered)
        self.assertIn('GRADER INTERNAL ERROR', checks.exit_problem(
            {'reason': 'illegal_instruction'}, 'RV32_SS'))

    def test_input_and_wall_clock_messages_only_describe_observed_facts(self):
        source = '.data\ninput_n: .word 0\ninput_a: .zero 256\n.text\n'
        source += 'li a0,0\nla a1,input_a\nli a2,4\nli a7,63\necall\n'
        self.source.write_text(source)
        config = {'lane':'registers', 'processor':'RV32_SS', 'max_cycles':200,
                  'reg_outputs':['a0']}
        rendered = runner._run_test(str(self.source), config, {})
        self.assertIn('interactive standard-input reads are unavailable', rendered)
        self.assertNotIn('gives your program no input', rendered)
        self.assertNotIn('use 93', rendered)
        self.source.write_text('li t0,10000\nloop: addi t0,t0,-1\nbnez t0,loop\nli a7,93\necall\n')
        short = run(RunSpec(str(self.source), 'RV32_SS', max_cycles=50000, timeout_ms=1))
        normal = run(RunSpec(str(self.source), 'RV32_SS', max_cycles=50000, timeout_ms=15000))
        self.assertEqual(short.status, 'timeout')
        self.assertEqual(normal.telemetry['exit']['reason'], 'normal')
        rendered = checks.wall_clock_timeout(short.telemetry['timeout_ms'])
        self.assertIn('(1 ms)', rendered)
        self.assertNotIn('infinite loop', rendered)
        self.assertNotIn('missing exit', rendered)

    def test_requirement_is_independent_for_each_grouped_input(self):
        self.source.write_text("beqz a1,done\nslli a0,a0,1\ndone: li a7,93\necall\n")
        config = {"processor": "RV32_SS", "lane": "registers", "reg_outputs": ["a0"],
                  "inputs": {"a1": {"type": "register"}},
                  "require_any_instruction": ["sll", "slli"]}
        rendered = runner._run_row(str(self.source), config, [{"a1": 1}, {"a1": 0}], float("inf"))
        self.assertIn("Case 1:\na0 = 0\nrequired instruction: yes", rendered)
        self.assertIn("Case 2:\na0 = 0\nrequired instruction: none of sll, slli retired", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
