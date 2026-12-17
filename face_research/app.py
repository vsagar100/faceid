"""Local, single-operator research workspace and its authenticated API."""
import asyncio
import base64
import platform
import secrets
import time
import uuid
import hashlib
from datetime import datetime
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from datetime import date

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .core import Policy, Tracker, identify
from .storage import utcnow
from .vision import decode_jpeg
from .telemetry import OperationalLog
from .experiments import provenance
from .evidence import ArchiveFull, OUTCOMES, filter_records

STATIC = Path(__file__).parent / 'static'


class Enrollment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    participant: str = Field(pattern=r'^P[0-9]{3,8}$')
    consent: StrictBool
    mode: str = Field(default='new', pattern=r'^(new|add_view)$')
    view_label: str = Field(default='frontal', pattern=r'^(frontal|left|right|up|down)$')


class Review(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: str = Field(pattern=r'^(confirm|reject|uncertain)$')


class ReportSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    capture_enabled: StrictBool


class ReportNotes(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reviewer: str = Field(default='', max_length=80)
    notes: str = Field(default='', max_length=1000)


class ReportExport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    search: str = Field(default='', max_length=100)
    status: str = ''
    source: str = ''
    date_from: str = ''
    date_to: str = ''
    title: str = Field(default='FaceID review evidence', min_length=1, max_length=120)
    prepared_by: str = Field(default='', max_length=80)


class RecordedTest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: str = Field(min_length=1, max_length=100)
    consent: StrictBool
    participants: list[str] = Field(default_factory=list, max_length=10)
    pose: str = Field(default='unspecified', max_length=50)
    lighting: str = Field(default='unspecified', max_length=50)
    occlusion: str = Field(default='unspecified', max_length=50)
    distance_m: float | None = Field(default=None, gt=0, le=100)
    camera_label: str = Field(default='', max_length=80)
    notes: str = Field(default='', max_length=500)


def face_reference(image, box):
    x, y, width, height = map(int, box)
    crop = image[max(0, y):min(image.shape[0], y + height), max(0, x):min(image.shape[1], x + width)]
    if not crop.size:
        return None
    ok, jpeg = cv2.imencode('.jpg', cv2.resize(crop, (160, 160)))
    return base64.b64encode(jpeg).decode('ascii') if ok else None


class Session:
    def __init__(self, engine, store, policy, operations):
        self.engine, self.store, self.policy = engine, store, policy
        self.operations = operations
        self.config = provenance(engine, policy, __version__)
        self.operations.emit("application_startup", config_hash=self.config["source_sha256"])
        self.lock = Lock()
        self.pending = {}
        self.latencies = deque(maxlen=120)
        self.events = deque(maxlen=60)
        self.processed = self.reviewed = self.confirmed = 0
        self.started_at = utcnow()
        self.capture_reports = store.reports.state()['capture_enabled']
        self.report_warning = ''
        store.reports.recover_pending()
        self.clear()

    def note(self, kind, text, participant=None):
        self.events.appendleft({'id': uuid.uuid4().hex, 'at': utcnow(), 'kind': kind,
                               'text': text, 'participant': participant})

    def stop_capture(self):
        self.tracker = Tracker()
        self.latest = []
        self.latest_faces = []
        self.latest_reference = None
        self.latest_at = 0.0
        self.latest_source = None

    def clear(self):
        for record_id in self.pending:
            self.store.reports.update(record_id, status='cleared', resolution_reason='Transient session evidence cleared')
        self.stop_capture()
        self.pending.clear()
        self.session_id = uuid.uuid4().hex

    def expire(self, now):
        for record_id, record in self.pending.items():
            if now - record['created'] >= 120:
                self.store.reports.update(record_id, status='expired', resolution_reason='Review window elapsed')
        self.pending = {key: value for key, value in self.pending.items() if now - value['created'] < 120}
        lifetime = 120 if self.latest_source == 'image' else 3
        if now - self.latest_at > lifetime:
            self.stop_capture()

    def summary(self):
        return {'processed': self.processed, 'reviewed': self.reviewed, 'confirmed': self.confirmed,
                'pending': len(self.pending), 'started_at': self.started_at,
                'processing_p50_ms': round(float(np.percentile(self.latencies, 50)), 1) if self.latencies else None,
                'processing_p95_ms': round(float(np.percentile(self.latencies, 95)), 1) if self.latencies else None,
                'latency_history': [round(value, 1) for value in self.latencies]}

    def readiness(self):
        needed = 1 if self.latest_source == 'image' else self.policy.min_samples
        ready = (len(self.latest) == 1 and self.latest[0][0]['embedding'] is not None
                 and self.latest[0][1].good_count >= needed)
        return {'ready': bool(ready), 'required_samples': needed, 'source': self.latest_source,
                'faces': self.latest_faces}

    def frame(self, body, source='camera', request_id='', browser_capture_utc=''):
        image = decode_jpeg(body)
        try:
            return self._process_frame(body, image, source, request_id, browser_capture_utc)
        except Exception as error:
            self.operations.emit('pipeline_failure', 'ERROR', error=error, request_id=request_id)
            with self.lock:
                self.store.experiments.record(body, image, {'source': source, 'faces': [], 'request_id': request_id,
                    'browser_capture_utc': browser_capture_utc, 'error_type': type(error).__name__,
                    'gallery_version': self.store.gallery_version, 'policy': self.policy.__dict__})
            raise

    def _process_frame(self, body, image, source, request_id, browser_capture_utc):
        with self.lock:
            now = time.monotonic()
            self.expire(now)
            if source == 'image' or source != self.latest_source:
                self.stop_capture()
            start = time.perf_counter()
            observations = self.engine.analyze(image)
            self.latest = self.tracker.update(observations, now)
            self.latest_at, self.latest_source = now, source
            self.latest_reference = face_reference(image, observations[0]['box']) if len(observations) == 1 else None
            gallery = self.store.gallery()
            faces = []
            needed = 1 if source == 'image' else self.policy.min_samples
            for observation, track in self.latest:
                decision = {'status': 'insufficient_evidence', 'participant': None, 'score': None, 'gap': None}
                raw = None
                if observation['embedding'] is not None:
                    raw = identify(observation['embedding'], gallery, self.policy)
                    track.decisions.append(raw.get('participant'))
                    if track.good_count >= needed:
                        decision = identify(track.template(), gallery, self.policy)
                        if source == 'camera' and decision['status'] == 'candidate':
                            identity = decision['participant']
                            if raw.get('participant') != identity or list(track.decisions).count(identity) < 2:
                                decision.update(status='insufficient_evidence', participant=None, reason='inconsistent_recent_evidence')
                else:
                    track.decisions.append(None)
                    decision['reason'] = '|'.join(observation['quality'].get('reasons', []))
                faces.append({'track': track.id, 'box': observation['box'], 'quality': observation['quality'],
                              'samples': len(track.vectors), 'current_frame_decision': raw, **decision})
                if decision['status'] != 'candidate' or track.reviewed_or_queued or len(self.pending) >= 32:
                    continue
                reference = face_reference(image, observation['box'])
                if reference is None:
                    continue
                event_id = uuid.uuid4().hex
                event = {'created': now, 'captured_at': utcnow(), 'participant': decision['participant'],
                         'score': decision['score'], 'gap': decision['gap'], 'track': track.id,
                         'samples': len(track.vectors), 'evidence': reference, 'source': source,
                         'model': self.engine.model_id, 'policy': self.policy.version,
                         'reference': self.store.views(self.store.records[decision['participant']])[decision.get('view_index',0)].get('reference'),
                         'threshold': self.policy.threshold, 'margin_threshold': self.policy.margin,
                         'gallery_version': self.store.gallery_version, 'session': self.session_id}
                self.store.audit({'type': 'nomination', 'event': event_id, 'session': self.session_id,
                                  'track': track.id, 'participant': decision['participant'], 'score': decision['score'],
                                  'source': source, 'policy': self.policy.__dict__})
                self.pending[event_id] = event
                if self.capture_reports:
                    try:
                        self.store.reports.put_many([self.report_snapshot(event_id, event)])
                        self.report_warning = ''
                    except ArchiveFull as error:
                        self.report_warning = str(error)
                track.reviewed_or_queued = True
                self.note('candidate', 'Candidate ready for human review', decision['participant'])
            pipeline_ms = (time.perf_counter()-start)*1000
            was_recording = self.store.experiments.active
            recorded = self.store.experiments.record(body, image, {'source': source, 'faces': faces,
                'request_id': request_id, 'browser_capture_utc': browser_capture_utc,
                'width': image.shape[1], 'height': image.shape[0], 'pipeline_ms_excluding_evidence_write': round(pipeline_ms,2),
                'gallery_version': self.store.gallery_version, 'policy': self.policy.__dict__})
            if was_recording and not self.store.experiments.active:
                self.operations.emit('evidence_recording_stopped','ERROR',session_id=was_recording,
                                     request_id=request_id,reason=self.store.experiments.warning)
            elapsed = (time.perf_counter() - start) * 1000
            self.operations.emit('frame_processed', request_id=request_id, face_count=len(faces),
                                 outcomes=sorted({face['status'] for face in faces}) or ['no_face'], duration_ms=round(elapsed,2))
            self.latencies.append(elapsed)
            self.processed += 1
            self.latest_faces = faces
            summary = self.summary()
            return {'faces': faces, 'source': source, 'width': image.shape[1], 'height': image.shape[0],
                    'processing_ms': round(elapsed, 1), 'summary': summary,
                    'processing_p95_ms': summary['processing_p95_ms'], 'readiness': self.readiness(),
                    'pending': self.public_pending(), 'gallery_size': len(gallery), 'recorded_evidence': recorded}

    def public_pending(self):
        return [{'id': key, 'reference': self.store.records.get(value['participant'], {}).get('reference'),
                 **{k: v for k, v in value.items() if k != 'created'},
                 'expires_in_seconds': max(0, int(120 - (time.monotonic() - value['created'])))}
                for key, value in self.pending.items()]

    def report_snapshot(self, record_id, event):
        return {'id': record_id, **{key: value for key, value in event.items() if key != 'created'},
                'status': 'pending', 'reviewer': '', 'notes': '', 'reviewed_at': ''}

    def report_records(self):
        records = {record['id']: {**record, 'saved': True} for record in self.store.reports.all()}
        for record_id, event in self.pending.items():
            if record_id not in records:
                records[record_id] = {**self.report_snapshot(record_id, event), 'saved': False}
            records[record_id]['expires_in_seconds'] = max(0, int(120 - (time.monotonic() - event['created'])))
        return list(records.values())

    def enroll(self, participant, consent, mode="new", view_label="frontal"):
        with self.lock:
            lifetime = 120 if self.latest_source == 'image' else 3
            if len(self.latest) != 1 or time.monotonic() - self.latest_at > lifetime:
                raise ValueError('Use one current face. Start the camera or analyze your image again.')
            if not self.readiness()['ready']:
                raise ValueError('More usable evidence is needed. Improve lighting and face size.')
            _, track = self.latest[0]
            if self.store.experiments.active:
                raise ValueError('Stop recording before changing enrollment; keep a frozen gallery within a test')
            if mode == 'add_view':
                self.store.add_view(participant, track.template(), consent, self.latest_reference, self.latest_source, view_label)
            else:
                self.store.enroll(participant, track.template(), consent, reference=self.latest_reference,
                                  source=self.latest_source, view_label=view_label)
            self.note('enrollment', 'Participant enrolled with consent', participant)
            self.clear()


def create_app(engine, store, token, policy=None, operations=None):
    operations = operations or OperationalLog(store.root, __version__)
    session = Session(engine, store, policy or Policy(), operations)

    @asynccontextmanager
    async def lifespan(app):
        async def cleanup():
            while True:
                await asyncio.sleep(5)
                def expire():
                    with session.lock:
                        session.expire(time.monotonic())
                await run_in_threadpool(expire)
        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            with session.lock:
                store.experiments.stop("application_shutdown")
                session.clear()
            operations.close()

    app = FastAPI(title='FaceID Research', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])
    app.state.session = session

    @app.middleware('http')
    async def local_access(request: Request, call_next):
        request_id = uuid.uuid4().hex
        request.state.request_id = request_id
        start = time.perf_counter()
        try:
            if request.url.path.startswith('/api/') and not secrets.compare_digest(request.headers.get('x-research-token',''), token):
                response = JSONResponse({'detail': 'Reconnect using the private link from your terminal.'},status_code=401)
            elif request.url.path.startswith('/api/') and request.headers.get('origin') and request.headers['origin'] != str(request.base_url).rstrip('/'):
                response = JSONResponse({'detail': 'Cross-origin access refused'},status_code=403)
            else:
                response = await call_next(request)
        except Exception as error:
            operations.emit('request_failure','ERROR',error=error,request_id=request_id)
            response = JSONResponse({'detail':'Local processing failed. Consult Diagnostics using this request ID.', 'request_id': request_id}, status_code=500)
        operations.emit('http_request',request_id=request_id,method=request.method,
            route=getattr(request.scope.get('route'),'path','unmatched'),status_code=response.status_code,
            duration_ms=round((time.perf_counter()-start)*1000,2))
        response.headers.update({'X-Request-ID':request_id,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
            'Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(self), microphone=()',
            'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
        return response

    @app.get('/')
    def home():
        return FileResponse(STATIC / 'index.html')

    @app.get('/app.js')
    def javascript():
        return FileResponse(STATIC / 'app.js', media_type='text/javascript')

    @app.get('/style.css')
    def stylesheet():
        return FileResponse(STATIC / 'style.css', media_type='text/css')

    @app.get('/api/status')
    def status():
        with session.lock:
            session.expire(time.monotonic())
            return {'version': __version__, 'runtime': getattr(engine, 'runtime', 'OpenCV CPU'), 'model': engine.model_id,
                    'policy': session.policy.__dict__, 'participants': sorted(store.records),
                    'participant_details': store.participants(), 'pending': session.public_pending(),
                    'summary': session.summary(), 'activity': list(session.events), 'readiness': session.readiness(),
                    'reports': {**store.reports.state(), 'warning': session.report_warning},
                    'diagnostics': operations.health(), 'experiment': store.experiments.state(),
                    'system': {'python': platform.python_version(), 'opencv': cv2.__version__, 'os': platform.system()}}

    async def analyze_request(request, source):
        if request.headers.get('content-type', '').split(';')[0] != 'image/jpeg':
            raise HTTPException(415, 'Expected image/jpeg')
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 2_000_000:
                raise HTTPException(413, 'Image is too large. Select a smaller image.')
            chunks.append(chunk)
        try:
            return await run_in_threadpool(session.frame, b''.join(chunks), source, request.state.request_id, request.headers.get('x-capture-utc','')[:40])
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except cv2.error as error:
            raise HTTPException(503, 'Image processing failed. Try another image or restart the local engine.') from error

    @app.post('/api/frame')
    async def frame(request: Request):
        return await analyze_request(request, 'camera')

    @app.post('/api/image')
    async def image(request: Request):
        return await analyze_request(request, 'image')

    @app.post('/api/enroll')
    def enroll(body: Enrollment):
        try:
            session.enroll(body.participant, body.consent, body.mode, body.view_label)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return {'enrolled': body.participant}

    @app.delete('/api/participants/{participant}')
    def delete(participant: str):
        with session.lock:
            try:
                store.delete(participant)
            except KeyError as error:
                raise HTTPException(404, 'Participant not found') from error
            session.report_warning = ''
            session.note('deletion', 'Participant and active evidence deleted', participant)
            session.clear()
        return {'deleted': participant}

    @app.post('/api/review/{event_id}')
    def review(event_id: str, body: Review):
        with session.lock:
            session.expire(time.monotonic())
            event = session.pending.get(event_id)
            if event is None:
                raise HTTPException(404, 'Review evidence expired or was already resolved.')
            store.audit({'type': 'human_review', 'event': event_id, 'session': session.session_id,
                         'participant': event['participant'], 'track': event['track'], 'action': body.action,
                         'score': event['score'], 'source': event['source'],
                         'review_seconds': round(time.monotonic() - event['created'], 2), 'policy': session.policy.__dict__})
            store.reports.update(event_id, status={'confirm': 'confirmed', 'reject': 'rejected', 'uncertain': 'uncertain'}[body.action], reviewed_at=utcnow())
            session.reviewed += 1
            session.confirmed += int(body.action == 'confirm')
            session.note(body.action, {'confirm': 'Demonstrative alert confirmed', 'reject': 'Candidate rejected',
                                      'uncertain': 'Review marked uncertain'}[body.action], event['participant'])
            del session.pending[event_id]
        return {'result': {'confirm': 'demonstrative_alert', 'reject': 'rejected', 'uncertain': 'uncertain'}[body.action]}

    @app.post('/api/capture/stop')
    def stop():
        with session.lock:
            session.stop_capture()
        return {'stopped': True}

    @app.post('/api/reset')
    def reset():
        with session.lock:
            session.clear()
            session.note('reset', 'Transient evidence cleared')
        return {'reset': True}

    @app.get('/api/export')
    def export():
        with session.lock:
            session.expire(time.monotonic())
            payload = {'exported_at': utcnow(), 'version': __version__, 'runtime': getattr(engine, 'runtime', 'OpenCV CPU'),
                       'model': engine.model_id, 'gallery_version': store.gallery_version,
                       'policy': session.policy.__dict__, 'summary': session.summary(),
                       'activity': list(session.events),
                       'scope': 'Engineering session only; no accuracy or calibrated FPIR claim. No images or embeddings included.'}
            store.audit({'type': 'session_export', 'session': session.session_id})
            return payload

    def report_rows(search='', status='', source='', date_from='', date_to=''):
        if len(search) > 100 or status and status not in OUTCOMES or source not in {'', 'camera', 'image'}:
            raise HTTPException(422, 'Invalid evidence filters.')
        try:
            for value in (date_from, date_to):
                if value:
                    if date.fromisoformat(value).isoformat() != value:
                        raise ValueError()
            if date_from and date_to and date_from > date_to:
                raise ValueError()
        except ValueError as error:
            raise HTTPException(422, 'Use a valid UTC date range.') from error
        session.expire(time.monotonic())
        return filter_records(session.report_records(), search, status, source, date_from, date_to)

    @app.get('/api/reports')
    def report_list(search: str = '', status: str = '', source: str = '', date_from: str = '', date_to: str = '', page: int = 1):
        if page < 1:
            raise HTTPException(422, 'Page must be positive.')
        with session.lock:
            rows = report_rows(search, status, source, date_from, date_to)
            return {'records': rows[(page-1)*20:page*20], 'total': len(rows), 'page': page, 'page_size': 20,
                    'settings': {**store.reports.state(), 'warning': session.report_warning}}

    @app.put('/api/reports/settings')
    def report_settings(body: ReportSettings):
        with session.lock:
            store.reports.set_capture(body.capture_enabled)
            session.capture_reports = body.capture_enabled
            session.report_warning = ''
            store.audit({'type': 'report_capture_setting', 'enabled': body.capture_enabled})
            return store.reports.state()

    @app.post('/api/reports/save-pending')
    def save_pending():
        with session.lock:
            session.expire(time.monotonic())
            try:
                count = store.reports.put_many([session.report_snapshot(key, value) for key, value in session.pending.items()])
            except ArchiveFull as error:
                raise HTTPException(409, str(error)) from error
            session.report_warning = ''
            store.audit({'type': 'save_pending_report_evidence', 'count': count})
            return {'saved': count}

    @app.post('/api/reports/export')
    def export_reports(body: ReportExport):
        with session.lock:
            if body.ids is not None:
                all_records = {record['id']: record for record in report_rows()}
                if any(key not in all_records for key in body.ids):
                    raise HTTPException(409, 'Selected evidence expired or was deleted. Refresh the list and select again.')
                rows = [all_records[key] for key in dict.fromkeys(body.ids)]
                selection = f'{len(rows)} explicitly selected evidence records'
            else:
                filters = {key: getattr(body, key) for key in ['search', 'status', 'source', 'date_from', 'date_to']}
                rows = report_rows(**filters)
                selection = str(filters)
            if not rows:
                raise HTTPException(409, 'No current or saved evidence matches this export.')
            if len(rows) > 100:
                raise HTTPException(413, 'Export up to 100 records at a time. Narrow the filters or select specific records.')
            metadata = {'exported_at': utcnow(), 'version': __version__, 'selection': selection}
            # The session lock protects a consistent snapshot, then is released during workbook generation.
        from .excel_report import build_workbook
        content = build_workbook(rows, metadata, body.title, body.prepared_by)
        with session.lock:
            store.audit({'type': 'report_excel_export', 'count': len(rows), 'evidence_ids': [row['id'] for row in rows]})
        return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': 'attachment; filename="faceid-review-evidence.xlsx"'})

    @app.get('/api/reports/{record_id}')
    def report_detail(record_id: str):
        with session.lock:
            record = next((row for row in report_rows() if row['id'] == record_id), None)
            if record is None:
                raise HTTPException(404, 'Evidence expired or was deleted.')
            return record

    @app.put('/api/reports/{record_id}/notes')
    def report_notes(record_id: str, body: ReportNotes):
        with session.lock:
            record = next((row for row in report_rows() if row['id'] == record_id), None)
            if record is None:
                raise HTTPException(404, 'Evidence expired or was deleted.')
            try:
                store.reports.put_many([record])
            except ArchiveFull as error:
                raise HTTPException(409, str(error)) from error
            updated = store.reports.update(record_id, reviewer=body.reviewer.strip(), notes=body.notes.strip())
            store.audit({'type': 'report_notes', 'evidence_id': record_id})
            return updated

    @app.delete('/api/reports/{record_id}')
    def delete_report(record_id: str):
        with session.lock:
            removed = store.reports.delete(record_id)
            pending = session.pending.pop(record_id, None)
            if not removed and pending is None:
                raise HTTPException(404, 'Evidence already expired or was deleted.')
            session.report_warning = ''
            store.audit({'type': 'delete_report_evidence', 'evidence_id': record_id})
            return {'deleted': record_id}

    from .diagnostics_api import install_routes
    install_routes(app, session, store, operations)
    return app

