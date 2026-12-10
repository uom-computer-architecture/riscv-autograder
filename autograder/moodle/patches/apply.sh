#!/bin/bash
# Apply the reviewed changes to CodeRunner itself, before Moodle starts.
# Safe to rerun; a different upstream revision or incompatible local edits fail
# loudly instead of silently omitting the answer-validation fix.
set -euo pipefail
plugin_dir="${1:?usage: apply.sh /path/to/question/type/coderunner}"
patch_dir="$(cd "$(dirname "$0")" && pwd)"
expected_revision="$(tr -d '\r\n' < "${patch_dir}/coderunner-revision")"
actual_revision="$(git -c safe.directory="${plugin_dir}" -C "${plugin_dir}" rev-parse HEAD)"
if [ "${actual_revision}" != "${expected_revision}" ]; then
    echo "CodeRunner revision ${actual_revision} is unsupported; expected ${expected_revision}." >&2
    echo "Review and rebase the core patches before changing the pinned revision." >&2
    exit 1
fi
for patch_file in "${patch_dir}/"*.patch; do
    if git -c safe.directory="${plugin_dir}" -C "${plugin_dir}" apply --reverse --check "${patch_file}" 2>/dev/null; then
        echo "[coderunner] already applied: $(basename "${patch_file}")"
    else
        git -c safe.directory="${plugin_dir}" -C "${plugin_dir}" apply --check "${patch_file}"
        git -c safe.directory="${plugin_dir}" -C "${plugin_dir}" apply "${patch_file}"
        echo "[coderunner] applied: $(basename "${patch_file}")"
    fi
done
php -l "${plugin_dir}/question.php"
php -l "${plugin_dir}/renderer.php"
php -l "${plugin_dir}/lang/en/qtype_coderunner.php"
