"""Aggregate evidence for an isolated PLAGENOR media restore, never a live backup.

Run on two *frozen*, privately mounted offline copies of media/ and the database,
before and after restoration. Use the same trusted revision of Django and compare
the two JSON receipts independently. No source names, IDs or object digests are
printed. An inventory is not proof of origin, signature validity or completeness
of the upstream bucket; use an independently authenticated source snapshot.
"""
import hashlib
import json
import os
from pathlib import Path
import stat


class InventoryError(Exception):
    """Non-identifying failure code for the evidence log."""


def _require(condition, code):
    if not condition:
        raise InventoryError(code)


def _guard(config, settings):
    host = config.get('HOST', '')
    _require(config['ENGINE'] == 'django.db.backends.postgresql'
             and config['NAME'] in {'localqa0', 'localqa1', 'plagenor_restore_ci'}
             and host and host.startswith('/') and host == os.environ.get('PGHOST')
             and not os.environ.get('RENDER_GIT_COMMIT'), 'not_isolated_database')
    _require(not settings.USE_SUPABASE_STORAGE and not settings.SENTRY_DSN
             and settings.STORAGES['default']['BACKEND'] == 'django.core.files.storage.FileSystemStorage'
             and settings.EMAIL_BACKEND == 'django.core.mail.backends.locmem.EmailBackend',
             'external_services')
    root = Path(settings.MEDIA_ROOT)
    _require(root == Path.cwd() / 'media' and root.is_dir() and root.resolve() == root,
             'invalid_media_mount')
    return root


def _inventory(directory):
    """Include unlinked objects. Do not follow links or open devices and pipes."""
    files = {}
    for base, folders, names in os.walk(directory, onerror=_walk_error):
        for folder in folders:
            _require(not (Path(base) / folder).is_symlink(), 'non_regular_object')
        for name in names:
            item = Path(base) / name
            before = item.lstat()
            _require(stat.S_ISREG(before.st_mode), 'non_regular_object')
            with item.open('rb') as source:
                digest = hashlib.file_digest(source, 'sha256').hexdigest()
            after = item.lstat()
            _require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                     (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns), 'changing_object')
            files[item.relative_to(directory).as_posix()] = (before.st_size, digest)
    return files


def _walk_error(error):
    raise InventoryError('unreadable_directory') from None


def _check_links(files, links, originals):
    """Hash ordered identities as well as bytes so that swapped links are detected."""
    linked, proven, required = set(), set(), set()
    link_count = binary_count = proof_count = 0
    digest = hashlib.sha256(b'plagenor-media-v1\n')

    def record(values):
        digest.update(json.dumps(values, separators=(',', ':')).encode() + b'\n')

    def verify(key, expected=None):
        _require(key in files and files[key][0] > 0, 'missing_or_empty_media')
        if expected is not None:
            _require(expected == files[key][1], 'media_checksum_mismatch')
        linked.add(key)

    for key in sorted(files):
        record(['object', key, *files[key]])
    for field, pk, key, expected in links:
        verify(key, expected)
        if field == 'core.request.report_file' and key.startswith('reports/v2-'):
            required.add((pk, key))
        record(['link', field, pk, key, expected])
        link_count += 1
    for field, pk, content, expected, proof in originals:
        _require(content and hashlib.sha256(content).hexdigest() == expected, 'binary_checksum_mismatch')
        record(['original', field, pk, expected, proof])
        binary_count += 1
        if proof:
            row = json.loads(bytes(content))
            _require(isinstance(row, dict) and isinstance(row.get('key'), str)
                     and row['key'].startswith('reports/') and isinstance(row.get('sha256'), str)
                     and isinstance(row.get('request'), str), 'invalid_proof')
            verify(row['key'], row['sha256'])
            proven.add((row['request'], row['key']))
            proof_count += 1
    _require(required <= proven, 'missing_report_proof')
    _require(link_count or binary_count, 'empty_inventory')
    return {
        'format': 'plagenor-media-v1', 'files': len(files),
        'bytes': sum(row[0] for row in files.values()), 'links': link_count,
        'unlinked': len(files) - len(linked), 'embedded_originals': binary_count,
        'report_proofs': proof_count, 'inventory_sha256': digest.hexdigest(),
    }


def _rows(model, *fields):
    return model._base_manager.using('default').order_by('pk').values_list(
        'pk', *fields).iterator(chunk_size=8)


def _links():
    from django.apps import apps
    from django.db.models import FileField
    from core.media_paths import canonical_media_path

    for model in sorted(apps.get_models(), key=lambda m: m._meta.label_lower):
        for field in model._meta.local_fields:
            if not isinstance(field, FileField):
                continue
            label = model._meta.label_lower + '.' + field.name
            names = ['sha256'] if label == 'core.ibtikarattachment.file' else []
            for pk, key, *expected in _rows(model, field.name, *names):
                if key:
                    yield label, str(pk), canonical_media_path(key), expected[0] if expected else None
                elif names:
                    raise InventoryError('missing_attachment_key')


def _authorization_originals(model, connection, recorder):
    """Accept pre-0034 dumps only when their migration history agrees."""
    if model._meta.db_table not in connection.introspection.table_names():
        _require(('erp', '0034_authorization_evidence') not in recorder.applied_migrations(),
                 'missing_authorization_evidence_table')
        return

    fields = ('content', 'sha256', 'size', 'authorization_id', 'decision_version', 'uploaded_by_id')
    for pk, data, checksum, size, authorization, version, uploader in _rows(model, *fields):
        _require(data and len(data) == size, 'binary_size_mismatch')
        # Bind each document to its decision and uploader in the aggregate
        # digest without emitting identifiers or file metadata in the receipt.
        identity = [str(pk), str(authorization), version, str(uploader)]
        yield 'authorization.evidence', identity, data, checksum, False


def _originals():
    from django.db import connection
    from django.db.migrations.recorder import MigrationRecorder
    from core.models import IssuedDocument
    from erp.models import AuthorizationEvidence, CdcGeneration, ResourceDocument

    for pk, data, checksum, kind in _rows(IssuedDocument, 'content', 'sha256', 'kind'):
        yield 'issued', str(pk), data, checksum, kind == 'report-proof'
    for pk, data, checksum in _rows(ResourceDocument, 'content', 'sha256'):
        yield 'resource', str(pk), data, checksum, False
    for name in ['pdf', 'docx']:
        for pk, data, checksum in _rows(CdcGeneration, name, name + '_sha256'):
            yield 'cdc.' + name, str(pk), data, checksum, False
    yield from _authorization_originals(AuthorizationEvidence, connection, MigrationRecorder(connection))


def receipt():
    """Generate aggregate evidence inside an already isolated Django environment."""
    from django.conf import settings
    from django.db import connection, transaction

    try:
        config = settings.DATABASES['default']
        root = _guard(config, settings)
        _require(not connection.in_atomic_block and connection.get_autocommit(), 'transaction_open')
        with transaction.atomic(using='default'):
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                cursor.execute("SELECT current_database(), current_setting('listen_addresses'), "
                               "inet_server_addr(), current_setting('transaction_read_only')")
                _require(cursor.fetchone() == (config['NAME'], '', None, 'on'), 'unexpected_server')
            return _check_links(_inventory(root), _links(), _originals())
    except InventoryError:
        raise
    except Exception:
        raise InventoryError('inventory_unavailable') from None


def compare(trusted):
    """A trusted receipt from a different frozen snapshot is mandatory for verification."""
    actual = receipt()
    _require(actual == trusted, 'inventory_mismatch')
    return actual
