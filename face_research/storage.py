"""Encrypted local templates and encrypted, append-only application events."""
import json
import os
import re
import tempfile
import uuid
import hashlib
import base64
from pathlib import Path
from datetime import datetime, timezone
from cryptography.fernet import Fernet
from .core import unit
import numpy as np


def utcnow():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, root, model_id):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.model_id = model_id
        self.path = self.root / "gallery.enc"
        secret = os.environ.get("FACE_RESEARCH_KEY")
        key_path = self.root / "local.key"
        if secret:
            key = secret.encode("ascii")
        elif key_path.exists():
            key = key_path.read_bytes()
        elif self.path.exists() or (self.root / "audit.enc.jsonl").exists() or (self.root / "reviews.sqlite3").exists() or (self.root / "experiments" / "ledger.sqlite3").exists():
            raise ValueError("Encryption key missing. Restore the original key; do not replace it.")
        else:
            key = Fernet.generate_key()
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as output:
                output.write(key)
        self.cipher = Fernet(key)
        self.integrity_key = hashlib.sha256(base64.urlsafe_b64decode(key) + b"faceid-experiment-chain-v1").digest()
        self._gallery_cache = None
        self.records = {}
        self.gallery_version = uuid.uuid4().hex
        if self.path.exists():
            payload = json.loads(self.cipher.decrypt(self.path.read_bytes()))
            if payload.get("schema") != 1 or payload.get("model_id") != model_id:
                raise ValueError("Gallery model mismatch. Use a separate data directory and re-enroll.")
            self.records = payload["participants"]
            self.gallery_version = payload["gallery_version"]
            for record in self.records.values():
                vector = unit(record["embedding"])
                if vector.size != 128:
                    raise ValueError("Invalid template dimension")
        from .evidence import EvidenceArchive
        self.reports = EvidenceArchive(self.root, self.cipher)
        from .experiments import ExperimentVault
        self.experiments = ExperimentVault(self.root, self.cipher, self.integrity_key)

    def gallery(self):
        if self._gallery_cache is None:
            self._gallery_cache = {key: np.asarray([unit(view['embedding']) for view in self.views(record)])
                                   for key, record in self.records.items()}
        return {key: value[0] if len(value) == 1 else value for key, value in self._gallery_cache.items()}

    @staticmethod
    def views(record):
        return record.get('views') or [{'embedding': record['embedding'], 'reference': record.get('reference'),
                                       'label': record.get('view_label','original'), 'source': record.get('source', 'camera')}]

    def add_view(self, participant, embedding, consent, reference, source, label):
        if participant not in self.records:
            raise ValueError('Participant must already be enrolled')
        if consent is not True or label not in {'frontal', 'left', 'right', 'up', 'down'}:
            raise ValueError('Record consent and a valid enrollment view')
        old = dict(self.records[participant])
        views = list(self.views(old))
        if len(views) >= 5:
            raise ValueError('Up to five views per participant; re-enroll to replace them')
        value = unit(embedding)
        if value.size != 128:
            raise ValueError('Invalid template dimension')
        views.append({'embedding': value.tolist(), 'reference': reference, 'source': source,
                      'label': label, 'captured_at': utcnow()})
        self.records[participant] = {**old, 'views': views}
        try:
            self.save()
        except Exception:
            self.records[participant] = old
            raise
        self.audit({'type': 'enrollment_view_added', 'participant': participant, 'view': label})

    def save(self):
        next_version = uuid.uuid4().hex
        payload = {"schema": 1, "model_id": self.model_id, "gallery_version": next_version,
                   "participants": self.records}
        fd, name = tempfile.mkstemp(prefix="gallery-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(self.cipher.encrypt(json.dumps(payload).encode()))
                output.flush(); os.fsync(output.fileno())
            os.replace(name, self.path)
            self.gallery_version = next_version
            self._gallery_cache = None
        finally:
            Path(name).unlink(missing_ok=True)

    def enroll(self, participant, embedding, consent, reference=None, source="camera", view_label="frontal"):
        if not re.fullmatch(r"P[0-9]{3,8}", participant) or consent is not True:
            raise ValueError("Use a research ID such as P001 and record participant consent")
        if participant in self.records:
            raise ValueError("Participant already enrolled; delete before re-enrollment")
        if view_label not in {'frontal','left','right','up','down'}:
            raise ValueError('Use a valid enrollment viewpoint label')
        vector = unit(embedding)
        if vector.size != 128:
            raise ValueError("Invalid template dimension")
        self.records[participant] = {"embedding": vector.tolist(), "consent_recorded": True,
                                     "enrolled_at": utcnow(), "reference": reference, "source": source, "view_label": view_label}
        try:
            self.save()
        except Exception:
            del self.records[participant]
            raise
        self.audit({"type": "enrollment", "participant": participant})

    def participants(self):
        """Authorized UI projection; never expose embeddings through the API."""
        return [{"id": key, "enrolled_at": value["enrolled_at"],
                 "reference": value.get("reference"), "source": value.get("source", "camera"),
                 "view_count": len(self.views(value))}
                for key, value in sorted(self.records.items())]

    def delete(self, participant):
        if participant not in self.records:
            raise KeyError(participant)
        self.experiments.purge_participant(participant)
        self.reports.purge_participant(participant)
        record = self.records.pop(participant)
        try:
            self.save()
        except Exception:
            self.records[participant] = record
            raise
        self.audit({"type": "deletion", "participant": participant})

    def audit(self, event):
        value = {"at": utcnow(), "model_id": self.model_id, "gallery_version": self.gallery_version, **event}
        fd = os.open(self.root / "audit.enc.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "ab") as output:
            output.write(self.cipher.encrypt(json.dumps(value, allow_nan=False).encode()) + b"\n")


