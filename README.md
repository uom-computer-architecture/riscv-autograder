# RISC-V autograder

Run RISC-V assembly questions through Moodle CodeRunner, Jobe and Ripes. The harness produces deterministic output for CodeRunner's equality grader, which owns marks and partial credit.

This repository contains the reusable engine, deployment tools, CI and synthetic examples. Keep course questions, reference answers, hidden tests and submissions in a separate private repository. No course repository is required to build or test this engine.

## What it supports

- Register and memory inputs and outputs, with a fresh simulator for every input.
- Grouped inputs where all cases in a row must match for that row's mark.
- Executed-instruction requirements checked by the Ripes core.
- Memory snapshots at named source comments, followed by continued execution.
- Structured assembler diagnostics, illegal-instruction detection and execution limits.
- Native Ubuntu x86-64 packages for an existing Jobe installation.

## Start here

IT should use the [release packages](https://github.com/uom-computer-architecture/riscv-autograder/releases) and their generated installation guide. [Release documentation](autograder/release/README.md) covers builds, verification and rollback.

Question authors should read [the question contract](docs/question-contract.md). The three examples in `autograder/exercises/` are synthetic fixtures written for this repository. They are safe to import into a disposable development course.

```sh
git clone --recurse-submodules https://github.com/uom-computer-architecture/riscv-autograder.git
cd riscv-autograder
python3 -m unittest discover -s autograder/release/tests -v
python3 autograder/scripts/test_grouped_rows.py
python3 autograder/scripts/check_publication.py
```

[Development setup](docs/development.md) explains the local Moodle stack and simulator tests. [Architecture](docs/architecture.md) explains what belongs in the engine and what belongs in a course.

## Contributions and licensing

The grader's original code is licensed under the [MIT license](LICENSE). Ripes, Qt, CodeRunner and other third-party components retain their own licenses, including the applicable upstream terms for the CodeRunner patches. See `autograder/release/THIRD-PARTY-NOTICES.txt` for those terms and source distribution requirements.

Keep changes independent of any institution's assessments. Use synthetic inputs and expected results in bug reports and tests.
