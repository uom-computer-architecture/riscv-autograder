#!/usr/bin/env python3
"""Verify the actual installed ABI and JSON contract, never console patterns."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify(root):
    binary = root / "usr/local/bin/ripes-cli"
    qt = root / "opt/qt"
    assert binary.is_file() and os.access(binary, os.X_OK), f"Not executable: {binary}"
    assert (qt / "plugins/platforms/libqoffscreen.so").is_file(), "Missing offscreen plugin"
    manifest = json.loads((qt / "release-manifest.json").read_text())
    for name, expected in manifest['payload_sha256'].items():
        file = root / name
        assert file.is_file(), f"Missing installed payload: {file}"
        assert hashlib.sha256(file.read_bytes()).hexdigest() == expected, f"Installed file differs: {file}"
    print(f"PASS installed file hashes match {manifest['tag']} / {manifest['ripes_commit']}")
    with tempfile.TemporaryDirectory(prefix="ripes-verify-") as tmp:
        work = Path(tmp)
        # Equivalent to env -i: none of the operator's Qt or loader settings leak.
        env = {"HOME": tmp, "QT_QPA_PLATFORM": "offscreen",
               "LD_LIBRARY_PATH": str(qt / "lib"), "QT_PLUGIN_PATH": str(qt / "plugins")}
        for file in (binary, qt / "plugins/platforms/libqoffscreen.so"):
            check = subprocess.run(["/usr/bin/ldd", str(file)], env=env,
                                   capture_output=True, text=True, timeout=20)
            assert check.returncode == 0 and "not found" not in check.stdout + check.stderr, check.stdout + check.stderr

        def run(source, processor="RV32_SS", flags=()):
            src, out = work / "test.s", work / "result.json"
            src.write_text(source)
            out.unlink(missing_ok=True)
            proc = subprocess.run([str(binary), "--mode", "cli", "--t", "asm", "--src", str(src),
                                   "--proc", processor, "--json", "--all", "--max-cycles", "5000",
                                   "--output", str(out), *flags], env=env, capture_output=True, text=True, timeout=30)
            assert out.is_file(), f"No JSON result: {proc.stderr} {proc.stdout}"
            data = json.loads(out.read_text())
            return proc.returncode, data

        pad = "nop\n" * 8
        source = (".data\nv: .word 0,0,0,0\n.text\nla t0,v\n" + pad +
                  "lw t1,0(t0)\n" + pad + "lw t2,4(t0)\n" + pad +
                  "add t3,t1,t2\n" + pad + "sw t3,8(t0)\nsub t4,t1,t2\n" + pad +
                  "sw t4,12(t0)\nli a7,93\n" + pad + "ecall\n")
        for proc in ("RV32_SS", "RV32_5S", "RV32_5S_NO_FW", "RV32_5S_NO_HZ"):
            code, result = run(source, proc, ["--datainit", "v=20,7", "--memdump", "v:4"])
            assert code == 0 and result["exit"]["reason"] == "normal", result
            assert list(map(int, result["mem"]["v"])) == [20, 7, 27, 13], result
            print(f"PASS {proc}: memory injection, arithmetic, dump, exit")
        _, result = run(source, flags=["--datainit", "v=-8,7", "--memdump", "v:4"])
        assert list(map(int, result["mem"]["v"])) == [4294967288, 7, 4294967295, 4294967281], result
        _, result = run("loop: j loop\n", flags=["--max-cycles", "100"])
        assert result["exit"]["reason"] == "max_cycles", result
        assert int(result["cycles"]) == 100, result
        code, result = run("li a0,1;\n")
        assert code == 1 and result["status"] == "assembly_error", result
        assert result["errors"][0]["line"] == 1 and "use 'la'" not in result["errors"][0]["message"], result
        for processor in ("RV32_SS", "RV32_5S", "RV32_5S_NO_FW", "RV32_5S_NO_HZ"):
            code, result = run(".word 0\n" + pad + "li a7,93\n" + pad + "ecall\n", processor)
            assert code == 1 and result["status"] == "runtime_error", result
            assert result["exit"]["reason"] == "illegal_instruction", result
            assert int(result["exit"]["instruction"]["encoding"]) == 0, result
            assert result["exit"]["instruction"]["line"] == 1, result
        for source, start, status in (("slli a0,a0,1\nli a7,93\necall\n", 1, "met"),
                                      ("j done\nslli a0,a0,1\ndone: li a7,93\necall\n", 1, "not_met"),
                                      ("slli zero,zero,1\nli a7,93\necall\n", 2, "not_met")):
            code, result = run(source, flags=["--require-any-instruction", "sll,slli",
                                             "--instruction-source-start", str(start)])
            assert code == 0 and result["instruction_requirement"]["status"] == status, result
        print("PASS signed values, cycle bound, diagnostics, illegal-instruction faults, core instruction requirements")
    print("ALL CHECKS PASSED - ripes-cli is ready.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"), help="Test a staged installation instead of /")
    args = parser.parse_args()
    try:
        verify(args.root.resolve())
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"VERIFICATION FAILED: {error}\n")
