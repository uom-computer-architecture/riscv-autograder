#!/usr/bin/env python3
"""Grading harness entry point.

Runs inside a Jobe job (or standalone, for local lab validation). CodeRunner
uploads this file and its two siblings into the job's working directory as
support files of the `riscv_ripes` question prototype; the rendered question
template invokes it as:

    python3 runner.py --student student.s   < job.json

`job.json` carries the whole lab -- there is nothing lab-specific baked into
the Jobe image:

    {
      "config": { ... },          # the question's Template parameters
      "tests":  [ {...}, [{...}, {...}], ... ], # one entry per CodeRunner row
      "separator": "#<ab@17943918#@>#"
    }

Each row is an input object or a nonempty list of input objects. For a list,
each input runs independently and its observable result is labelled Case 1,
Case 2, etc. CodeRunner compares the complete row, so every case in a group
must match to earn that row's mark; partial credit remains between rows.

For each input it runs ripes-cli once and prints its observable result,
with `separator` printed *between* consecutive tests. CodeRunner splits the
output on the separator and grades each block against that test case's
"Expected output" column using the standard equality grader.

This harness therefore computes no marks and makes no pass/fail decision.
Marks, partial credit, which rows a student sees, and the results table are
all CodeRunner's, exactly as for an ordinary python3 question.

Config keys (all from the question's Template parameters):

    lane        "abi" | "registers"              which observable is graded
    processor   e.g. "RV32_5S"                   see src/processorregistry.h
    isa_exts    e.g. ["M"]
    max_cycles  deterministic bound; omit to use the wall-clock timeout only
    inputs      {name: {type: "word"|"word_array"|"register", max: N}}
    outputs     {name: {type: "word"|"word_array", max: N, length_from: name}}
    reg_outputs ["a0", ...]                      lane "registers" only
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

import time

import checks
from ripes_invoke import (DataInit, RipesInvocationError, RipesTimeoutError,
                          RunSpec, run)

# Wall-clock budget for the whole submission, in seconds. Must stay below the
# template's harness_timeout, which must in turn stay below the question's
# sandbox cputime -- otherwise a submission that wedges is killed from outside
# and the student gets nothing instead of a per-test report.
#
# This exists because a single hung run costs ~20 s and a question can have
# seven test cases: without a total bound, three hangs alone exceed the
# template's timeout and the whole job dies.
DEFAULT_TOTAL_BUDGET_S = 40

# CodeRunner's combinator separator. Must match the SEPARATOR the prototype
# template declares; it is passed in the job rather than assumed, so a future
# CodeRunner change is a one-line edit in the question, not here.
DEFAULT_SEPARATOR = "#<ab@17943918#@>#"

# RISC-V ABI register names -> x-index, so a question can say "a0" rather than
# "x10". Ripes reports registers as {"x10": "7", ...} (verified against
# RegisterTelemetry's JSON output).
ABI_REGISTERS = {
    "zero": 0, "ra": 1, "sp": 2, "gp": 3, "tp": 4,
    "t0": 5, "t1": 6, "t2": 7, "s0": 8, "fp": 8, "s1": 9,
    "a0": 10, "a1": 11, "a2": 12, "a3": 13, "a4": 14, "a5": 15, "a6": 16, "a7": 17,
    "s2": 18, "s3": 19, "s4": 20, "s5": 21, "s6": 22, "s7": 23,
    "s8": 24, "s9": 25, "s10": 26, "s11": 27,
    "t3": 28, "t4": 29, "t5": 30, "t6": 31,
}

def _crash_detail(e: RipesInvocationError) -> str:
    """The end of whatever ripes-cli printed before it crashed, for a TA."""
    for stream in (e.stderr, e.stdout):
        tail = "\n".join(stream.strip().splitlines()[-10:])
        if tail:
            return tail
    return str(e)


def _reg_index(name: str) -> int:
    if name in ABI_REGISTERS:
        return ABI_REGISTERS[name]
    if re.fullmatch(r"x([0-9]|[12][0-9]|3[01])", name):
        return int(name[1:])
    raise ValueError(f"unknown register '{name}' in the question's template parameters")


def _build_run_spec(student_path: str, config: dict, test_input: dict,
                    line_offset: int = 0) -> RunSpec:
    """Turns one test case's input dict into a ripes-cli invocation.

    Inputs are driven entirely by the question's declared `inputs` map, so a
    new lab needs no harness change -- only different template parameters.
    """
    inputs_cfg = config.get("inputs", {}) or {}
    required = config.get("require_any_instruction", [])
    if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
        raise ValueError("require_any_instruction must be a list of instruction names")
    data_init, reg_init = [], {}

    for name, value in test_input.items():
        cfg = inputs_cfg.get(name)
        if cfg is None:
            raise ValueError(
                f"test case supplies '{name}', which the question's template "
                f"parameters do not declare under 'inputs'"
            )
        if cfg.get("type") == "register":
            # The register-file id is "gpr", not "x" -- ripes-cli rejects
            # "x" with "Valid types for 'RV32_SS' with extensions []: [gpr]".
            # Note the *telemetry* still reports registers as x0..x31.
            reg_init.setdefault("gpr", {})[_reg_index(name)] = int(value)
        else:
            values = value if isinstance(value, list) else [value]
            # An empty array would produce a malformed "--datainit label=";
            # nothing needs writing, so skip the flag entirely.
            if values:
                data_init.append(DataInit(name, [int(v) for v in values]))

    memdumps = []
    for name, cfg in (config.get("outputs", {}) or {}).items():
        memdumps.append(f"{name}:{cfg['max']}" if cfg.get("type") == "word_array" else name)

    checkpoints = []
    for name, checkpoint in _checkpoint_config(config).items():
        dumps = []
        for label, output in checkpoint["outputs"].items():
            count = output["max"] if output["type"] == "word_array" else 1
            dumps.append(f"{label}:{count}")
        checkpoints.append(f"{name}@{checkpoint.get('visit', 1)}=" + ",".join(dumps))

    return RunSpec(
        src_path=student_path,
        processor=config["processor"],
        isa_exts=config.get("isa_exts", []),
        reg_init=reg_init,
        data_init=data_init,
        max_cycles=int(config.get("max_cycles", 0)),
        memdumps=memdumps,
        require_any_instruction=required,
        instruction_source_start=line_offset + 1,
        checkpoints=checkpoints,
    )


def _checkpoint_config(config: dict) -> dict:
    checkpoints = config.get("checkpoints", {})
    if not isinstance(checkpoints, dict) or len(checkpoints) > 32:
        raise ValueError("checkpoints must be an object with at most 32 entries")
    total_words = 0
    for name, checkpoint in checkpoints.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
            raise ValueError("invalid checkpoint name")
        if not isinstance(checkpoint, dict) or set(checkpoint) - {"visit", "outputs"}:
            raise ValueError(f"checkpoint '{name}' accepts only visit and outputs")
        visit = checkpoint.get("visit", 1)
        if type(visit) is not int or not 1 <= visit <= 10000:
            raise ValueError(f"checkpoint '{name}' visit must be an integer from 1 to 10000")
        outputs = checkpoint.get("outputs")
        if not isinstance(outputs, dict) or not outputs:
            raise ValueError(f"checkpoint '{name}' needs nonempty outputs")
        for label, output in outputs.items():
            if not re.fullmatch(r"[A-Za-z_.$][A-Za-z0-9_.$]*", label):
                raise ValueError(f"invalid memory label in checkpoint '{name}'")
            if not isinstance(output, dict) or output.get("type") not in ("word", "word_array"):
                raise ValueError(f"checkpoint '{name}' outputs must be word or word_array")
            allowed = {"type", "max", "length_from"} if output["type"] == "word_array" else {"type"}
            if set(output) - allowed:
                raise ValueError(f"unknown output setting in checkpoint '{name}'")
            words = output.get("max") if output["type"] == "word_array" else 1
            if type(words) is not int or not 1 <= words <= 256:
                raise ValueError(f"checkpoint '{name}' array max must be an integer from 1 to 256")
            total_words += words
            length = output.get("length_from")
            if length is not None and (not isinstance(length, str) or
                    not isinstance(outputs.get(length), dict) or outputs[length].get("type") != "word"):
                raise ValueError(f"checkpoint '{name}' length_from must name a word output")
    if total_words > 1024:
        raise ValueError("checkpoint outputs may contain at most 1024 words in total")
    return checkpoints


def _render_registers(reg_outputs: list, regs: dict) -> str:
    lines = []
    for name in reg_outputs:
        raw = regs.get(f"x{_reg_index(name)}")
        value = checks.to_signed32(raw)
        lines.append(f"{name} = {'<missing>' if value is None else value}")
    return "\n".join(lines)


def _apply_prologue(student_path: str, prologue: str) -> str:
    """Writes prologue + student source to a new file and returns its path.

    A standalone ret returns through ra and does not halt the simulator.
    The prologue can call main and exit after the submitted function returns.

    The exit deliberately does not set a0 -- ecall 93 takes its status from a0,
    so leaving it alone preserves the student's answer for the register dump.

    Assembler errors name the line they are on, so _run_test shifts them back
    by the prologue's length (see _prologue_lines) to point into the student's
    own file.
    """
    with open(student_path, "r", encoding="utf-8", errors="replace") as f:
        source = f.read()
    fd, path = tempfile.mkstemp(suffix=os.path.splitext(student_path)[1] or ".s")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(prologue.rstrip("\n") + "\n" + source)
    return path


def _prologue_lines(prologue: str | None) -> int:
    """How many lines _apply_prologue puts before the student's first line."""
    return len(prologue.rstrip("\n").split("\n")) if prologue else 0


def _run_test(student_path: str, config: dict, test_input: dict,
              line_offset: int = 0) -> str:
    """Runs one test case and returns the text CodeRunner will compare against
    that row's Expected output. Never raises: any failure is rendered as text
    the student can act on, which then simply won't match Expected.

    `line_offset` is the number of grader lines placed before the student's
    source, subtracted from assembler line numbers.
    """
    lane = config.get("lane", "abi")

    try:
        result = run(_build_run_spec(student_path, config, test_input, line_offset))
    except RipesTimeoutError:
        return ("*** GRADER INTERNAL ERROR (not your fault): the simulator "
                "stopped responding ***")
    except RipesInvocationError as e:
        return ("*** GRADER INTERNAL ERROR (not your fault): the simulator "
                f"crashed ***\n{_crash_detail(e)}")
    except (ValueError, KeyError) as e:
        # A malformed question, not a bad submission. Say so, so a TA reading
        # a student's report can tell the difference immediately.
        return f"*** GRADER CONFIGURATION ERROR (not your fault): {e} ***"

    if result.status == "assembly_error":
        return checks.render_assembly_errors(result.telemetry.get("errors", []),
                                             line_offset)
    if result.status == "runtime_error":
        problem = checks.exit_problem(result.telemetry.get("exit"), config["processor"],
                                      line_offset)
        return problem or "*** GRADER INTERNAL ERROR (not your fault): missing runtime-fault telemetry ***"
    if result.status == "infrastructure_error":
        return ("*** GRADER INTERNAL ERROR (not your fault): "
                f"{result.telemetry.get('message', 'runtime observations unavailable')} ***")
    if result.status == "input_error":
        kind = result.telemetry.get("kind")
        if kind == "invalid_checkpoint_source":
            return "*** Invalid checkpoint comments: " + result.telemetry.get("message", "") + " ***"
        if kind == "invalid_checkpoint_config":
            return "*** GRADER CONFIGURATION ERROR (not your fault): " + result.telemetry.get("message", "") + " ***"
        # ripes-cli could not write a test's input into the label that should
        # hold it: the contract block lost that label.
        if result.telemetry.get("kind") == "unknown_symbol":
            return checks.abi_violation([result.telemetry.get("symbol")])
        return (f"*** GRADER CONFIGURATION ERROR (not your fault): bad test "
                f"input {result.telemetry} ***")
    if result.status == "timeout":
        return checks.wall_clock_timeout(result.telemetry.get("timeout_ms"))
    if result.status != "ok":
        return (f"*** GRADER INTERNAL ERROR (not your fault): unknown "
                f"simulator status '{result.status}' ***")

    # Every execution must terminate, including functions wrapped by a caller.
    problem = checks.exit_problem(result.telemetry.get("exit"), config["processor"],
                                  line_offset)
    if problem:
        return problem

    lines = []

    if lane == "registers":
        lines.append(_render_registers(config.get("reg_outputs", []),
                                       result.telemetry.get("regs", {})))
    else:
        outputs_cfg = config.get("outputs", {}) or {}
        mem = result.telemetry.get("mem", {})
        missing = checks.missing_symbols(outputs_cfg, mem)
        if missing:
            return checks.abi_violation(missing)
        lines.append(checks.render_outputs(outputs_cfg, mem))

    # Optional extra observables, appended so they become part of the compared
    # text. Both are per-question and generated from the reference like any
    # other expected value.
    budget = config.get("cycle_budget")
    if budget:
        lines.append(checks.render_cycle_budget(result.telemetry.get("cycles"), int(budget)))

    required = config.get("require_any_instruction")
    if required:
        lines.append(checks.render_instruction_requirement(
            result.telemetry.get("instruction_requirement")))

    for name, checkpoint in _checkpoint_config(config).items():
        lines.append(checks.render_checkpoint(
            name, checkpoint, result.telemetry.get("checkpoints", {}).get(name)))

    return "\n".join(l for l in lines if l != "")


def _run_row(student_path: str, config: dict, test, deadline: float,
             line_offset: int = 0) -> str:
    """Render a CodeRunner row without comparing results or awarding marks.

    A list groups independent runs into one expected-output block. Check the
    overall budget before every run, including later cases within a group.
    """
    grouped = isinstance(test, list)
    cases = test if grouped else [test]
    if not cases or any(not isinstance(case, dict) for case in cases):
        return ("*** GRADER CONFIGURATION ERROR (not your fault): Test code "
                "must be an input object or a nonempty list of input objects ***")

    rendered = []
    for i, case in enumerate(cases, 1):
        if time.monotonic() >= deadline:
            block = (
                "*** Not run: the grader's overall time limit was reached "
                "before this test ***\n"
                "Earlier tests in this question used the available elapsed-time budget."
            )
        else:
            try:
                block = _run_test(student_path, config, case,
                                  line_offset=line_offset)
            except Exception as e:  # noqa: BLE001 -- preserve row alignment
                block = (
                    f"*** GRADER INTERNAL ERROR (not your fault): "
                    f"{type(e).__name__}: {e} ***"
                )
        rendered.append(f"Case {i}:\n{block}" if grouped else block)
    return "\n".join(rendered)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--student", required=True, help="Path to the student's source file")
    ap.add_argument("--job", help="Path to the job JSON (default: stdin)")
    args = ap.parse_args()

    # Read bytes and decode as utf-8-sig: a job file authored on Windows (or
    # piped through PowerShell) can carry a BOM, which json.load rejects.
    if args.job:
        with open(args.job, "rb") as f:
            raw = f.read()
    else:
        raw = sys.stdin.buffer.read()
    job = json.loads(raw.decode("utf-8-sig"))

    config = job["config"]
    tests = job.get("tests") or [{}]
    separator = job.get("separator", DEFAULT_SEPARATOR)

    lane = config.get("lane", "abi")
    if lane not in ("abi", "registers"):
        print(f"*** GRADER CONFIGURATION ERROR: unknown lane '{lane}' ***", file=sys.stderr)
        return 1

    # Compose the source once, not per test.
    run_path = args.student
    prologue = config.get("source_prologue")
    if prologue:
        try:
            run_path = _apply_prologue(args.student, prologue)
        except OSError as e:
            print(f"*** GRADER CONFIGURATION ERROR: {e} ***", file=sys.stderr)
            return 1

    # Emit exactly one block per test, separator between: CodeRunner splits on
    # it and pairs block i with test case i. Emitting a different number of
    # blocks would silently misalign EVERY result, so this loop must always
    # produce len(tests) blocks. Two things protect that invariant:
    #
    #   - a total wall-clock budget, so a submission that hangs on early tests
    #     still reports the rest rather than being killed from outside;
    #   - a catch-all, because "_run_test never raises" is a claim about code
    #     that changes, and the cost of it being wrong once is that every test
    #     in the question is misgraded rather than one.
    deadline = time.monotonic() + float(
        config.get("total_budget_s", DEFAULT_TOTAL_BUDGET_S))

    blocks = [_run_row(run_path, config, test, deadline,
                       line_offset=_prologue_lines(prologue)) for test in tests]

    print(f"\n{separator}\n".join(blocks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
