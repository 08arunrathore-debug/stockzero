"""Bounded, checksummed local backups. Restore only into a new directory.

The archive contains saved JSON records, not original uploads or model weights.
It is deliberately unencrypted; the user controls where it is stored.
"""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from stockzero.storage import LocalStore, parse_json, local_path

KINDS = ('profiles', 'datasets', 'forecasts', 'plans', 'simulations', 'shadow_cycles', 'proposals')
MAX_BYTES = 100 * 1024**2
MAX_RECORDS = 2000


def _no_links(path):
    path = local_path(path)
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError('SYMLINK_BACKUP_PATH_REJECTED')
    return path


def backup_store(store):
    """Snapshot bounded saved records with their exact encoded content hashes."""
    _no_links(store.root)
    records = []; payloads = {}; total = 0
    for kind in KINDS:
        folder=store._path(kind,'list').parent
        if any(path.is_symlink() for path in folder.glob('*.json')):
            raise ValueError('SYMLINK_BACKUP_PATH_REJECTED')
        for key in store.list(kind):
            path = _no_links(store._path(kind, key))
            if not path.is_file():raise ValueError('BACKUP_REGULAR_FILE_REQUIRED')
            if path.stat().st_size > 50*1024**2:raise ValueError('JSON_RESOURCE_LIMIT')
            raw = path.read_bytes(); parse_json(raw)
            total += len(raw)
            if total > MAX_BYTES or len(records) >= MAX_RECORDS:
                raise ValueError('BACKUP_RESOURCE_LIMIT')
            name = f'{kind}/{key}.json'
            records.append({'path':name, 'bytes':len(raw), 'sha256':hashlib.sha256(raw).hexdigest()})
            payloads[name] = raw
    manifest = {'format':'stockzero-local-backup', 'version':1,
                'records':records, 'total_bytes':total,
                'contains':'Saved JSON records only; no uploads, checkpoints or encryption'}
    output = BytesIO()
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps(manifest, sort_keys=True, allow_nan=False))
        for name, raw in payloads.items():archive.writestr(name, raw)
    if output.tell() > MAX_BYTES:raise ValueError('BACKUP_RESOURCE_LIMIT')
    return output.getvalue()


def inspect_backup(blob):
    """Fully validate before any restore mutation; never extract archive paths."""
    if not isinstance(blob, bytes) or len(blob) > MAX_BYTES:
        raise ValueError('BACKUP_RESOURCE_LIMIT')
    try:
        with ZipFile(BytesIO(blob)) as archive:
            items = archive.infolist(); names = [i.filename for i in items]
            if len(items) > MAX_RECORDS+1 or len(set(names)) != len(names):
                raise ValueError('BACKUP_DUPLICATE_OR_ENTRY_LIMIT')
            if 'manifest.json' not in names:raise ValueError('BACKUP_MANIFEST_REQUIRED')
            if sum(i.file_size for i in items) > MAX_BYTES + 1024**2:
                raise ValueError('BACKUP_RESOURCE_LIMIT')
            for item in items:
                mode = item.external_attr >> 16
                if item.orig_filename!=item.filename or item.flag_bits & 1 or item.is_dir() or stat.S_ISLNK(mode):
                    raise ValueError('BACKUP_UNSAFE_ENTRY')
                if item.file_size > 50*1024**2:raise ValueError('BACKUP_RESOURCE_LIMIT')
            manifest = parse_json(archive.read('manifest.json'), maximum=1024**2)
            if not isinstance(manifest, dict) or manifest.get('format') != 'stockzero-local-backup' or manifest.get('version') != 1:
                raise ValueError('BACKUP_VERSION_UNSUPPORTED')
            records = manifest.get('records')
            if not isinstance(records, list) or len(records)>MAX_RECORDS:
                raise ValueError('BACKUP_RECORDS_INVALID')
            expected = {'manifest.json'}; decoded = []; total = 0
            for record in records:
                if not isinstance(record, dict) or set(record) != {'path','bytes','sha256'}:
                    raise ValueError('BACKUP_RECORD_INVALID')
                name = record['path']
                if not isinstance(name, str):raise ValueError('BACKUP_PATH_INVALID')
                import re
                if not re.fullmatch(r'(profiles|datasets|forecasts|plans|simulations|shadow_cycles|proposals)/[A-Za-z0-9_-]{1,80}\.json', name):
                    raise ValueError('BACKUP_PATH_INVALID')
                if name in expected:raise ValueError('BACKUP_DUPLICATE_RECORD')
                expected.add(name)
                if type(record['bytes']) is not int or record['bytes']<0:
                    raise ValueError('BACKUP_SIZE_INVALID')
                raw = archive.read(name)
                if len(raw) != record['bytes'] or hashlib.sha256(raw).hexdigest() != record['sha256']:
                    raise ValueError('BACKUP_CHECKSUM_MISMATCH')
                value = parse_json(raw)
                if not isinstance(value, dict):raise ValueError('BACKUP_RECORD_OBJECT_REQUIRED')
                decoded.append((name, value)); total += len(raw)
            if set(names) != expected or manifest.get('total_bytes') != total:
                raise ValueError('BACKUP_MANIFEST_MISMATCH')
            return manifest, decoded
    except (BadZipFile, KeyError, RuntimeError, EOFError) as exc:
        raise ValueError('BACKUP_ARCHIVE_INVALID') from exc


def restore_store(blob, destination):
    """Atomically create a new store; existing stores are never overwritten."""
    manifest, records = inspect_backup(blob)
    destination = _no_links(destination)
    if destination.exists():raise ValueError('RESTORE_REQUIRES_NEW_DIRECTORY')
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.stockzero-restore-', dir=destination.parent))
    try:
        store = LocalStore(stage)
        for name, value in records:
            kind, key = name.split('/');store.save(kind, key[:-5], value)
        # Rename refuses an existing nonempty destination. The explicit existence
        # check also protects empty directories in this single-user local tool.
        if destination.exists() or destination.is_symlink():raise ValueError('RESTORE_REQUIRES_NEW_DIRECTORY')
        os.rename(stage, destination)
    finally:
        if stage.exists():shutil.rmtree(stage)
    return {'restored_records':len(records), 'store':str(destination),
            'archive_sha256':hashlib.sha256(blob).hexdigest(), 'version':manifest['version']}


def read_backup(path):
    path = _no_links(path)
    if path.stat().st_size>MAX_BYTES:raise ValueError('BACKUP_RESOURCE_LIMIT')
    return path.read_bytes()


def write_backup(path, blob):
    """Atomic private archive write with the same bound as import."""
    if len(blob)>MAX_BYTES:raise ValueError('BACKUP_RESOURCE_LIMIT')
    path = _no_links(path);path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.stockzero-backup-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:stream.write(blob);stream.flush();os.fsync(stream.fileno())
        os.chmod(temporary, 0o600);os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)
