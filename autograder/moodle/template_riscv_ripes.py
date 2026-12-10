"""Template for the `riscv_ripes` CodeRunner question type (combinator).

This is the source of truth for the prototype's Template field. It is embedded
into prototype_riscv_ripes.xml by build_prototype.py -- edit it here and
regenerate, never by hand in the XML.

CodeRunner Twig-expands this into the python3 program it sends to Jobe as the
job's sourcecode. The harness modules (runner.py, ripes_invoke.py, checks.py)
travel with it as prototype support files and land in the same working
directory, so `python3 runner.py` and its sibling imports just resolve.

Answers are RISC-V assembly. There is no C lane: CodeRunner already grades C
natively, so C questions can use its standard question types.

This file does no grading. It marshals three things into the harness:
  - the question's Template parameters  -> the lab config
  - the test-case table's Test code     -> an input object or list per row
  - the student's answer                -> student.s
and writes the harness's output straight back out. CodeRunner splits that
output on SEPARATOR and grades each block against the matching test case's
Expected output column with the standard equality grader -- so marks, hidden
rows, partial credit and the results table stay CodeRunner's job.

Twig variables used (all verified against qtype_coderunner):
  QUESTION.parameters  the merged prototype+question template parameters
  TESTCASES            the test-case rows (combinator runs get all of them)
  STUDENT_ANSWER       the raw answer-box text
The `e('py')` escaper is qtype_coderunner_escapers::python -- it makes
arbitrary student text safe inside a Python string literal.
"""
import json
import subprocess
import sys

# Must match <testsplitterre> in the prototype XML and DEFAULT_SEPARATOR in
# runner.py. CodeRunner's standard combinator separator.
SEPARATOR = "#<ab@17943918#@>#"

# Kept as a plain (non-f) string on purpose. Twig expands this file before
# Python ever sees it, and it reads two consecutive open braces as the start of
# a print tag -- so the doubled braces an f-string needs in order to emit one
# literal brace would make Twig fail the entire question at save time with
# "Unexpected token punctuation of value :". Single braces are invisible to
# Twig, so build the example here and interpolate it below.
#
# (This comment deliberately spells that out in words: a literal example would
# trip the very thing it describes, and build_prototype.py's check_twig would
# reject this file. Which is the point of that check.)
JSON_EXAMPLE = '{"input_n": 4, "input_a": [1, 2, 3, 4]}'

# The lab config: processor, ISA extensions, cycle budget, ABI symbols, lane.
# json_encode then e('py') means the value is valid JSON inside a valid Python
# string literal regardless of what the TA typed.
CONFIG = json.loads("""{{ QUESTION.parameters | json_encode | e('py') }}""")

# One raw Test code cell per test case, in table order.
RAW_TESTS = [
{% for TEST in TESTCASES %}
    """{{ TEST.testcode | e('py') }}""",
{% endfor %}
]

STUDENT_FILE = "student.s"
with open(STUDENT_FILE, "w") as f:
    f.write("""{{ STUDENT_ANSWER | e('py') }}""")

tests = []
for i, raw in enumerate(RAW_TESTS):
    # An empty Test code cell means no injected input.
    if not raw.strip():
        tests.append({})
        continue
    try:
        tests.append(json.loads(raw))
    except ValueError as e:
        # A malformed Test code cell is a question-authoring error. Fail loudly
        # and specifically rather than letting it read as a wrong answer.
        print(
            f"*** GRADER CONFIGURATION ERROR in test case {i + 1}: Test code is "
            f"not valid JSON ({e}). Expected something like "
            f"{JSON_EXAMPLE} ***",
            file=sys.stderr,
        )
        sys.exit(1)

job = {"config": CONFIG, "tests": tests, "separator": SEPARATOR}

# The harness enforces its own, smaller total budget and should always come
# back well inside this one. This is the outer backstop: if it is ever hit, the
# alternative is an unhandled TimeoutExpired, which reaches the student as a
# Python traceback instead of a result.
try:
    proc = subprocess.run(
        ["python3", "runner.py", "--student", STUDENT_FILE],
        input=json.dumps(job),
        capture_output=True,
        text=True,
        timeout=CONFIG.get("harness_timeout", 55),
    )
except subprocess.TimeoutExpired:
    print(
        "*** GRADER TIMEOUT (not your fault) ***\n"
        "The grader did not finish within its time limit. This is an "
        "infrastructure problem rather than a fault in your program -- please "
        "report it, quoting this question.",
        file=sys.stderr,
    )
    sys.exit(1)

# stdout must carry the harness output and nothing else: CodeRunner splits it
# on SEPARATOR and pairs block i with test case i, so a stray print here would
# misalign every result.
sys.stdout.write(proc.stdout)
if proc.returncode != 0:
    sys.stderr.write(proc.stderr)
