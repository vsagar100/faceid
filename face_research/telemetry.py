"""Bounded structured operational logs, deliberately excluding credentials and biometrics."""
import json
import logging
import os
import traceback
import uuid
from collections import deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path


class StrictRotation(RotatingFileHandler):
    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        return os.fdopen(fd, 'a', encoding='utf-8')

    def handleError(self, record):
        raise OSError('Operational log write failed')


class OperationalLog:
    FIELDS = {'request_id', 'route', 'method', 'status_code', 'duration_ms', 'face_count',
              'outcomes', 'exception_type', 'frames', 'session_id', 'config_hash', 'reason', 'stack'}

    def __init__(self, root, version, max_bytes=5_000_000, backups=5):
        self.directory = Path(root) / 'logs'
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / 'application.jsonl'
        self.run_id = uuid.uuid4().hex
        self.version = version
        self.failure = None
        self.logger = logging.Logger('faceid.' + self.run_id, logging.INFO)
        self.logger.propagate = False
        self.handler = StrictRotation(self.path, maxBytes=max_bytes, backupCount=backups, encoding='utf-8')
        self.handler.setFormatter(logging.Formatter('%(message)s'))
        self.logger.addHandler(self.handler)

    def emit(self, event, level='INFO', error=None, **fields):
        data = {'timestamp': datetime.now(timezone.utc).isoformat(), 'level': level,
                'event': event, 'component': 'faceid', 'version': self.version, 'run_id': self.run_id}
        data.update({key: value for key, value in fields.items() if key in self.FIELDS})
        if error is not None:
            data['exception_type'] = type(error).__name__
            data['stack'] = [{'file': Path(frame.filename).name, 'function': frame.name, 'line': frame.lineno}
                             for frame in traceback.extract_tb(error.__traceback__)]
        try:
            self.logger.log(getattr(logging, level), json.dumps(data, allow_nan=False, separators=(',', ':')))
            self.failure = None
            return True
        except Exception as failure:
            self.failure = type(failure).__name__
            return False

    def health(self):
        return {'healthy': self.failure is None, 'error_type': self.failure,
                'rotation_bytes': self.handler.maxBytes, 'retained_files': self.handler.backupCount + 1,
                'run_id': self.run_id}

    def recent(self, limit=100):
        try:
            with self.path.open(encoding='utf-8') as source:
                return [json.loads(line) for line in deque(source, maxlen=limit)]
        except (OSError, ValueError):
            return []

    def close(self):
        self.emit('application_shutdown')
        self.handler.close()
