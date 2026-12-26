"""Storage read-back with an isolated in-memory backend and disposable data."""
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import json

from cryptography.fernet import Fernet
from django.core.files.storage import InMemoryStorage
from django.test import SimpleTestCase

from scripts import production_inventory_bootstrap as backup


class BackupReadbackTests(SimpleTestCase):
    def perform(self, corrupt_suffix=None):
        class TestStore(InMemoryStorage):
            def _save(self, name, content):
                if corrupt_suffix and name.endswith(corrupt_suffix):
                    content = backup.ContentFile(b'x' * content.size)
                return super()._save(name, content)

        self.store = TestStore()
        self.cipher = Fernet(Fernet.generate_key())

        def dump(args, **kwargs):
            if '--file' in args:
                Path(args[args.index('--file') + 1]).write_bytes(b'archive')

        with patch.object(backup, 'default_storage', self.store), \
                patch.object(backup, '_backup_fernet', return_value=self.cipher), \
                patch.object(backup, '_database_identity', return_value=('localqa0', '160016')), \
                patch.object(backup.shutil, 'which', side_effect=lambda tool: tool), \
                patch.object(backup.subprocess, 'run', side_effect=dump), \
                patch.dict(backup.os.environ, {'BACKUP_DATABASE_URL': 'postgresql://localhost/localqa0'}):
            return backup._backup_database()

    def test_present_but_corrupt_dump_fails(self):
        with self.assertRaisesRegex(RuntimeError, 'read-back'):
            self.perform('.fernet')

    def test_present_but_corrupt_sidecar_fails(self):
        with self.assertRaisesRegex(RuntimeError, 'read-back'):
            self.perform('.json')

    def test_restored_bytes_match_original_and_sidecar(self):
        evidence = self.perform()
        with self.store.open(evidence['backup_object'], 'rb') as stream:
            data = stream.read()
        self.assertEqual(self.cipher.decrypt(data), b'archive')
        self.assertEqual(sha256(data).hexdigest(), evidence['ciphertext_sha256'])
        with self.store.open(evidence['backup_object'] + '.json', 'rb') as stream:
            self.assertEqual(json.load(stream), evidence)
