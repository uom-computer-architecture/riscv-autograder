"""Rendering of a ripes-cli telemetry dict into the text CodeRunner grades.

This module used to hold comparators returning (passed, detail) pairs. It no
longer compares anything: with the standard equality grader, CodeRunner owns
the comparison, the per-test mark, the hidden/shown decision and the results
table. The harness' only job is to turn a run into a stable, human-readable
block of text that is compared against the test case's "Expected output"
column -- exactly as a python3 question's output is.

That text is read by students on a failure, so it is also the feedback (see
docs/architecture.md section 8, "feedback quality is a design
requirement"). Keep it short, deterministic, and free of anything that varies
between runs (paths, timings, addresses) -- an unstable byte here means a
correct answer marked wrong.
"""
from __future__ import annotations

from typing import Optional


def to_signed32(v) -> Optional[int]:
    """ripes-cli's --memdump reads raw 32-bit words through a 64-bit unsigned
    VInt (see MemoryTelemetry::report in the patch), so a negative word like
    -8 (0xFFFFFFF8) comes back as 4294967288, not -8.

    Also: Qt's QJsonValue::fromVariant() doesn't recognise VInt (a 64-bit
    unsigned typedef) as a JSON-numeric type and serialises it as a *string*
    instead (confirmed empirically: --memdump output looks like
    {"output_b": ["2", "4", ...]}, not [2, 4, ...]) -- so this must coerce
    from str before it can do bitwise arithmetic.
    """
    if v is None:
        return None
    v = int(v) & 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def _scalar(mem: dict, name: str) -> Optional[int]:
    """--memdump reports even scalar words as a 1-element list; unwrap it."""
    v = mem.get(name)
    v = v[0] if isinstance(v, list) else v
    return to_signed32(v)


def render_checkpoint(name: str, config: dict, report) -> str:
    if not isinstance(report, dict):
        return "*** GRADER INTERNAL ERROR (not your fault): missing checkpoint telemetry ***"
    visit = config.get("visit", 1)
    state = report.get("state")
    if state == "missing_marker":
        return f"Checkpoint {name}: missing standalone comment # @checkpoint {name}"
    if state == "unreached":
        return f"Checkpoint {name}: visit {visit} was not reached"
    if state != "captured" or str(report.get("visit")) != str(visit):
        return "*** GRADER INTERNAL ERROR (not your fault): invalid checkpoint telemetry ***"
    memory = report.get("mem")
    if not isinstance(memory, dict):
        return "*** GRADER INTERNAL ERROR (not your fault): invalid checkpoint memory ***"
    for label, output in config["outputs"].items():
        words = output["max"] if output["type"] == "word_array" else 1
        values = memory.get(label)
        if not isinstance(values, list) or len(values) != words:
            return "*** GRADER INTERNAL ERROR (not your fault): incomplete checkpoint memory ***"
        try:
            for value in values:
                int(value)
        except (TypeError, ValueError):
            return "*** GRADER INTERNAL ERROR (not your fault): invalid checkpoint word ***"
    return f"Checkpoint {name} (visit {visit})\n" + render_outputs(config["outputs"], memory)


# Processors on which `ecall` can read a stale a7 (docs/gotchas.md, the section
# on RV32_5S_NO_HZ). Everywhere else hazard detection makes a7's timing irrelevant.
NO_HAZARD_DETECTION = {"RV32_5S_NO_HZ", "RV32_5S_NO_FW_HZ"}


def exit_problem(exit_report: Optional[dict], processor: str,
                 line_offset: int = 0) -> Optional[str]:
    """Returns a student-facing message if the run did not terminate cleanly,
    else None.

    ripes-cli says why a run stopped (the `exit` telemetry): the deterministic
    --max-cycles bound, per gaps G4/G5 in the architecture doc, or a syscall
    that cannot complete headless.
    """
    if exit_report is None:
        return None
    reason = exit_report.get("reason")
    if reason == "illegal_instruction":
        fault = exit_report.get("instruction")
        if not isinstance(fault, dict) or not all(k in fault for k in ("pc", "encoding")):
            return "*** GRADER INTERNAL ERROR (not your fault): invalid instruction-fault telemetry ***"
        pc, encoding = int(fault["pc"]), int(fault["encoding"])
        location = f"at address 0x{pc:x}"
        source_lines = fault.get("source_lines", [])
        if source_lines and any(int(n) <= line_offset for n in source_lines):
            return ("*** GRADER INTERNAL ERROR (not your fault): illegal instruction "
                    f"encoding 0x{encoding:08x} in or ambiguously owned by the grader's code "
                    f"at address 0x{pc:x} ***")
        if fault.get("line") is not None:
            line = int(fault["line"])
            if line <= line_offset:
                return ("*** GRADER INTERNAL ERROR (not your fault): illegal instruction "
                        f"in the grader's code at address 0x{pc:x} ***")
            location = f"on line {line - line_offset} (address 0x{pc:x})"
        return f"*** Program stopped: illegal instruction encoding 0x{encoding:08x} {location}. ***"
    if reason == "max_cycles":
        observed_return = exit_report.get("return_to_zero")
        if observed_return:
            pc = int(observed_return["pc"])
            location = f"at address 0x{pc:x}"
            line = observed_return.get("line")
            if line is not None:
                location = (f"on line {line - line_offset}" if line > line_offset
                            else "in the grader's code")
            return (
                f"*** Program did not terminate within the cycle budget "
                f"(stopped after {exit_report.get('cycles')} cycles). ***\n"
                f"The simulator observed ret {location} return to "
                "address 0, where the program starts again. ret returns to "
                "the address in ra; it does not end the program here.\n"
                "Use the question's exit block (a7 = 93 followed by ecall) "
                "to end your program."
            )
        return (
            f"*** Program did not terminate within the cycle budget (stopped after "
            f"{exit_report.get('cycles')} cycles). ***"
        )
    if reason in ("unsupported_syscall", "input_requested"):
        n = exit_report.get("syscall")
        if reason == "unsupported_syscall":
            lines = [f"*** Your program called ecall with a7 = {n}, which is not "
                     f"a system call the simulator supports ***"]
        else:
            lines = [f"*** Your program called ecall with a7 = {n} (read input), "
                     "but interactive standard-input reads are unavailable for this question ***"]
        if processor in NO_HAZARD_DETECTION:
            lines.append(
                "This processor has no hazard detection, so an ecall can read an "
                "old a7: make sure a7 is set well before the ecall, and do not "
                "change the program exit block."
            )
        return "\n".join(lines)
    return None


def wall_clock_timeout(timeout_ms=None) -> str:
    """The simulator's own wall-clock --timeout fired before --max-cycles did.
    Should not happen with a sensible cycle budget; it is load-dependent."""
    limit = f" ({int(timeout_ms)} ms)" if timeout_ms is not None else ""
    return (f"*** Simulator wall-clock time limit reached{limit}. ***\n"
            "This limit measures elapsed time, not simulated cycles; "
            "the cause is not determined.")


def render_assembly_errors(errors: list, line_offset: int = 0) -> str:
    """ripes-cli's assembler errors, one per line, numbered as in the student's
    own file: `line_offset` grader lines were placed before it (the source
    prologue), so an error inside those is the grader's, not the student's.
    """
    lines = ["*** Your program did not assemble ***"]
    for err in errors:
        line = err.get("line")
        message = err.get("message", "")
        if line is None:
            lines.append(message)
        elif line <= line_offset:
            lines.append(f"in the grader's code that calls your main: {message}")
        else:
            lines.append(f"line {line - line_offset}: {message}")
    return "\n".join(lines)

def render_outputs(outputs_cfg: dict, mem: dict) -> str:
    """Renders the ABI output symbols as one `name = value` line each, in the
    order the question's template parameters declare them.

    A `word_array` with `length_from` is truncated to the length the program
    itself reported: the ABI says that symbol declares the valid prefix, so
    comparing the whole fixed-size buffer would fail on trailing padding the
    student was never required to clear.
    """
    lines = []
    for name, cfg in outputs_cfg.items():
        if cfg.get("type") != "word_array":
            value = _scalar(mem, name)
            lines.append(f"{name} = {'<missing>' if value is None else value}")
            continue

        raw = mem.get(name)
        if raw is None:
            lines.append(f"{name} = <missing>")
            continue

        words = [to_signed32(x) for x in raw]
        length_from = cfg.get("length_from")
        if length_from:
            n = _scalar(mem, length_from)
            if n is None or n < 0 or n > len(words):
                # Don't silently clamp: a nonsense length is a real defect and
                # must not be able to render as a passing answer by accident.
                lines.append(
                    f"{name} = <cannot render: {length_from} = {n} is outside "
                    f"0..{len(words)}>"
                )
                continue
            words = words[:n]

        lines.append(f"{name} = {words}")

    return "\n".join(lines)


def render_cycle_budget(cycles, budget: int) -> str:
    """Renders a pass/fail line for a cycle budget.

    Expressed as text rather than a numeric comparison because CodeRunner's
    standard grader tests equality, not inequality: the reference solution
    renders "cycles: within budget (N)", and any submission over the bound
    renders a different string and therefore fails. Graduated credit comes from
    several questions or rows with different budgets, each carrying its own mark.

    The cycle *count* is deliberately not in the passing string -- only the
    verdict -- so a correct-and-fast submission is not marked wrong for being a
    different kind of fast than the reference.
    """
    if cycles is None:
        return "cycles: unknown (no cycle telemetry)"
    cycles = int(cycles)
    if cycles <= budget:
        return f"cycles: within budget ({budget})"
    return f"cycles: {cycles} exceeds budget {budget}"


def render_instruction_requirement(verdict: Optional[dict]) -> str:
    """Display Ripes' verdict. Instruction policy and source ownership are core.

    Retirement proves execution, not contribution to the algorithm's result.
    Missing/invalid verdicts are infrastructure errors, never student failures.
    """
    if isinstance(verdict, dict) and verdict.get("status") == "met":
        # EqualityGrader must accept every permitted mnemonic, not just the
        # one used by the reference solution.
        return "required instruction: yes"
    if isinstance(verdict, dict) and verdict.get("status") == "not_met":
        requested = verdict.get("requested")
        if (isinstance(requested, list) and requested and
                all(isinstance(name, str) and name for name in requested)):
            return (f"required instruction: none of {', '.join(requested)} "
                    "retired during your run")
    reason = verdict.get("reason", "invalid or missing verdict") if isinstance(verdict, dict) else "missing verdict"
    return ("*** GRADER INTERNAL ERROR (not your fault): the simulator "
            f"could not evaluate the instruction requirement ({reason}) ***")


def abi_violation(missing: list) -> str:
    return (
        f"*** ABI violation: your program does not define {', '.join(missing)} ***\n"
        f"Did you rename, resize or delete the GRADER CONTRACT block?"
    )


def missing_symbols(outputs_cfg: dict, mem: dict) -> list:
    """ABI violation check: --memdump reports a requested label as null when
    the symbol isn't in the assembled program at all (renamed or deleted
    contract block). Worth naming explicitly -- the student's mistake is
    structural, not a wrong value.
    """
    return [name for name in outputs_cfg if mem.get(name) is None]
