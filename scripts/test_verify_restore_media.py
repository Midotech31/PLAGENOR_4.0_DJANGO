"""Synthetic regression tests. No Django setup, network or live database."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.verify_restore_media import InventoryError, _authorization_originals, _check_links, _guard, _inventory


class OfflineMediaChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'reports').mkdir()
        self.current = 'reports/v2-private-test.pdf'
        self.old = 'reports/v2-replaced.pdf'
        self.links = [('core.request.report_file', 'private-id', self.current, None)]
        self.proofs = []
        for key, data in [(self.current, b'current'), (self.old, b'history')]:
            (self.root / key).write_bytes(data)
            value = json.dumps({'request': 'private-id', 'key': key, 'sha256': sha256(data).hexdigest()}).encode()
            self.proofs.append(('issued', str(len(self.proofs)), value, sha256(value).hexdigest(), True))

    def snapshot(self):
        return _check_links(_inventory(self.root), self.links, self.proofs)

    def test_retains_unlinked_files_in_receipt_and_hides_names(self):
        (self.root / 'private').write_bytes(b'old')
        before = self.snapshot()
        self.assertEqual((before['files'], before['links'], before['unlinked'], before['report_proofs']),
                         (3, 1, 1, 2))
        self.assertNotIn('private', json.dumps(before))
        (self.root / 'private').write_bytes(b'new')
        self.assertNotEqual(before, self.snapshot())

    def test_missing_historical_file_fails_even_when_current_file_is_intact(self):
        (self.root / self.old).unlink()
        with self.assertRaisesRegex(InventoryError, '^missing_or_empty_media$'):
            self.snapshot()

    def test_change_to_old_bytes_detected_by_embedded_proof(self):
        (self.root / self.old).write_bytes(b'changed')
        with self.assertRaisesRegex(InventoryError, '^media_checksum_mismatch$'):
            self.snapshot()

    def test_ibtikar_and_embedded_originals_must_match(self):
        self.links.append(('core.ibtikarattachment.file', 'abc', self.current, '0' * 64))
        with self.assertRaisesRegex(InventoryError, '^media_checksum_mismatch$'):
            self.snapshot()
        self.links.pop()
        self.proofs.append(('cdc.pdf', 'test', b'pdf', '0' * 64, False))
        with self.assertRaisesRegex(InventoryError, '^binary_checksum_mismatch$'):
            self.snapshot()

    @patch('scripts.verify_restore_media._rows')
    def test_missing_authorization_table_only_allowed_before_migration(self, rows):
        model = SimpleNamespace(_meta=SimpleNamespace(db_table='erp_authorizationevidence'))
        connection, recorder = Mock(), Mock()
        connection.introspection.table_names.return_value = ['erp_equipmentauthorization']
        recorder.applied_migrations.return_value = {('erp', '0033_equipment_authorization'): True}
        self.assertEqual(list(_authorization_originals(model, connection, recorder)), [])
        recorder.applied_migrations.return_value[('erp', '0034_authorization_evidence')] = True
        with self.assertRaisesRegex(InventoryError, '^missing_authorization_evidence_table$'):
            list(_authorization_originals(model, connection, recorder))
        rows.assert_not_called()

    @patch('scripts.verify_restore_media._rows')
    def test_evidence_bytes_decision_and_uploader_are_covered(self, rows):
        model = SimpleNamespace(_meta=SimpleNamespace(db_table='erp_authorizationevidence'))
        connection = Mock()
        connection.introspection.table_names.return_value = ['erp_authorizationevidence']
        data = b'private-document'
        checksum = sha256(data).hexdigest()

        def collect(content=data, grant='private-grant', version=1, actor='private-actor'):
            rows.return_value = [('private-document-id', content, checksum, len(data), grant, version, actor)]
            return _check_links({}, [], _authorization_originals(model, connection, None))

        before = collect()
        rows.assert_called_once_with(model, 'content', 'sha256', 'size', 'authorization_id',
                                     'decision_version', 'uploaded_by_id')
        self.assertEqual((before['embedded_originals'], before['report_proofs']), (1, 0))
        self.assertNotIn('private', json.dumps(before))
        self.assertNotIn(checksum, json.dumps(before))
        self.assertNotEqual(collect(grant='other'), before)
        self.assertNotEqual(collect(version=2), before)
        self.assertNotEqual(collect(actor='other'), before)
        with self.assertRaisesRegex(InventoryError, '^binary_size_mismatch$'):
            collect(content=data[:-1])
        with self.assertRaisesRegex(InventoryError, '^binary_checksum_mismatch$'):
            collect(content=data[::-1])

    def test_missing_current_proof(self):
        self.proofs.pop(0)
        with self.assertRaisesRegex(InventoryError, '^missing_report_proof$'):
            self.snapshot()

    def test_links_swapped_without_file_changes_change_the_receipt(self):
        self.links.append(('accounts.user.avatar', 'a', self.current, None))
        self.links.append(('accounts.user.avatar', 'b', self.old, None))
        before = self.snapshot()
        self.links[-2:] = [('accounts.user.avatar', 'a', self.old, None),
                           ('accounts.user.avatar', 'b', self.current, None)]
        self.assertNotEqual(self.snapshot(), before)

    def test_link_is_never_followed(self):
        (self.root / 'redirect').symlink_to(self.root / 'reports', target_is_directory=True)
        with self.assertRaisesRegex(InventoryError, '^non_regular_object$'):
            self.snapshot()

    def test_network_or_hosted_target_refused(self):
        cfg = {'ENGINE': 'django.db.backends.postgresql', 'NAME': 'localqa1', 'HOST': '127.0.0.1'}
        with self.assertRaisesRegex(InventoryError, '^not_isolated_database$'):
            _guard(cfg, None)
        cfg['HOST'] = '/tmp/private'
        with patch.dict(os.environ, {'PGHOST': cfg['HOST'], 'RENDER_GIT_COMMIT': 'hosted'}):
            with self.assertRaisesRegex(InventoryError, '^not_isolated_database$'):
                _guard(cfg, None)
        with patch.dict(os.environ, {'PGHOST': cfg['HOST'], 'RENDER_GIT_COMMIT': ''}):
            with self.assertRaisesRegex(InventoryError, '^external_services$'):
                _guard(cfg, SimpleNamespace(USE_SUPABASE_STORAGE=True))
