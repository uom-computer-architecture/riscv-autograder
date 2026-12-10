# Native Jobe releases

IT downloads the runtime tarball, `readme.txt`, `verify.sh`, and `SHA256SUMS`
from the [latest auto-grader release](https://github.com/uom-computer-architecture/riscv-autograder/releases/latest).
The format and paths match the previous `dist/delivery/` installation:
`/usr/local/bin/ripes-cli`, `/opt/qt/lib`, and `/opt/qt/plugins`. The runtime
supports Ubuntu 22.04+ x86-64, inside an existing Jobe container or on a native
host. Qt 6.10.3 is bundled; other system libraries come from Ubuntu. IT does not
need a compiler, Qt SDK, replacement Jobe image, or new language plugin.

The generated readme supplies the exact package name/hash and the maintenance
window, backup, installation, verification, rollback, and image-persistence
steps. The matching Moodle archive supplies prototype XML, the editable
template, three harness files, public question fixtures, and version-checked
CodeRunner patches. Update an existing prototype in place; avoid duplicate
imports and historical regrading. No workflow deploys to production.

## Build and verification

The reusable workflow runs on relevant PRs and main updates. It builds the
parent's exact Ripes gitlink and nested commits on Ubuntu 22.04 with GCC 11 and
Qt 6.10.3. A writable Git snapshot accommodates the version-header generator.
The three native test executables run directly: this checkout does not
register them with CTest. Tools/actions and corresponding-source downloads
are pinned. The source URL/hash list is in `sources.json`.

The native package contains the executable, its Qt/ICU runtime library
closure, the offscreen plugin, licenses, and a manifest. Build caches, SDKs,
credentials and student audit material are excluded. The corresponding-source
archive includes every nested Git module and resolved CMake dependency;
matching Qt and ICU sources are separate assets. Rebuild instructions and
licenses are in `BUILD-SOURCE.md` and `THIRD-PARTY-NOTICES.txt`.

The same archive bytes install into clean Ubuntu 22.04 and 24.04 containers
using documented prerequisites. `verify.sh` clears inherited environment and
checks installed hashes and exact JSON results. The CLI suite and upgrade/
rollback controls run there too. The Ubuntu 24.04 control uses the previous
published release when available; the first release explicitly tests the
prior-layout backup/restore mechanism. For the actual initial handover, run
`upgrade_test.py --candidate <staged-runtime> --previous <legacy-tarball>`.

The tarball also installs into the pinned standard Jobe image, where the REST
verifier checks all 15 public references plus allowed, absent, dead and
grader-only shifts through runguard. Runtime controls verify that an executed
illegal word produces a fault on every grouped input while a valid raw NOP
leaves the reference output unchanged. Checkpoint controls verify an intermediate
memory value and reject wrong or missing observations even when final memory
is correct. The install jobs also run the checkpoint suite against the delivered
binary. Its URL is supplied by the operator; an
optional API key comes from `JOBE_API_KEY`, never from release files.

Local reproduction (run from the repository root):

```sh
git submodule update --init --recursive
docker build -t native-builder -f autograder/release/Dockerfile.build autograder/release
docker volume create riscv-native-build
docker volume create riscv-native-qt
mkdir -p dist/native-delivery tmp/source-cache
docker run --rm -v "$PWD:/repo:ro" -v riscv-native-build:/build \
  -v riscv-native-qt:/opt/qt -v "$PWD/dist/native-delivery:/output" \
  -v "$PWD/tmp/source-cache:/sources" native-builder bash -ec '
    if [ ! -x "$QT_ROOT/bin/qmake" ]; then
      /opt/aqt/bin/aqt install-qt linux desktop 6.10.3 linux_gcc_64 -m qtcharts -O /opt/qt
    fi
    bash /repo/autograder/release/build.sh /build/ripes
    python3 /repo/autograder/release/package.py --build /build/ripes --qt "$QT_ROOT" \
      --source-cache /sources --output /output --tag ci-local
  '
```

Use an empty output directory per package. Component versions, source commits,
compiler and installed hashes are in the manifest. Ubuntu security updates may
change rebuilt binary hashes; install tests verify one built archive.

## Publishing

After the workflow PR merges, push the next unused stable version tag on the
desired main commit, for example:

```sh
git switch main
git pull --ff-only
git tag v1.0.0
git push origin v1.0.0
```

`v1.0.0` is an example, not a tag created by this PR. The release workflow
resolves the existing tag to a commit, invokes the complete verification
pipeline, uploads all assets into a draft, then publishes Latest. Only the
publishing job has `contents: write`; the organisation must permit that normal
workflow permission. Opening or merging a PR does not create a release.

Rerun a failed workflow or manually dispatch it for the same existing tag to
finish a draft. Published releases cannot be overwritten: use a new version
tag for fixes. Invalid/prerelease tags do not publish Latest. Uploading before
publication is compatible with GitHub immutable releases.
