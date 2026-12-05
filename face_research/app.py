"""Local, single-operator research workspace and its authenticated API."""
import asyncio
import base64
import platform
import secrets
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .core import Policy, Tracker, identify
from .storage import utcnow
from .vision import decode_jpeg

STATIC = Path(__file__).parent / 'static'


class Enrollment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    participant: str = Field(pattern=r'^P[0-9]{3,8}$')
    consent: StrictBool


class Review(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: str = Field(pattern=r'^(confirm|reject|uncertain)$')


def face_reference(image, box):
    x, y, width, height = map(int, box)
    crop = image[max(0, y):min(image.shape[0], y + height), max(0, x):min(image.shape[1], x + width)]
    if not crop.size:
        return None
    ok, jpeg = cv2.imencode('.jpg', cv2.resize(crop, (160, 160)))
    return base64.b64encode(jpeg).decode('ascii') if ok else None


class Session:
    def __init__(self, engine, store, policy):
        self.engine, self.store, self.policy = engine, store, policy
        self.lock = Lock()
        self.pending = {}
        self.latencies = deque(maxlen=120)
        self.events = deque(maxlen=60)
        self.processed = self.reviewed = self.confirmed = 0
        self.started_at = utcnow()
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
        self.stop_capture()
        self.pending.clear()
        self.session_id = uuid.uuid4().hex

    def expire(self, now):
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

    def frame(self, body, source='camera'):
        image = decode_jpeg(body)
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
                if observation['embedding'] is not None and track.good_count >= needed:
                    decision = identify(track.template(), gallery, self.policy)
                faces.append({'track': track.id, 'box': observation['box'], 'quality': observation['quality'],
                              'samples': len(track.vectors), **decision})
                if decision['status'] != 'candidate' or track.reviewed_or_queued or len(self.pending) >= 32:
                    continue
                reference = face_reference(image, observation['box'])
                if reference is None:
                    continue
                event_id = uuid.uuid4().hex
                event = {'created': now, 'captured_at': utcnow(), 'participant': decision['participant'],
                         'score': decision['score'], 'gap': decision['gap'], 'track': track.id,
                         'samples': len(track.vectors), 'evidence': reference, 'source': source,
                         'model': self.engine.model_id, 'policy': self.policy.version}
                self.store.audit({'type': 'nomination', 'event': event_id, 'session': self.session_id,
                                  'track': track.id, 'participant': decision['participant'], 'score': decision['score'],
                                  'source': source, 'policy': self.policy.__dict__})
                self.pending[event_id] = event
                track.reviewed_or_queued = True
                self.note('candidate', 'Candidate ready for human review', decision['participant'])
            elapsed = (time.perf_counter() - start) * 1000
            self.latencies.append(elapsed)
            self.processed += 1
            self.latest_faces = faces
            summary = self.summary()
            return {'faces': faces, 'source': source, 'width': image.shape[1], 'height': image.shape[0],
                    'processing_ms': round(elapsed, 1), 'summary': summary,
                    'processing_p95_ms': summary['processing_p95_ms'], 'readiness': self.readiness(),
                    'pending': self.public_pending(), 'gallery_size': len(gallery)}

    def public_pending(self):
        return [{'id': key, 'reference': self.store.records.get(value['participant'], {}).get('reference'),
                 **{k: v for k, v in value.items() if k != 'created'},
                 'expires_in_seconds': max(0, int(120 - (time.monotonic() - value['created'])))}
                for key, value in self.pending.items()]

    def enroll(self, participant, consent):
        with self.lock:
            lifetime = 120 if self.latest_source == 'image' else 3
            if len(self.latest) != 1 or time.monotonic() - self.latest_at > lifetime:
                raise ValueError('Use one current face. Start the camera or analyze your image again.')
            if not self.readiness()['ready']:
                raise ValueError('More usable evidence is needed. Improve lighting and face size.')
            _, track = self.latest[0]
            self.store.enroll(participant, track.template(), consent, reference=self.latest_reference,
                              source=self.latest_source)
            self.note('enrollment', 'Participant enrolled with consent', participant)
            self.clear()


def create_app(engine, store, token, policy=None):
    session = Session(engine, store, policy or Policy())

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
                session.clear()

    app = FastAPI(title='FaceID Research', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])
    app.state.session = session

    @app.middleware('http')
    async def local_access(request: Request, call_next):
        if request.url.path.startswith('/api/'):
            supplied = request.headers.get('x-research-token', '')
            if not secrets.compare_digest(supplied, token):
                return JSONResponse({'detail': 'Reconnect using the private link or access key from your terminal.'}, status_code=401)
            origin = request.headers.get('origin')
            if origin and origin != str(request.base_url).rstrip('/'):
                return JSONResponse({'detail': 'Cross-origin access refused'}, status_code=403)
        response = await call_next(request)
        response.headers.update({
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
            'Permissions-Policy': 'camera=(self), microphone=()',
            'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
                                       "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        })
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
            return {'version': __version__, 'runtime': 'OpenCV CPU', 'model': engine.model_id,
                    'policy': session.policy.__dict__, 'participants': sorted(store.records),
                    'participant_details': store.participants(), 'pending': session.public_pending(),
                    'summary': session.summary(), 'activity': list(session.events), 'readiness': session.readiness(),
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
            return await run_in_threadpool(session.frame, b''.join(chunks), source)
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
            session.enroll(body.participant, body.consent)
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
            payload = {'exported_at': utcnow(), 'version': __version__, 'runtime': 'OpenCV CPU',
                       'model': engine.model_id, 'gallery_version': store.gallery_version,
                       'policy': session.policy.__dict__, 'summary': session.summary(),
                       'activity': list(session.events),
                       'scope': 'Engineering session only; no accuracy or calibrated FPIR claim. No images or embeddings included.'}
            store.audit({'type': 'session_export', 'session': session.session_id})
            return payload

    return app
