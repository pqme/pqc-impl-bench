"""Release packaging must preserve code and fail closed on malformed archives."""
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from replication.package_runs import clean, add
from replication.verify_run_archive import verify


class ReleaseTests(unittest.TestCase):
    def test_known_token_and_local_path_are_redacted(self):
        data=b'path=/home/person/work credential=sk-or-v1-'+b'a'*64
        sanitized,count=clean(data)
        self.assertNotIn(b'/home/person',sanitized)
        self.assertNotIn(b'sk-or-v1-',sanitized)
        self.assertEqual(count,2)

    def test_git_binary_patch_text_is_not_a_short_hf_token(self):
        data=b'zSjt;5^ithf_Wabcdefghijklmnopqrs@rs(t_OlEOXN#ZBb-x&c2nx%z4Q}0UR+Y>'
        self.assertEqual(clean(data),(data,0))

    def test_archive_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'bad.tar.gz'
            with tarfile.open(p,'w:gz') as archive:add(archive,'../outside',b'x')
            with self.assertRaisesRegex(ValueError,'unsafe'):verify(p)

    def test_archive_requires_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'bad.tar.gz'
            with tarfile.open(p,'w:gz') as archive:add(archive,'result.json',b'{}')
            with self.assertRaisesRegex(ValueError,'missing manifest'):verify(p)


class AnonymousSourceTests(unittest.TestCase):
    def _source(self, directory):
        import hashlib, json
        root = Path(directory)/'source'
        root.mkdir()
        (root/'README.md').write_bytes(b'Anonymous source\n')
        (root/'ANONYMIZATION.json').write_text(json.dumps({'files': {
            'README.md': hashlib.sha256((root/'README.md').read_bytes()).hexdigest()}}))
        return root

    def test_sealing_excludes_caches_created_by_validation_and_owner_metadata(self):
        from replication.prepare_review import seal
        with tempfile.TemporaryDirectory() as tmp:
            root = self._source(tmp)
            (root/'__pycache__').mkdir()
            (root/'__pycache__/module.pyc').write_bytes(b'/home/private-user/checkout')
            (root/'.git').write_text('private git directory')
            (root/'.env').write_text('PRIVATE_CREDENTIAL=secret')
            archive = Path(tmp)/'review.tar.gz'
            seal(root, archive)
            with tarfile.open(archive) as data:
                self.assertEqual(set(data.getnames()), {'pqcimpl-bench/README.md', 'pqcimpl-bench/ANONYMIZATION.json'})
                for member in data:
                    self.assertEqual((member.uid,member.gid,member.uname,member.gname,member.mtime),(0,0,'','',0))

    def test_sealing_rejects_changed_source(self):
        from replication.prepare_review import seal
        with tempfile.TemporaryDirectory() as tmp:
            root = self._source(tmp)
            (root/'README.md').write_text('changed after validation')
            with self.assertRaisesRegex(ValueError,'changed after inventory'):
                seal(root, Path(tmp)/'review.tar.gz')

    def test_sealing_rejects_symlink_substitution(self):
        from replication.prepare_review import seal
        with tempfile.TemporaryDirectory() as tmp:
            root = self._source(tmp)
            (root/'README.md').unlink()
            (root/'README.md').symlink_to('/etc/hostname')
            with self.assertRaisesRegex(ValueError,'unsafe archive input'):
                seal(root, Path(tmp)/'review.tar.gz')

    def test_sealing_rejects_forbidden_inventory_entry(self):
        import json
        from replication.prepare_review import seal
        with tempfile.TemporaryDirectory() as tmp:
            root = self._source(tmp)
            (root/'ANONYMIZATION.json').write_text(json.dumps({'files':{'../outside':'unused'}}))
            with self.assertRaisesRegex(ValueError,'unsafe archive path'):
                seal(root, Path(tmp)/'review.tar.gz')


class RecursiveAnonymityTests(unittest.TestCase):
    def _tar(self, name, content, owner=''):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as archive:
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.uname = owner
            archive.addfile(member, io.BytesIO(content))
        return buf.getvalue()

    def test_nested_tar_content_and_ownership_are_scanned(self):
        from replication.audit_anonymity import Audit
        secret = b'private-review-author'
        inner = self._tar('report.json', b'{"image":"ghcr.io/' + secret + b'/package"}', secret.decode())
        outer = self._tar('evidence.tar.gz', inner)
        audit = Audit([secret])
        audit.scan(io.BytesIO(outer), 'source.tar.gz')
        self.assertEqual(audit.archives, 2)
        self.assertTrue(any(i['kind'] == 'identity' and '!evidence.tar.gz!report.json' in i['path'] for i in audit.issues))
        self.assertNotIn(secret.decode(), str(audit.report()))

    def test_gzip_and_zip_contents_and_comments_are_scanned(self):
        import gzip, zipfile
        from replication.audit_anonymity import Audit
        secret = b'private-review-author'
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as archive:
            archive.comment = secret
            archive.writestr('log.gz', gzip.compress(secret))
        audit = Audit([secret])
        audit.scan(io.BytesIO(buf.getvalue()), 'evidence.zip')
        self.assertEqual(audit.archives, 2)
        self.assertTrue(any(i['path'].endswith('!log.gz!uncompressed') and i['kind'] == 'identity' for i in audit.issues))

    def test_archive_depth_limit_fails_closed(self):
        from replication.audit_anonymity import Audit
        data = self._tar('inner.tar.gz', self._tar('report.json', b'{}'))
        audit = Audit(max_depth=1)
        audit.scan(io.BytesIO(data), 'outer.tar.gz')
        self.assertTrue(any(i['kind'] == 'archive depth limit' for i in audit.issues))

    def test_corrupt_archive_fails_closed(self):
        from replication.audit_anonymity import Audit
        audit = Audit()
        audit.scan(io.BytesIO(b'not a tar archive'), 'bad.tar.gz')
        self.assertTrue(audit.issues)

    def test_sealer_rejects_credentials_inside_nested_archive(self):
        import hashlib, json
        from replication.prepare_review import seal
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'source'; root.mkdir()
            data = self._tar('log.txt', b'sk-or-v1-' + b'a'*64)
            (root/'evidence.tar.gz').write_bytes(data)
            (root/'ANONYMIZATION.json').write_text(json.dumps({'files': {
                'evidence.tar.gz': hashlib.sha256(data).hexdigest()}}))
            with self.assertRaisesRegex(ValueError, 'recursive anonymity audit failed'):
                seal(root, Path(tmp)/'release.tar.gz')
            self.assertFalse((Path(tmp)/'release.tar.gz').exists())

    def test_archive_owner_is_checked_without_content_match(self):
        from replication.audit_anonymity import Audit
        audit = Audit([b'private-owner'])
        audit.scan(io.BytesIO(self._tar('report.json', b'{}', 'private-owner')), 'evidence.tar.gz')
        self.assertEqual(audit.issues[0]['kind'], 'identity')

    def test_nested_bytecode_is_rejected_without_identity_rules(self):
        from replication.audit_anonymity import Audit
        audit = Audit()
        audit.scan(io.BytesIO(self._tar('__pycache__/driver.pyc', b'bytecode')), 'evidence.tar.gz')
        self.assertTrue(any(i['kind'] == 'private or generated artifact' for i in audit.issues))

    def test_plain_members_are_scanned_without_backward_seeks(self):
        from replication.audit_anonymity import Audit
        class ForwardOnly(io.BytesIO):
            def seek(self, *args):
                raise AssertionError('ordinary log scanning must not seek')
        audit = Audit([b'private-owner'])
        audit.scan(ForwardOnly(b'x'*1020 + b'private-owner' + b'x'*4096), 'log.txt', depth=1)
        self.assertEqual(audit.issues[0]['kind'], 'identity')

    def test_nested_archive_can_be_read_from_forward_only_stream(self):
        from replication.audit_anonymity import Audit
        class ForwardOnly(io.BytesIO):
            def seek(self, *args):
                raise AssertionError('nested input must be spooled before seeking')
        data = self._tar('report.json', b'{}')
        audit = Audit()
        audit.scan(ForwardOnly(data), 'nested.tar.gz', depth=1)
        self.assertEqual(audit.issues, [])
        self.assertEqual(audit.files, 1)
