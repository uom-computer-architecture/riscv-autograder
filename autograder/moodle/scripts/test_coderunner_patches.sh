#!/bin/bash
# Verify the core patch installer against a disposable copy of an available
# CodeRunner checkout. Needs git and PHP; never modifies the supplied checkout.
set -euo pipefail
source_dir="${1:?usage: test_coderunner_patches.sh /path/to/coderunner}"
patch_dir="$(cd "$(dirname "$0")/../patches" && pwd)"
revision="$(tr -d '\r\n' < "${patch_dir}/coderunner-revision")"
test_dir="$(mktemp -d /tmp/cs2053-coderunner-patches.XXXXXX)"
trap 'rm -rf -- "${test_dir}"' EXIT
plugin_dir="${test_dir}/plugin"
mkdir "${plugin_dir}"
cp -R "${source_dir}/." "${plugin_dir}/"
git -C "${plugin_dir}" reset --quiet --hard "${revision}"

bash "${patch_dir}/apply.sh" "${plugin_dir}"
first_hash="$(git -C "${plugin_dir}" diff | sha256sum)"
bash "${patch_dir}/apply.sh" "${plugin_dir}"
test "${first_hash}" = "$(git -C "${plugin_dir}" diff | sha256sum)"
echo 'PASS fresh installation and idempotent reapplication'

git -C "${plugin_dir}" -c user.name=PatchTest -c user.email=patch-test@example.invalid \
    commit --quiet --allow-empty -m 'Unsupported revision for installer regression'
if bash "${patch_dir}/apply.sh" "${plugin_dir}" > "${test_dir}/wrong-revision.log" 2>&1; then
    echo 'FAIL an unsupported revision was accepted' >&2
    exit 1
fi
grep -q 'is unsupported; expected' "${test_dir}/wrong-revision.log"
echo 'PASS unsupported revision is rejected'

for core_file in question.php renderer.php; do
    git -C "${plugin_dir}" reset --quiet --hard "${revision}"
    printf '<?php\n' > "${plugin_dir}/${core_file}"
    if bash "${patch_dir}/apply.sh" "${plugin_dir}" > "${test_dir}/conflict.log" 2>&1; then
        echo "FAIL an incompatible ${core_file} was accepted" >&2
        exit 1
    fi
    grep -q 'patch does not apply' "${test_dir}/conflict.log"
    echo "PASS incompatible ${core_file} edits are rejected"
done
