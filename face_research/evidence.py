"""Bounded encrypted report archive. SQL contains only random IDs and ciphertext."""
import json
import os
import sqlite3
from copy import deepcopy
from contextlib import contextmanager
from .storage import utcnow

MAX_RECORDS = 500
OUTCOMES = {'pending', 'confirmed', 'rejected', 'uncertain', 'expired', 'cleared'}


class ArchiveFull(ValueError):
    pass


class EvidenceArchive:
    def __init__(self, root, cipher):
        self.path = root / 'reviews.sqlite3'
        self.cipher = cipher
        if not self.path.exists():
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS evidence (id TEXT PRIMARY KEY, payload BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, payload BLOB NOT NULL)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def encode(self, value):
        return self.cipher.encrypt(json.dumps(value, allow_nan=False).encode())

    def decode(self, value):
        return json.loads(self.cipher.decrypt(value))

    def state(self):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM settings WHERE name='capture'").fetchone()
            total = db.execute('SELECT COUNT(*) FROM evidence').fetchone()[0]
        return {'capture_enabled': self.decode(row[0]) if row else False, 'saved_count': total,
                'capacity': MAX_RECORDS, 'at_capacity': total >= MAX_RECORDS}

    def set_capture(self, enabled):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('capture', ?)", (self.encode(enabled),))

    def all(self):
        with self.connect() as db:
            return [self.decode(row[0]) for row in db.execute('SELECT payload FROM evidence ORDER BY rowid DESC')]

    def get(self, record_id):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM evidence WHERE id=?', (record_id,)).fetchone()
        return self.decode(row[0]) if row else None

    def put_many(self, records):
        """Save an immutable capture once, atomically; never overwrite its final decision."""
        unique = {record['id']: deepcopy(record) for record in records}
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = {row[0] for row in db.execute('SELECT id FROM evidence')}
            fresh = [record for key, record in unique.items() if key not in existing]
            if len(existing) + len(fresh) > MAX_RECORDS:
                raise ArchiveFull('Evidence storage is full. Delete saved records before saving more.')
            for record in fresh:
                record.pop('created', None)
                record.pop('expires_in_seconds', None)
                record['saved_at'] = utcnow()
                db.execute('INSERT INTO evidence VALUES (?, ?)', (record['id'], self.encode(record)))
        return len(fresh)

    def update(self, record_id, **fields):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT payload FROM evidence WHERE id=?', (record_id,)).fetchone()
            if row is None:
                return None
            record = self.decode(row[0])
            record.update(fields)
            db.execute('UPDATE evidence SET payload=? WHERE id=?', (self.encode(record), record_id))
        return record

    def delete(self, record_id):
        with self.connect() as db:
            return db.execute('DELETE FROM evidence WHERE id=?', (record_id,)).rowcount > 0

    def purge_participant(self, participant):
        with self.connect() as db:
            ids = [record_id for record_id, payload in db.execute('SELECT id, payload FROM evidence')
                   if self.decode(payload)['participant'] == participant]
            db.executemany('DELETE FROM evidence WHERE id=?', [(value,) for value in ids])
        return len(ids)

    def recover_pending(self):
        for record in self.all():
            if record['status'] == 'pending':
                self.update(record['id'], status='expired', resolution_reason='Previous engine session ended')


def filter_records(records, search='', status='', source='', date_from='', date_to=''):
    def matches(record):
        captured = record['captured_at'][:10]
        return (not search or search.lower() in (record['participant'] + ' ' + record['id'] + ' ' + record.get('notes', '')).lower()) \
            and (not status or record['status'] == status) \
            and (not source or record['source'] == source) \
            and (not date_from or captured >= date_from) and (not date_to or captured <= date_to)
    return sorted((record for record in records if matches(record)), key=lambda value: value['captured_at'], reverse=True)
