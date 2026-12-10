==============================================================================
Upgrade/install Ripes CLI in the existing Jobe sandbox
==============================================================================
Distribution: @TAG@
Auto-grader source: @PARENT@
Ripes source: @RIPES@
Runtime package: @ARCHIVE@
Runtime SHA-256: @SHA256@
Platform: Ubuntu 22.04+ x86-64 (verified on 22.04, 24.04 and the pinned Jobe image)
Qt runtime: 6.10.3, bundled. No compiler, Qt SDK, or RISC-V toolchain is required.
Support: https://github.com/uom-computer-architecture/riscv-autograder/issues

Download the named runtime archive, this readme, verify.sh, and SHA256SUMS from
the SAME release. Do not use GitHub's automatic "Source code" downloads as the
runtime. This is the same native tarball format used for the existing live
installation; no replacement Jobe image or new language plugin is needed.

1. CHECK DOWNLOADS AND PREREQUISITES
------------------------------------------------------------------------------
    sha256sum --check --ignore-missing SHA256SUMS

Confirm the runtime archive and verify.sh both report OK. Install inside the
Jobe execution environment, not just on the outer Docker host. On a container
deployment run the server-side commands below inside that existing container
as root. On a native Jobe host run them as root on the host.

Most system libraries are already installed. Only if verification reports a
missing library, install the appropriate prerequisites (no Qt distro packages):

Ubuntu 22.04:
    apt-get install -y --no-install-recommends python3 ca-certificates libgl1 \
      libopengl0 libegl1 libglx0 libglib2.0-0 libdbus-1-3 libfontconfig1 \
      libfreetype6 libxkbcommon0 libx11-6 libxcb1
Ubuntu 24.04 / 26.04: same list, replace libglib2.0-0 with libglib2.0-0t64.

Use the host's maintained Ubuntu packages. Other distributions and CPU
architectures have not been verified by this release. There are no student
submissions or production credentials in these downloads.

2. PREPARE AN UPGRADE / BACK UP
------------------------------------------------------------------------------
Pause new grading requests and let active Jobe jobs finish before replacing
files. Save the previous delivery's readme and verify.sh as well as these files:

    BACKUP=/root/ripes-backup-$(date -u +%Y%m%dT%H%M%SZ).tar.gz
    tar czf "$BACKUP" -C / usr/local/bin/ripes-cli opt/qt

This backup command is for an existing installation. Skip it on a fresh host.
Record the backup path. Back up the Moodle prototype/support files separately
before any corresponding Moodle update. Do not regrade historical attempts.

3. EXTRACT AND INSTALL (SAME PATHS AS THE PREVIOUS DELIVERY)
------------------------------------------------------------------------------
    PACK=$(mktemp -d /tmp/ripes-pack.XXXXXX)
    tar xzf @ARCHIVE@ -C "$PACK"
    mkdir -p /usr/local/bin /opt/qt
    cp -a "$PACK/opt/qt/lib/." /opt/qt/lib/
    mkdir -p /opt/qt/plugins
    cp -a "$PACK/opt/qt/plugins/." /opt/qt/plugins/
    cp -a "$PACK/opt/qt/licenses" /opt/qt/
    cp -a "$PACK/opt/qt/release-manifest.json" /opt/qt/
    cp -a "$PACK/usr/local/bin/ripes-cli" /usr/local/bin/ripes-cli
    chmod 0755 /usr/local/bin/ripes-cli

The required locations remain:
    /usr/local/bin/ripes-cli
    /opt/qt/lib
    /opt/qt/plugins

The grader explicitly supplies the library/plugin paths after Jobe clears the
environment. Do not rely on shell profiles or globally replace the system Qt.
The archive also includes /opt/qt/licenses and release-manifest.json.
Keep PACK until verification succeeds; then remove that specific temporary
directory. Do not delete /opt/qt as an upgrade or rollback shortcut.

4. VERIFY BEFORE RESUMING GRADING
------------------------------------------------------------------------------
    sh verify.sh

This standalone script uses python3, clears inherited environment settings,
and checks exact JSON values: shared libraries, four processor models, memory
injection/dump, signed values, cycle bounds, assembler diagnostics, illegal
instruction faults, and core
executed-instruction verdicts. It prints ALL CHECKS PASSED and exits 0 only on
success. It never changes marks or installs anything.

For the actual sandbox path, extract the matching Moodle integration archive
on an administrative workstation and run its verification script:

    python3 autograder/release/verify_jobe.py --url https://YOUR-JOBE/jobe/index.php/restapi

If required, supply the API key using the JOBE_API_KEY environment variable.
The verifier submits bundled public reference/negative-control programs only;
it does not read live student answers or modify Moodle questions. A successful
shell check alone cannot prove runguard can launch the simulator.

5. MATCHING MOODLE UPDATE (MOODLE ADMINISTRATOR / TA)
------------------------------------------------------------------------------
The separately downloadable moodle-integration-@TAG@.tar.gz contains the exact
prototype, three support modules, example question XML, public verification
fixtures, and CodeRunner core patches that match this runtime.

Existing bank: edit the existing RISC-V prototype and replace its template and
support files in place. Preserve course-specific parameters. Do not import a
duplicate prototype or replace live exercises with demo fixtures. Apply the
core patches according to moodle/patches/README.md; the installer rejects
unsupported CodeRunner revisions or conflicting edits. Purge Moodle caches
and restart PHP workers as that guide specifies. Keep the preload_comparison
and review_mark_policy prototype parameters from the supplied XML.

If upgrading from the original source-only instruction check, save questions with executed-instruction requirements
with Validate on save to refresh its stable "required instruction: yes" marker.
Keep quiz grading policies and historical marks. A fresh bank may import the
prototype first and example questions second through the normal Moodle UI.

6. ROLLBACK / PERSISTENCE
------------------------------------------------------------------------------
On failed verification keep grading paused and restore the matching previous
Moodle support files if they were changed. Before extraction, move the failed
runtime aside so files introduced by the new release cannot remain in the
restored Qt directory:

    FAILED=/root/ripes-failed-$(date -u +%Y%m%dT%H%M%SZ)
    mkdir -p "$FAILED"
    mv /opt/qt "$FAILED/qt"
    mv /usr/local/bin/ripes-cli "$FAILED/ripes-cli"
    tar xzf "$BACKUP" -C /
    sh /path/to/previous-delivery/verify.sh

Resume only after the restored version verifies. Do not remove the existing
runtime or reset Jobe, its users, API keys, other languages, or databases.

If Jobe is recreated from an image, add the documented system prerequisites
and copy the archive's files to those same paths in your site's existing Jobe
Dockerfile. A manual change in a running container is lost when it is rebuilt.
This release contains a native runtime archive, not a replacement Docker image.

Sources/licenses and a manifest are on the same release page. The release
manifest distinguishes the package version from upstream Ripes' GUI version.
