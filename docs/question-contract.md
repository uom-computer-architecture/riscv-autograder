# Question contract

A question definition contains `config` and `tests`. Optional `title`, `prompt`, `defaultgrade` and `expected` fields are used by the generic XML exporter. A test row is an input object or a list of input objects. Every input in a grouped row starts from a fresh simulator, and the whole rendered row must match its expected output.

## Registers and memory

Use `lane: registers`, `inputs: {"a1": {"type": "register"}}` and `reg_outputs: ["a0"]` for register questions. A `source_prologue` may call `main` and exit after it returns. Without a caller, `ret` does not terminate execution.

Use `lane: abi` for labelled memory. Declare input symbols under `inputs` and result symbols under `outputs`. Scalar words use `type: word`. Arrays use `type: word_array` with `max` giving the reserved word count. An array output can use `length_from` to name a scalar output that holds its used length. Preserve the labels and allocation layout in starter code.

Set `processor`, `isa_exts` and `max_cycles` explicitly. Run the reference on that exact model, especially when testing hazards or cycle counts. Ripes ISA simulator models without the required retirement evidence are rejected. See the synthetic fixtures for complete definitions.

## Executed instructions

`require_any_instruction: ["sll", "slli"]` requires at least one listed instruction to retire in the submitted source for each input. Dead code and grader prologue instructions do not qualify. Execution evidence does not prove that the instruction contributes to the answer.

## Checkpoints

Add a standalone comment such as `# @checkpoint stored` before an instruction. Declare `checkpoints.stored.outputs` in the instructor configuration. The snapshot is taken before that instruction executes and execution then continues. The optional `visit` selects a loop visit and defaults to 1. Put the expected snapshot values in CodeRunner's expected output, never in submission comments.

Checkpoints support the single-issue models covered by `test_checkpoints.py`. Dual-issue checkpoint requests are rejected. Limits are 32 named checkpoints, 256 words per output, 1024 words in total and visits from 1 to 10000. Missing or unreached markers produce feedback that fails comparison.

## Export a private question bank

Keep the engine outside your private exercise directory and pass paths explicitly.

```sh
python3 ENGINE/autograder/moodle/build_questions.py   --exercises PRIVATE/autograder/exercises   --manifest PRIVATE/course/labs.json --output PRIVATE/dist/labs.xml
```

A manifest is a JSON list with `dir`, and optional `name`, `text`, `reference`, `starter` and `answerboxlines`. Each directory contains `question.json`, `reference.s` and `starter.s`. Without stored expected values, use Moodle's Validate on save to fill them from the reference. `--run-references` computes them with the locally installed pinned CLI. Add `--image IMAGE` to run them in a local Jobe image instead.

Import the prototype once before importing derived questions. Update an existing prototype in place during upgrades. Keep expected outputs and hidden test cases in the private repository.
