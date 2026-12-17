"""Encrypted, bounded experiment evidence with per-session authenticated event chains."""
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import re
import sqlite3
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

import cv2
from .storage import utcnow
from .models import ASSETS

MAX_BYTES = 500_000_000
MAX_FRAMES = 100_000
MAX_SNAPSHOTS = 1000
MAX_SESSIONS = 20


def canonical(value):
    if not re.fullmatch('[0-9a-f]{32}', value):
        raise ValueError('Invalid evidence identifier')
    return value


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def provenance(engine, policy, version):
    root = Path(__file__).parent
    files = {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in sorted(root.rglob('*')) if path.is_file() and path.suffix in {'.py', '.html', '.css', '.js'}}
    import platform
    return {'version': version, 'source_files': files, 'source_sha256': hashlib.sha256(encoded(files)).hexdigest(),
            'model': engine.model_id, 'runtime': getattr(engine, 'runtime', 'OpenCV CPU'), 'python': platform.python_version(),
            'opencv': cv2.__version__, 'os': platform.system(), 'architecture': platform.machine(), 'cpu_count': os.cpu_count(),
            'policy': policy.__dict__, 'aggregation': 'quality_recency_weighted_last8',
            'quality': {'aligned_blur_min': 40, 'brightness_range': [35, 225], 'min_face_pixels': 70},
            'model_assets': ASSETS,
            'snapshot_policy': 'every 1 second, decision-state changes, every uploaded image, and runtime failures',
            'claim_scope': 'Engineering observations; condition tags are operator context, not verified ground truth.'}


class ExperimentVault:
    def __init__(self, root, cipher, integrity_key):
        self.root = Path(root) / 'experiments'
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.path = self.root / 'ledger.sqlite3'
        self.cipher, self.key = cipher, integrity_key
        self.lock = RLock()
        self.active = None
        self.warning = ''
        self.last_snapshot = 0.0
        self.last_signature = None
        if not self.path.exists():
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, payload BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS frame_index (session TEXT, frame TEXT, seq INTEGER, PRIMARY KEY(session,frame))')
            db.execute('CREATE TABLE IF NOT EXISTS events (session TEXT, seq INTEGER, payload BLOB, chain TEXT, PRIMARY KEY(session,seq))')
            db.execute('CREATE TABLE IF NOT EXISTS captures (session TEXT, seq INTEGER, PRIMARY KEY(session,seq))')
        for item in self.sessions():
            if item['status'] == 'recording':
                item.update(status='interrupted', ended_at=utcnow())
                self._save_session(item)

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            connection.execute('PRAGMA secure_delete=ON')
            with connection:
                yield connection
        finally:
            connection.close()

    def _save_session(self, value):
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO sessions VALUES (?, ?)', (value['id'], self.cipher.encrypt(encoded(value))))

    def sessions(self):
        with self.lock, self.db() as db:
            return [json.loads(self.cipher.decrypt(row[0])) for row in db.execute('SELECT payload FROM sessions ORDER BY rowid DESC')]

    def get(self, session_id):
        canonical(session_id)
        with self.lock, self.db() as db:
            row = db.execute('SELECT payload FROM sessions WHERE id=?', (session_id,)).fetchone()
        if row is None:
            raise KeyError(session_id)
        return json.loads(self.cipher.decrypt(row[0]))

    def state(self):
        return {'active': {key:value for key,value in self.get(self.active).items() if key != 'config'} if self.active else None, 'warning': self.warning,
                'limits': {'bytes': MAX_BYTES, 'frames': MAX_FRAMES, 'snapshots': MAX_SNAPSHOTS, 'sessions': MAX_SESSIONS}}

    def start(self, context, config):
        with self.lock:
            if self.active:
                raise ValueError('Stop the current recorded test first')
            if len(self.sessions()) >= MAX_SESSIONS:
                raise ValueError('Experiment storage is full. Export and delete an old session first.')
            session_id = uuid.uuid4().hex
            item = {'id': session_id, 'label': context['label'], 'context': context, 'config': config,
                    'started_at': utcnow(), 'ended_at': None, 'status': 'recording',
                    'frames': 0, 'snapshots': 0, 'bytes': 0, 'outcomes': {}, 'head': ''}
            self._save_session(item)
            self.active = session_id
            self.warning = ''
            self.last_snapshot = 0
            self.last_signature = None
            return item

    def stop(self, reason='stopped'):
        with self.lock:
            if not self.active:
                return None
            item = self.get(self.active)
            item.update(status=reason, ended_at=utcnow())
            self._save_session(item)
            self.active = None
            return item

    def _asset(self, session_id, frame_id, kind, data):
        directory = self.root / session_id
        directory.mkdir(mode=0o700, exist_ok=True)
        name = f'{frame_id}-{kind}.enc'
        payload = self.cipher.encrypt(data)
        path = directory / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, 'wb') as output:
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return {'name': name, 'sha256': hashlib.sha256(data).hexdigest(), 'stored_bytes': len(payload)}

    def record(self, body, image, observation):
        try:
            return self._record(body, image, observation)
        except Exception as error:
            # Even failure to read the ledger must not masquerade as a saved frame.
            with self.lock:
                self.warning = f'Recording stopped after {type(error).__name__}; evidence is incomplete. Check Diagnostics and disk space.'
                try:
                    self.stop('recording_error')
                except Exception:
                    self.active = None
            return None

    def _record(self, body, image, observation):
        with self.lock:
            if not self.active:
                return None
            item = self.get(self.active)
            outcome = observation.get('error_type') or ('no_face' if not observation['faces'] else '|'.join(sorted({face['status'] for face in observation['faces']})))
            signature = outcome + str([(face.get('nearest_id'), face['quality'].get('reasons', [])) for face in observation['faces']])
            sampled = observation['source'] == 'image' or time.monotonic()-self.last_snapshot >= 1 or signature != self.last_signature or bool(observation.get('error_type'))
            totals = self.sessions()
            if sum(value['frames'] for value in totals) >= MAX_FRAMES or sum(value['bytes'] for value in totals) >= MAX_BYTES or sampled and sum(value['snapshots'] for value in totals) >= MAX_SNAPSHOTS:
                self.warning = 'Recording stopped: evidence quota reached. Export and delete old sessions; recognition continues.'
                self.stop('storage_full')
                return None
            frame_id = uuid.uuid4().hex
            assets = {}
            try:
                if sampled:
                    assets['original'] = self._asset(item['id'], frame_id, 'original', body)
                    annotated = image.copy()
                    for face in observation['faces']:
                        x, y, w, h = map(int, face['box'])
                        cv2.rectangle(annotated, (max(0,x),max(0,y)), (min(image.shape[1]-1,x+w),min(image.shape[0]-1,y+h)), (120,210,150), 2)
                        label = face.get('participant') or face['status']
                        cv2.putText(annotated, label, (max(2,x),max(18,y-8)), cv2.FONT_HERSHEY_SIMPLEX, .45, (120,210,150), 1)
                    cv2.putText(annotated, frame_id[:12], (8,image.shape[0]-10), cv2.FONT_HERSHEY_SIMPLEX, .4, (220,220,220), 1)
                    ok, jpeg = cv2.imencode('.jpg', annotated)
                    if not ok:
                        raise ValueError('Annotation encoding failed')
                    assets['annotated'] = self._asset(item['id'], frame_id, 'annotated', jpeg.tobytes())
                stored = sum(value['stored_bytes'] for value in assets.values())
                if sum(value['bytes'] for value in totals) + stored > MAX_BYTES:
                    raise OSError('Evidence quota reached')
                event = {'frame_id': frame_id, 'recorded_at': utcnow(), 'input_sha256': hashlib.sha256(body).hexdigest(),
                         **observation, 'assets': assets, 'annotation': None}
                payload = self.cipher.encrypt(encoded(event))
                chain = hmac.new(self.key, item['head'].encode()+payload, hashlib.sha256).hexdigest()
                with self.db() as db:
                    db.execute('INSERT INTO frame_index VALUES (?, ?, ?)', (item['id'], frame_id, item['frames']+1))
                    db.execute('INSERT INTO events VALUES (?, ?, ?, ?)', (item['id'], item['frames']+1, payload, chain))
                    if sampled:
                        db.execute('INSERT INTO captures VALUES (?, ?)', (item['id'], item['frames']+1))
                    item['frames'] += 1
                    item['snapshots'] += int(sampled)
                    item['bytes'] += stored
                    item['outcomes'][outcome] = item['outcomes'].get(outcome, 0) + 1
                    item['head'] = chain
                    db.execute('UPDATE sessions SET payload=? WHERE id=?', (self.cipher.encrypt(encoded(item)), item['id']))
                if sampled:
                    self.last_snapshot = time.monotonic()
                self.last_signature = signature
                return {'session_id': item['id'], 'frame_id': frame_id, 'snapshot': sampled}
            except Exception as error:
                for value in assets.values():
                    (self.root / item['id'] / value['name']).unlink(missing_ok=True)
                self.warning = f'Recording stopped after {type(error).__name__}; evidence is incomplete. Check disk space and logs.'
                try:
                    self.stop('recording_error')
                except Exception:
                    self.active = None
                return None

    def events(self, session_id):
        self.get(session_id)
        with self.lock, self.db() as db:
            return [json.loads(self.cipher.decrypt(row[0])) for row in db.execute('SELECT payload FROM events WHERE session=? ORDER BY seq', (session_id,))]

    def sampled(self, session_id, page):
        self.get(session_id)
        with self.lock, self.db() as db:
            total = db.execute('SELECT COUNT(*) FROM captures WHERE session=?', (session_id,)).fetchone()[0]
            rows = db.execute('SELECT e.payload FROM events e JOIN captures c ON e.session=c.session AND e.seq=c.seq WHERE e.session=? ORDER BY e.seq DESC LIMIT 12 OFFSET ?', (session_id,(page-1)*12))
            return total, [json.loads(self.cipher.decrypt(row[0])) for row in rows]

    def _read_asset(self, session_id, frame_id, kind, info):
        canonical(session_id)
        canonical(frame_id)
        if kind not in {'original', 'annotated'} or info['name'] != f'{frame_id}-{kind}.enc':
            raise ValueError('Invalid captured image metadata')
        data = self.cipher.decrypt((self.root / session_id / info['name']).read_bytes())
        if hashlib.sha256(data).hexdigest() != info['sha256']:
            raise ValueError('Captured-image integrity verification failed')
        return data

    def frame(self, session_id, frame_id):
        self.get(session_id)
        canonical(frame_id)
        with self.lock, self.db() as db:
            row = db.execute('SELECT e.payload FROM events e JOIN frame_index f ON e.session=f.session AND e.seq=f.seq WHERE f.session=? AND f.frame=?', (session_id, frame_id)).fetchone()
        if row is None:
            raise KeyError(frame_id)
        return json.loads(self.cipher.decrypt(row[0]))

    def asset(self, session_id, frame_id, kind):
        record = self.frame(session_id, frame_id)
        if kind not in record['assets']:
            raise KeyError(frame_id)
        return self._read_asset(session_id, frame_id, kind, record['assets'][kind])

    def verify(self, session_id):
        with self.lock:
            return self._verify(session_id)

    def _verify(self, session_id):
        item = self.get(session_id)
        head = ''
        count = 0
        indexed_assets = set()
        with self.lock, self.db() as db:
            for seq, payload, digest in db.execute('SELECT seq,payload,chain FROM events WHERE session=? ORDER BY seq', (session_id,)):
                expected = hmac.new(self.key, head.encode()+payload, hashlib.sha256).hexdigest()
                if seq != count+1 or not hmac.compare_digest(expected, digest):
                    raise ValueError('Experiment ledger integrity verification failed')
                event = json.loads(self.cipher.decrypt(payload))
                frame_index = db.execute('SELECT seq FROM frame_index WHERE session=? AND frame=?', (session_id,event['frame_id'])).fetchone()
                capture_index = db.execute('SELECT seq FROM captures WHERE session=? AND seq=?', (session_id,seq)).fetchone()
                if frame_index != (seq,) or bool(capture_index) != bool(event['assets']):
                    raise ValueError('Experiment lookup index verification failed')
                for kind, info in event['assets'].items():
                    indexed_assets.add(info['name'])
                    self._read_asset(session_id, event['frame_id'], kind, event['assets'][kind])
                head = digest
                count += 1
        directory = self.root / session_id
        if directory.exists() and {path.name for path in directory.glob('*.enc')} != indexed_assets:
            raise ValueError('Unindexed captured files detected; this evidence session is incomplete')
        if head != item['head'] or count != item['frames']:
            raise ValueError('Experiment head/count verification failed')
        return {'verified': True, 'frames': count, 'snapshots': item['snapshots'], 'head': head,
                'scope': 'Local HMAC chain and asset hashes; not an external timestamp/signature or proof against a key holder.'}

    def export(self, session_id):
        with self.lock:
            item = self.get(session_id)
            if item['status'] == 'recording':
                raise ValueError('Stop recording before exporting a reproducible evidence package')
            verified = self.verify(session_id)
            events = self.events(session_id)
            public_item = {**item, 'config': {key:value for key,value in item['config'].items() if key != 'gallery_snapshot'}}
            content = {'session.json': encoded(public_item), 'verification.json': encoded(verified),
                       'observations.jsonl': b'\n'.join(encoded(value) for value in events)}
            output = io.StringIO(newline='')
            writer = csv.writer(output)
            writer.writerow(['frame_id','recorded_utc','track','outcome','candidate','nearest_id','score','quality_reasons','snapshot','frame_sha256'])
            for event in events:
                for face in event['faces'] or [{'status': 'no_face' if not event.get('error_type') else 'failure'}]:
                    writer.writerow([event['frame_id'],event['recorded_at'],face.get('track',''),face['status'],face.get('participant') or '',
                                     face.get('nearest_id') or '',face.get('score',''),'|'.join(face.get('quality',{}).get('reasons',[])),bool(event['assets']),event['input_sha256']])
                for kind in event['assets']:
                    content[f'captures/{event["frame_id"]}-{kind}.jpg'] = self._read_asset(session_id,event['frame_id'],kind,event['assets'][kind])
            for participant, record in item['config'].get('gallery_snapshot',{}).items():
                for index, view in enumerate(record):
                    if view.get('reference'):
                        content[f'enrollment/{participant}-view{index+1}.jpg'] = base64.b64decode(view['reference'])
            content['observations.csv'] = output.getvalue().encode()
            content['README.txt'] = b'Controlled recorded-test evidence. CSV rows are correlated frame observations, not independent trials. Operator context is not verified ground truth. Original JPEGs are unchanged; annotated JPEGs are pipeline renderings, not browser screenshots. Images are sampled; metadata records every processed frame. No accuracy, fairness, privacy-learning or crime-impact result is inferred. This ZIP is decrypted; protect under study consent. Keep a separately controlled copy/hash for independent custody. Operational logs rotate separately in data/logs.\n'
            content['SHA256SUMS.txt'] = '\n'.join(hashlib.sha256(data).hexdigest()+'  '+name for name,data in content.items()).encode()
            stream = io.BytesIO()
            with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as archive:
                for name,data in content.items():
                    archive.writestr(name,data)
            return stream.getvalue()

    def delete(self, session_id):
        with self.lock:
            self.get(session_id)
            if self.active == session_id:
                self.stop('deleted')
            directory = self.root / session_id
            if directory.is_dir():
                for path in directory.glob('*.enc'):
                    path.unlink()
                directory.rmdir()
            with self.db() as db:
                db.execute('DELETE FROM frame_index WHERE session=?',(session_id,))
                db.execute('DELETE FROM captures WHERE session=?',(session_id,))
                db.execute('DELETE FROM events WHERE session=?',(session_id,))
                db.execute('DELETE FROM sessions WHERE id=?',(session_id,))

    def purge_participant(self, participant):
        for item in self.sessions():
            if participant in item['context'].get('participants',[]) or participant in item['config'].get('gallery_snapshot',{}):
                self.delete(item['id'])
