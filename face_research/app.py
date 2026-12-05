"""Single-operator loopback dashboard. No camera frames are written to disk."""
from collections import deque
from pathlib import Path
from threading import Lock
from contextlib import asynccontextmanager
import asyncio
import base64
import secrets
import time
import uuid
import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .core import Policy, Tracker, identify
from .vision import decode_jpeg

STATIC = Path(__file__).parent / "static"


class Enrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    participant: str = Field(pattern=r"^P[0-9]{3,8}$")
    consent: StrictBool


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(pattern=r"^(confirm|reject|uncertain)$")


class Session:
    def __init__(self, engine, store, policy):
        self.engine = engine; self.store = store; self.policy = policy
        self.lock = Lock()
        self.tracker = Tracker()
        self.latest = []; self.latest_at = 0.0
        self.pending = {}; self.latencies = deque(maxlen=120)
        self.session_id = uuid.uuid4().hex

    def expire(self, now):
        self.pending = {key: value for key, value in self.pending.items() if now - value["created"] < 120}

    def clear(self):
        self.tracker = Tracker(); self.latest = []; self.latest_at = 0.0; self.pending.clear()
        self.session_id = uuid.uuid4().hex

    def frame(self, body):
        image = decode_jpeg(body)
        with self.lock:
            now = time.monotonic(); self.expire(now)
            start = time.perf_counter()
            observations = self.engine.analyze(image)
            self.latest = self.tracker.update(observations, now); self.latest_at = now
            gallery = self.store.gallery()
            faces = []
            for obs, track in self.latest:
                decision = {"status": "insufficient_evidence", "participant": None, "score": None, "gap": None}
                if obs["embedding"] is not None and track.good_count >= self.policy.min_samples:
                    decision = identify(track.template(), gallery, self.policy)
                faces.append({"track": track.id, "box": obs["box"], "quality": obs["quality"],
                              "samples": len(track.vectors), **decision})
                if decision["status"] == "candidate" and not track.reviewed_or_queued and len(self.pending) < 32:
                    x, y, w, h = map(int, obs["box"])
                    crop = image[max(0,y):min(image.shape[0],y+h), max(0,x):min(image.shape[1],x+w)]
                    ok, jpeg = cv2.imencode(".jpg", cv2.resize(crop, (160, 160)))
                    if not ok: continue
                    event_id = uuid.uuid4().hex
                    self.pending[event_id] = {"created": now, "participant": decision["participant"],
                        "score": decision["score"], "gap": decision["gap"], "track": track.id,
                        "samples": len(track.vectors), "evidence": base64.b64encode(jpeg).decode("ascii")}
                    self.store.audit({"type": "nomination", "event": event_id, "session": self.session_id,
                        "track": track.id, "participant": decision["participant"], "score": decision["score"],
                        "policy": self.policy.__dict__})
                    track.reviewed_or_queued = True
            elapsed = (time.perf_counter() - start) * 1000
            self.latencies.append(elapsed)
            return {"faces": faces, "width": image.shape[1], "height": image.shape[0],
                    "processing_ms": round(elapsed, 1),
                    "processing_p95_ms": round(float(np.percentile(self.latencies, 95)), 1),
                    "pending": self.public_pending(), "gallery_size": len(gallery)}

    def public_pending(self):
        return [{"id": key, **{k:v for k,v in value.items() if k != "created"}}
                for key, value in self.pending.items()]

    def enroll(self, participant, consent):
        with self.lock:
            if len(self.latest) != 1 or time.monotonic() - self.latest_at > 3:
                raise ValueError("Enrollment requires exactly one face in the current camera frame")
            obs, track = self.latest[0]
            if obs["embedding"] is None or track.good_count < self.policy.min_samples:
                raise ValueError("Wait for at least three usable frames; improve lighting and face size")
            self.store.enroll(participant, track.template(), consent)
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
                        now = time.monotonic(); session.expire(now)
                        if now - session.latest_at > 3:
                            session.latest = []; session.tracker = Tracker()
                await run_in_threadpool(expire)
        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
            with session.lock: session.clear()

    app = FastAPI(title="Face Research", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.state.session = session

    @app.middleware("http")
    async def local_access(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            supplied = request.headers.get("x-research-token", "")
            if not secrets.compare_digest(supplied, token):
                return JSONResponse({"detail": "Open the private URL printed by the launcher"}, status_code=401)
            origin = request.headers.get("origin")
            if origin and origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "Cross-origin access refused"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        return response

    @app.get("/")
    def home(): return FileResponse(STATIC / "index.html")

    @app.get("/app.js")
    def javascript(): return FileResponse(STATIC / "app.js", media_type="text/javascript")

    @app.get("/style.css")
    def stylesheet(): return FileResponse(STATIC / "style.css", media_type="text/css")

    @app.get("/api/status")
    def status():
        with session.lock:
            session.expire(time.monotonic())
            return {"version": "0.1.0", "runtime": "OpenCV CPU", "model": engine.model_id,
                    "policy": session.policy.__dict__, "participants": sorted(store.records),
                    "pending": session.public_pending()}

    @app.post("/api/frame")
    async def frame(request: Request):
        if request.headers.get("content-type", "").split(";")[0] != "image/jpeg":
            raise HTTPException(415, "Expected image/jpeg")
        chunks = []; size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 2_000_000: raise HTTPException(413, "Camera frame is too large")
            chunks.append(chunk)
        try:
            return await run_in_threadpool(session.frame, b"".join(chunks))
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except cv2.error as error:
            raise HTTPException(503, "Vision processing failed; inspect the local server console") from error

    @app.post("/api/enroll")
    def enroll(body: Enrollment):
        try: session.enroll(body.participant, body.consent)
        except ValueError as error: raise HTTPException(409, str(error)) from error
        return {"enrolled": body.participant}

    @app.delete("/api/participants/{participant}")
    def delete(participant: str):
        with session.lock:
            try: store.delete(participant)
            except KeyError as error: raise HTTPException(404, "Participant not found") from error
            session.clear()
        return {"deleted": participant}

    @app.post("/api/review/{event_id}")
    def review(event_id: str, body: Review):
        with session.lock:
            session.expire(time.monotonic())
            event = session.pending.get(event_id)
            if event is None: raise HTTPException(404, "Review evidence expired or already resolved")
            store.audit({"type": "human_review", "event": event_id, "session": session.session_id,
                "participant": event["participant"], "track": event["track"], "action": body.action,
                "score": event["score"], "review_seconds": round(time.monotonic()-event["created"], 2),
                "policy": session.policy.__dict__})
            del session.pending[event_id]
        return {"result": {"confirm": "demonstrative_alert", "reject": "rejected", "uncertain": "uncertain"}[body.action]}

    @app.post("/api/reset")
    def reset():
        with session.lock: session.clear()
        return {"reset": True}

    return app

