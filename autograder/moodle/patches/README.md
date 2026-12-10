# CodeRunner core patches

`coderunner-preload-comparison.patch` fixes issue #14 in CodeRunner's
`qtype_coderunner_question::validate_response`, which owns gradability and
completeness. It adds an opt-in `preload_comparison: "trim_lines"` template
parameter. The RISC-V prototype supplies it, and derived questions inherit it
through CodeRunner's ordinary template-parameter merge.

For this policy, comparison normalises CRLF/CR line endings, removes blank
lines, and trims spaces/tabs at line edges. Instruction text, internal spaces,
comments and quoted strings remain significant. It compares only with the
starter; it does not decide whether a student's algorithm is correct. Stored
responses, response-change detection and sandbox source are unchanged.
Formatting-only starters use CodeRunner's existing unchanged-answer path and
finish as unanswered with zero credit. The feedback explains that blank lines
or indentation do not count as a solution.

This policy is suitable for the supplied assembly starters. Do not enable it
for indentation-sensitive languages or starters with multiline string literals.
Questions without the parameter retain CodeRunner's original comparison.

## Installation

The tested base is upstream CodeRunner **5.10.1**, commit
`1dbc14bbec3f30860c4116440633a3dfaffe477f`, recorded in `coderunner-revision`.
The local Compose bootstrap fetches that exact commit on a fresh installation
and invokes `apply.sh` on both fresh and existing installations. The patch
directory is mounted read-only; the patch modifies the installed plugin core.
No database schema change or Jobe/Ripes image rebuild is needed.

For an existing deployment at the pinned revision, copy this directory to the
Moodle host and run:

```bash
bash /path/to/patches/apply.sh /path/to/moodle/question/type/coderunner
php /path/to/moodle/admin/cli/purge_caches.php
```

Restart PHP workers if their OPcache does not validate changed files. Then edit
the existing RISC-V prototype's Template parameters to include
`"preload_comparison": "trim_lines"` and `"review_mark_policy": "best_check"`.
Keep any other parameters. Do not import
a duplicate prototype into a live bank; see `docs/gotchas.md`.

For a fresh local stack, import the current prototype and question XML, then
run `scripts/test_preload_validation.php` and `scripts/test_grouped_grading.php`
through Moodle. Also run `scripts/test_review_marks.php` for persisted attempts
and their rendered reviews. The regression scripts expect the checkout mounted
at `/repo`.
`scripts/test_coderunner_patches.sh /path/to/coderunner` verifies fresh patch
application, idempotence, and rejection of unsupported revisions or conflicting
core edits in a disposable copy of the plugin.

An unsupported revision or incompatible local edit stops bootstrap. Review and
rebase the patch, rerun the regressions, then update `coderunner-revision` when
upgrading CodeRunner. Do not bypass the failure or compensate in the harness.
The patches do not migrate previous quiz attempts or alter banked marks.

## Best-mark review (issue #15)

`coderunner-best-mark-review.patch` fixes CodeRunner's **core renderer**. The
RISC-V prototype opts in with `"review_mark_policy": "best_check"`. The existing
adaptive best-mark policy remains in force: graded Checks and the final
submission may improve the mark; Prechecks cannot. Review explains the policy,
labels the latest submitted source and most recent test results, and shows the
source and stored results that earned a positive kept mark when they differ.
This is a presentation change; it does not change quiz behaviour or penalties.

The renderer selects the step that first raised Moodle's stored cumulative
fraction to the kept mark. Selecting the last step with that fraction would
incorrectly select a later failing answer. It uses Moodle's restricted-history
attempt API to resolve source inherited from previous steps, including final
grading steps with no answer of their own. It never re-runs a sandbox job or
derives a mark from program output. Saved ungraded edits also get an explicit
notice and the source associated with the most recent test results.

Editable attempts and questions without the opt-in retain upstream rendering.
Hidden marks suppress this additional history; CodeRunner's normal feedback
settings and hidden-test permissions apply to both result sets. Manual grades
are not attributed to an automatic Check. The opt-in is for plain source answers
such as this prototype; attachment questions are excluded. Zero-credit attempts
retain the normal review because no earlier positive mark needs explanation.

Existing deployments need both core patches and the new parameter added to the
existing prototype, alongside `preload_comparison`. Keep exercise parameters
and quiz grading settings. Apply the cache purge/PHP restart steps above.
Existing attempts can use their saved history immediately once the prototype
parameter is enabled; no regrading, re-import or attempt migration is required.
Check a historical best-then-failing attempt after installation to confirm the
kept answer, latest answer and both result sets are clearly labelled.
