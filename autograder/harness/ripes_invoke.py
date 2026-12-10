"""Thin wrapper around invoking ripes-cli and parsing its JSON telemetry.

This is the one place that knows the ripes-cli command-line surface, so the
rest of the harness deals in plain Python dicts, not CLI flags.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, field


RIPES_CLI = os.environ.get("RIPES_CLI_PATH", "ripes-cli")


class RipesInvocationError(RuntimeError):
    """ripes-cli produced no result at all: it crashed, or could not start.

    Every outcome the simulator understands -- an assembly error, a bad
    --datainit label, its own --timeout -- comes back as a RunResult with a
    `status`, so this means something is wrong with the grader, not with the
    submission.
    """

    def __init__(self, message: str, stdout: str = "", stderr: str = ""):
        super().__init__(message)
        self.stdout = stdout
        self.stderr = stderr


class RipesTimeoutError(RipesInvocationError):
    """ripes-cli never returned and had to be killed from outside.

    A last-resort guard only. ripes-cli stops by itself at --max-cycles, at its
    own --timeout, and on any syscall that cannot complete headless (see the
    `exit` telemetry), so reaching this means a simulator bug.
    """


@dataclass
class DataInit:
    label: str
    values: list  # ints, written as consecutive 4-byte words


@dataclass
class RunSpec:
    src_path: str
    processor: str
    isa_exts: list = field(default_factory=list)
    reg_init: dict = field(default_factory=dict)  # {"x:10": 7}
    data_init: list = field(default_factory=list)  # list[DataInit]
    max_cycles: int = 0
    memdumps: list = field(default_factory=list)  # ["output_b:64", "output_len"]
    timeout_ms: int = 15000  # wall-clock safety net around --max-cycles
    require_any_instruction: list = field(default_factory=list)
    instruction_source_start: int = 1
    checkpoints: list = field(default_factory=list)


@dataclass
class RunResult:
    # ripes-cli's JSON result. `status` says how the run ended:
    #   "ok"             telemetry keys (exit, regs, mem, cycles, ...) follow
    #   "assembly_error" errors: [{"line": N (1-based) | None, "message": str}]
    #   "input_error"    kind: "unknown_symbol" | "invalid_value", symbol, value
    #   "timeout"        ripes-cli's own wall-clock --timeout
    #   "runtime_error"  structured exit/instruction fault observation
    #   "infrastructure_error" required execution observations unavailable
    telemetry: dict
    stdout: str
    stderr: str

    @property
    def status(self) -> str:
        return self.telemetry.get("status", "ok")


def _fmt_values(values: list) -> str:
    return ",".join(str(v) for v in values)


def _as_text(v) -> str:
    """TimeoutExpired carries whatever was captured before the kill, and it is
    bytes even when the subprocess was opened in text mode."""
    if v is None:
        return ""
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)


def run(spec: RunSpec) -> RunResult:
    """Runs ripes-cli per `spec` and returns its JSON result.

    An assembly error, a bad --datainit label or ripes-cli's own timeout is a
    RunResult whose `status` says so; a run that hits --max-cycles or stops on
    a syscall is status "ok" with the reason in the `exit` telemetry. Raises
    RipesInvocationError only when ripes-cli produced no result at all.
    """
    with tempfile.TemporaryDirectory(prefix="ripes-run-") as tmpdir:
        out_path = os.path.join(tmpdir, "result.json")

        # Resolve before we hand ripes-cli a cwd of tmpdir, or any relative
        # --src silently stops existing. The CodeRunner template writes the
        # student's answer to a plain "student.s" in the job's working
        # directory, so this is the normal case, not an edge case.
        src_path = os.path.abspath(spec.src_path)

        cmd = [
            RIPES_CLI,
            "--mode", "cli",
            # Assembly only. The C source lane was removed from this integration:
            # CodeRunner grades C natively, and Ripes' C path additionally
            # needed a ~1 GB RISC-V toolchain in the image for no observable
            # this grader could not get from assembly.
            "--t", "asm",
            "--src", src_path,
            "--proc", spec.processor,
            "--json",
            "--all",
            "--output", out_path,
            "--timeout", str(spec.timeout_ms),
        ]

        if spec.isa_exts:
            cmd += ["--isaexts", ",".join(spec.isa_exts)]

        if spec.require_any_instruction:
            cmd += ["--require-any-instruction", ",".join(spec.require_any_instruction),
                    "--instruction-source-start", str(spec.instruction_source_start)]

        for rf, entries in spec.reg_init.items():
            # entries: {idx: value}
            joined = ",".join(f"{idx}={val}" for idx, val in entries.items())
            cmd += ["--reginit", f"{rf}:{joined}"]

        if spec.max_cycles:
            cmd += ["--max-cycles", str(spec.max_cycles)]

        for d in spec.data_init:
            cmd += ["--datainit", f"{d.label}={_fmt_values(d.values)}"]

        for dump in spec.memdumps:
            cmd += ["--memdump", dump]

        for checkpoint in spec.checkpoints:
            cmd += ["--checkpoint", checkpoint]

        env = dict(os.environ)
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        env.setdefault("HOME", tmpdir)
        # Jobe's sandbox (runguard) strips the environment before running a
        # submitted job -- confirmed empirically: this harness works when
        # invoked directly (docker run / scripts/smoke_test.sh) but a real
        # Jobe/CodeRunner "Check" fails with "cannot open shared object file"
        # for libQt6Charts.so.6 because Docker's own ENV LD_LIBRARY_PATH /
        # QT_PLUGIN_PATH (set in Dockerfile.ripes / Dockerfile.jobe) never
        # reaches the actual sandboxed process. Set these explicitly here
        # rather than relying on any inherited environment.
        env.setdefault("LD_LIBRARY_PATH", "/opt/qt/lib")
        env.setdefault("QT_PLUGIN_PATH", "/opt/qt/plugins")

        # Last-resort wall around ripes-cli, in case it ever hangs in a way it
        # does not detect itself. stdin is empty: a read syscall must see the
        # end of input, not the harness' own stdin (the job JSON, in Jobe).
        try:
            proc = subprocess.run(
                cmd,
                cwd=tmpdir,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=(spec.timeout_ms / 1000.0) + 5,
            )
        except subprocess.TimeoutExpired as e:
            raise RipesTimeoutError(
                "ripes-cli did not return and was killed",
                stdout=_as_text(e.stdout),
                stderr=_as_text(e.stderr),
            ) from e

        # ripes-cli writes a result on every outcome it understands, success
        # or not; a missing or unreadable one means it crashed.
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                telemetry = json.load(f)
        except (OSError, ValueError) as e:
            raise RipesInvocationError(
                f"ripes-cli exited with status {proc.returncode} and no result",
                stdout=proc.stdout,
                stderr=proc.stderr,
            ) from e

        return RunResult(telemetry=telemetry, stdout=proc.stdout, stderr=proc.stderr)
