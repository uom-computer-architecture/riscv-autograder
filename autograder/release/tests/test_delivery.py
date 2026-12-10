import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_assets
import clone_source
import package
import publish
import previous_release


class Delivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.output = self.base / 'output'
        self.output.mkdir()

    def candidate(self, member='usr/local/bin/ripes-cli'):
        metadata = {'tag': 'v1.2.3', 'autograder_commit': 'abc', 'ripes_commit': '1234567',
                    'qt_version': '6.10.3', 'payload_sha256': {}}
        (self.output / 'release-manifest.json').write_text(json.dumps(metadata))
        archive = self.output / 'ripes-cli-jobe-1234567.tar.gz'
        with tarfile.open(archive, 'w:gz') as tar:
            data = json.dumps(metadata).encode()
            info = tarfile.TarInfo('opt/qt/release-manifest.json')
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
            info = tarfile.TarInfo(member)
            data = b'executable'
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        self.checksums()

    def checksums(self):
        (self.output / 'SHA256SUMS').write_text(''.join(
            f'{package.sha256(p)}  {p.name}\n' for p in sorted(self.output.iterdir()) if p.name != 'SHA256SUMS'))

    def test_archive_stages_only_owned_paths(self):
        self.candidate()
        stage = self.base / 'runtime'
        check_assets.check(self.output, stage)
        self.assertEqual((stage / 'usr/local/bin/ripes-cli').read_bytes(), b'executable')

    def test_tampered_asset_is_rejected_before_install(self):
        self.candidate()
        (self.output / 'ripes-cli-jobe-1234567.tar.gz').write_bytes(b'tampered')
        with self.assertRaises(AssertionError):
            check_assets.check(self.output, self.base / 'runtime')
        self.assertFalse((self.base / 'runtime').exists())

    def test_traversal_and_unowned_archive_paths_are_rejected(self):
        for member in ('../escape', '/etc/passwd', 'etc/passwd', 'opt/qt/../../escape'):
            with self.subTest(member=member):
                self.candidate(member)
                with self.assertRaises(AssertionError):
                    check_assets.check(self.output, self.base / ('runtime' + str(len(member))))
                self.assertFalse((self.base / 'escape').exists())

    def test_missing_or_unlisted_files_are_rejected(self):
        self.candidate()
        (self.output / 'secret.txt').write_text('not part of this version')
        with self.assertRaises(AssertionError):
            check_assets.check(self.output, self.base / 'runtime')

    def test_published_release_cannot_be_overwritten(self):
        self.candidate()
        result = subprocess.CompletedProcess([], 0, '{"draft":false}', '')
        with patch.object(publish, 'tag_commit', return_value='abc'), \
             patch.object(publish.subprocess, 'run', return_value=result), \
             patch.object(publish, 'gh') as gh:
            with self.assertRaisesRegex(ValueError, 'already published'):
                publish.publish(self.output, 'owner/repo', 'v1.2.3')
            gh.assert_not_called()

    def test_moved_tag_cannot_publish_wrong_binary(self):
        self.candidate()
        with patch.object(publish, 'tag_commit', return_value='different'), patch.object(publish, 'gh') as gh:
            with self.assertRaisesRegex(ValueError, 'differs'):
                publish.publish(self.output, 'owner/repo', 'v1.2.3')
            gh.assert_not_called()

    def test_preview_and_malformed_tags_cannot_publish(self):
        for tag in ('ci-preview', 'v1.2.3-rc.1', 'v1.2', 'v1.2.3; command'):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                publish.publish(self.output, 'owner/repo', tag)

    def test_permission_failure_is_not_treated_as_missing_release(self):
        self.candidate()
        result = subprocess.CompletedProcess([], 1, '', 'HTTP 403: denied')
        with patch.object(publish, 'tag_commit', return_value='abc'), \
             patch.object(publish.subprocess, 'run', return_value=result), patch.object(publish, 'gh') as gh:
            with self.assertRaisesRegex(RuntimeError, 'Cannot inspect'):
                publish.publish(self.output, 'owner/repo', 'v1.2.3')
            gh.assert_not_called()

    def test_draft_upload_finishes_before_publication(self):
        self.candidate()
        result = subprocess.CompletedProcess([], 0, '{"draft":true,"target_commitish":"abc"}', '')
        with patch.object(publish, 'tag_commit', return_value='abc'), \
             patch.object(publish.subprocess, 'run', return_value=result), patch.object(publish, 'gh') as gh:
            publish.publish(self.output, 'owner/repo', 'v1.2.3')
            self.assertEqual(gh.call_args_list[-2].args[:2], ('release', 'upload'))
            self.assertEqual(gh.call_args_list[-1].args[:2], ('release', 'edit'))
            self.assertIn('--draft=false', gh.call_args_list[-1].args)

    def test_snapshot_uses_git_objects_and_ignores_local_scratch(self):
        source, target = self.base / 'source', self.base / 'snapshot'
        subprocess.run(['git', 'init', '-q', str(source)], check=True)
        (source / 'tracked.txt').write_text('pinned')
        subprocess.run(['git', '-C', str(source), 'add', 'tracked.txt'], check=True)
        subprocess.run(['git', '-C', str(source), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        'commit', '-qm', 'source'], check=True)
        (source / 'scratch.txt').write_text('never export')
        target.mkdir()  # gitlink checkouts can leave an empty nested directory.
        clone_source.snapshot(source, target)
        self.assertEqual((target / 'tracked.txt').read_text(), 'pinned')
        self.assertFalse((target / 'scratch.txt').exists())

    def previous_download(self, *, tampered=False, denied=False):
        name = 'ripes-cli-jobe-1234567.tar.gz'
        payload = b'previous runtime'
        runtime = self.base / name
        runtime.write_bytes(payload)
        sums = f'{package.sha256(runtime)}  {name}\n'.encode()
        release = {'tag_name': 'v1.0.0', 'assets': [
            {'id': 123, 'name': name}, {'id': 456, 'name': 'SHA256SUMS'}]}

        def api(args, **kwargs):
            if args[-1] == 'repos/owner/private/releases/latest':
                return subprocess.CompletedProcess(args, 0, json.dumps(release), '')
            self.assertEqual(args[-2:], ['-H', 'Accept: application/octet-stream'])
            if denied:
                return subprocess.CompletedProcess(args, 1, None, b'HTTP 403: denied')
            self.assertIn(args[2], ('repos/owner/private/releases/assets/123',
                                    'repos/owner/private/releases/assets/456'))
            kwargs['stdout'].write((b'tampered' if tampered else payload)
                                   if args[2].endswith('/123') else sums)
            return subprocess.CompletedProcess(args, 0, None, b'')

        with patch.object(previous_release.subprocess, 'run', side_effect=api):
            previous_release.download('owner/private', self.output)
        self.assertEqual((self.output / name).read_bytes(), payload)

    def test_previous_private_release_uses_authenticated_asset_api(self):
        self.previous_download()

    def test_previous_runtime_still_requires_matching_checksum(self):
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.previous_download(tampered=True)

    def test_previous_asset_permission_failure_does_not_skip_upgrade(self):
        with self.assertRaisesRegex(RuntimeError, 'Cannot download previous release asset'):
            self.previous_download(denied=True)

    def test_integration_excludes_untracked_and_unreviewed_course_inputs(self):
        root = self.base / 'autograder'
        approved = root / 'exercises/demo_register_offset/question.json'
        approved.parent.mkdir(parents=True)
        approved.write_text('{}')
        (approved.parent / 'scratch.json').write_text('must not ship')
        private = root / 'exercises/private_question/reference.s'
        private.parent.mkdir(parents=True)
        private.write_text('must not ship')
        names = ('autograder/exercises/demo_register_offset/question.json\0'
                 'autograder/exercises/private_question/reference.s\0').encode()
        with patch.object(package, 'ROOT', root), patch.object(package.subprocess, 'check_output', return_value=names):
            # The inspector is loaded from the actual engine scripts path.
            import sys
            sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
            self.assertEqual(list(package.integration_files()), [approved])

    def test_publication_guard_rejects_identifiers_and_assessment_paths(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
        from check_publication import inspect
        with self.assertRaisesRegex(ValueError, 'student identifier'):
            inspect('README.md', ('123' + '456' + 'Z').encode())
        with self.assertRaisesRegex(ValueError, 'Private-only path'):
            inspect('course/questions.json', b'{}')
        with self.assertRaisesRegex(ValueError, 'Unreviewed example'):
            inspect('autograder/exercises/private_question/reference.s', b'')


if __name__ == '__main__':
    unittest.main()
