#!/usr/bin/env python3
"""Generates prototype_riscv_ripes.xml from the template and the harness.

    python3 moodle/build_prototype.py          # writes moodle/prototype_riscv_ripes.xml

The prototype is a Moodle question XML file carrying the `riscv_ripes`
CodeRunner question type: its combinator template, and the three harness
modules embedded as base64 support files. Importing it into a course question
bank is the whole installation -- the Jobe server is not touched.

This exists so the XML can never drift from harness/. The harness is the thing
that actually grades; hand-editing a base64 blob in an XML file to fix a
grading bug is not a workflow anyone should have.

Field names and element order follow the authoritative schema in
qtype_coderunner's own db/builtin_PROTOTYPES.xml. Two of them matter enough to
call out:
  - <testsplitterre> must match SEPARATOR in the template and runner.py.
  - support files live inside <testcases> as <file> elements (see
    questiontype.php export_to_xml, "Add datafiles within the scope of the
    <testcases> element").
"""
from __future__ import annotations

import base64
import os
import re
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
AUTOGRADER = os.path.dirname(HERE)

# The harness modules, shipped as prototype support files. CodeRunner uploads
# them into every derived question's Jobe job working directory (write-
# protected there), which is why nothing needs to be baked into the image.
HARNESS_FILES = ["runner.py", "ripes_invoke.py", "checks.py"]

TEMPLATE_FILE = os.path.join(HERE, "template_riscv_ripes.py")
OUTPUT_FILE = os.path.join(HERE, "prototype_riscv_ripes.xml")

# Must match SEPARATOR in template_riscv_ripes.py and DEFAULT_SEPARATOR in
# harness/runner.py. This is the regex CodeRunner splits combinator output on.
TEST_SPLITTER_RE = r"|#<ab@17943918#@>#\n|ms"

# Ace editor mode for the student's answer box. `language` is python3 because that
# is what Jobe runs, while submitted answers are assembly.
#
# "mips", not "riscv": there is no RISC-V Ace mode to ask for. CodeRunner 5.10.1
# ships 175 modes and the only assembly ones are `mode-assembly_x86.js` and
# `mode-mips.js` (checked directly against an installed
# question/type/coderunner/ace/). An earlier "assembly_riscv" here was a guess,
# and an unrecognised mode degrades silently to plain text -- so it looked
# deliberate while giving students no highlighting at all.
#
# MIPS is close enough to be useful: register names, mnemonics, the `.data` /
# `.text` directives and `#` comments all highlight correctly. Getting true
# RISC-V highlighting would mean shipping a custom Ace mode into the Moodle
# install, which is a server modification, and this project's whole premise is
# that curriculum changes never need one.
#
# acelang is NOT in CodeRunner's noninherited_fields(), so derived questions
# inherit it. Every question is assembly, so none of them override it.
ACELANG = "mips"

# Sandbox parameters, sent by CodeRunner with each submission -- no server-side
# configuration is implied by any of them.
#
# memorylimit 0 = unlimited, but not because the grader is memory-hungry: it is
# measured at ~27 MB RSS per ripes-cli process, and grading passes at a 400, 200
# or even 100 MB cap. (Jobe's own Python3Task already raises the default to 1000
# for python3 jobs, which these are.) 0 simply removes a variable rather than
# buying headroom. An earlier comment here claimed 150-250 MB RSS and that
# Jobe's 400 MB default was too low; both were guesses, and both were wrong.
#
# cputime is generous because every test pays a fresh Qt startup; raise it per
# question for labs with many test cases, and keep it above the template's
# harness_timeout.
SANDBOX_PARAMS = '{"cputime": 60, "memorylimit": 0, "numprocs": 100}'

# The student-facing results table: a tick/cross, then the input vector, then
# expected vs. got, then a tick/cross. CodeRunner's default would head the first
# column "Test", which is right for a python3 question where the cell holds code
# to run -- here it holds the grader-injected input, so say so.
#
# Each entry is [header, test-result field]. CodeRunner suppresses any column
# that is blank in every row, so an exercise with no injected input would
# collapse to just Expected and Got on its own.
RESULT_COLUMNS = '[["Input", "testcode"], ["Expected", "expected"], ["Got", "got"]]'

DESCRIPTION = """<p>Question type for auto-graded RISC-V exercises run under
<b>ripes-cli</b>. Do not answer or edit this question directly &mdash; it is a
CodeRunner <i>prototype</i>, the equivalent of a base class.</p>

<p>To build a lab question, create a new CodeRunner question, choose
<b>riscv_ripes</b> as the question type, and fill in:</p>
<ul>
<li><b>Template parameters</b> &mdash; the lab config (lane, processor,
isa_exts, max_cycles, inputs, outputs). Copy the <code>config</code> object from
the lab's <code>question.json</code> in the course repo.</li>
<li><b>Test cases</b> &mdash; each Test code cell is a JSON input object, e.g.
<code>{"input_n": 4, "input_a": [1,2,3,4]}</code>, or a nonempty list of input
objects. Use a list to group different expected answers into one graded row:
every case must match to earn that row's mark. Partial credit remains between
rows. This avoids awarding marks for a constant answer. Leave
Expected output <b>blank</b>. Tick <i>Use as example</i> on the rows students
may see; leave it unticked for hidden tests.</li>
<li><b>Sample answer</b> &mdash; the TA reference solution.</li>
<li><b>Answer box preload</b> &mdash; the starter file given to students.</li>
</ul>

<p>Then tick <b>Validate on save</b> and save: CodeRunner runs the sample answer
against every test case and fills in the Expected output column for you. Adding
or editing a lab never requires access to the Jobe server.</p>"""


def fields(template: str):
    """The question's fields in export order, as (name, value, use_cdata)."""
    return [
        ("defaultgrade", "1.0000000", False),
        ("penalty", "0.0000000", False),
        ("hidden", "0", False),
        ("idnumber", "", False),
        ("coderunnertype", "riscv_ripes", False),
        # 2 = user-defined prototype (1 is reserved for CodeRunner's built-ins).
        ("prototypetype", "2", False),
        # 0 = award partial credit per passing test.
        # NOTE: allornothing is in noninherited_fields(), so setting it here is
        # NOT enough -- every derived question must set it too, or it silently
        # defaults to 1 and partial credit is off. See docs/gotchas.md.
        ("allornothing", "0", False),
        ("penaltyregime", "10, 20, ...", False),
        # 2 = PRECHECK_EXAMPLES: the Check button runs the "Use as example"
        # tests only: free pre-submission testing against the public tests.
        # Also noninherited -- same caveat as allornothing above.
        ("precheck", "2", False),
        ("hidecheck", "0", False),
        ("showsource", "0", False),
        ("answerboxlines", "24", False),
        ("answerboxcolumns", "100", False),
        ("answerpreload", "", False),
        ("globalextra", "", False),
        ("useace", "1", False),
        ("resultcolumns", RESULT_COLUMNS, True),
        ("template", template, True),
        ("iscombinatortemplate", "1", False),
        ("allowmultiplestdins", "0", False),
        ("answer", "", False),
        ("validateonsave", "0", False),
        ("testsplitterre", TEST_SPLITTER_RE, True),
        ("language", "python3", False),
        ("acelang", ACELANG, False),
        ("sandbox", "", False),
        # The standard grader. CodeRunner compares each block of our output to
        # the test case's Expected output; we make no pass/fail decision.
        ("grader", "EqualityGrader", False),
        ("cputimelimitsecs", "", False),
        ("memlimitmb", "", False),
        ("sandboxparams", SANDBOX_PARAMS, True),
        # CodeRunner core implements the answer-validation and review policies.
        # Requires both reviewed patches in patches/ on the server.
        ("templateparams", '{"preload_comparison": "trim_lines", "review_mark_policy": "best_check"}', True),
        # 0: the template reads QUESTION.parameters directly rather than relying
        # on each key being hoisted into the Twig global namespace.
        ("hoisttemplateparams", "0", False),
        ("extractcodefromjson", "1", False),
        ("templateparamslang", "twig", False),
        ("templateparamsevalpertry", "0", False),
        ("templateparamsevald", "", False),
        ("twigall", "0", False),
        ("uiplugin", "ace", False),
        ("uiparameters", "", False),
        ("attachments", "0", False),
        ("attachmentsrequired", "0", False),
        ("maxfilesize", "0", False),
        ("filenamesregex", "", False),
        ("filenamesexplain", "", False),
        ("displayfeedback", "1", False),
        ("giveupallowed", "0", False),
        ("prototypeextra", "", False),
    ]


# Every Twig construct the template is allowed to contain. Twig expands the
# template before Python ever sees it, so an *accidental* "{{" -- most easily
# introduced by an f-string emitting a literal brace, which requires doubling
# it -- is read as a print tag and fails the whole question at save time with
# a message that points at Twig, not at the line that caused it. Checking here
# turns that into a build error with an obvious cause.
ALLOWED_TWIG = {
    "{{ QUESTION.parameters | json_encode | e('py') }}",
    "{% for TEST in TESTCASES %}",
    "{{ TEST.testcode | e('py') }}",
    "{% endfor %}",
    "{{ STUDENT_ANSWER | e('py') }}",
}

TWIG_TAG_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)


def check_twig(template: str) -> None:
    unexpected = {t for t in TWIG_TAG_RE.findall(template) if t not in ALLOWED_TWIG}
    if unexpected:
        raise ValueError(
            "template contains Twig constructs that are probably accidental:\n  "
            + "\n  ".join(sorted(unexpected))
            + "\n\nIf a literal brace is needed in the generated Python, build it in a "
              "plain (non-f) string constant -- doubling it for an f-string produces "
              "'{{', which Twig parses as a print tag."
        )


def _cdata(text: str) -> str:
    if "]]>" in text:
        raise ValueError("content contains ']]>' and cannot be wrapped in CDATA")
    return f"<![CDATA[{text}]]>"


def _support_file(path: str) -> str:
    with open(path, "rb") as f:
        payload = base64.b64encode(f.read()).decode("ascii")
    return (
        f'      <file name="{os.path.basename(path)}" path="/" '
        f'encoding="base64">{payload}</file>\n'
    )


def build() -> str:
    with open(TEMPLATE_FILE, encoding="utf-8") as f:
        template = f.read()
    check_twig(template)

    body = "".join(
        f"    <{name}>{_cdata(value) if use_cdata else escape(value)}</{name}>\n"
        for name, value, use_cdata in fields(template)
    )
    files = "".join(
        _support_file(os.path.join(AUTOGRADER, "harness", name)) for name in HARNESS_FILES
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- RISC-V autograder: the riscv_ripes CodeRunner question type.
     GENERATED by moodle/build_prototype.py. Do not edit by hand; regenerate
     after any change to moodle/template_riscv_ripes.py or harness/. -->
<quiz>
  <question type="coderunner">
    <name>
      <text>PROTOTYPE_riscv_ripes</text>
    </name>
    <questiontext format="html">
      <text>{_cdata(DESCRIPTION)}</text>
    </questiontext>
    <generalfeedback format="html">
      <text></text>
    </generalfeedback>
{body}    <testcases>
{files}    </testcases>
  </question>
</quiz>
"""


if __name__ == "__main__":
    xml = build()
    with open(OUTPUT_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml)
    print(f"wrote {OUTPUT_FILE} ({len(xml)} bytes, {len(HARNESS_FILES)} support files)")
