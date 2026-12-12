"""Runtime-independent matching and short-lived evidence aggregation."""
from dataclasses import dataclass, field
from collections import deque
import numpy as np


def unit(vector):
    value = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(value))
    if value.size == 0 or not np.isfinite(value).all() or norm < 1e-8:
        raise ValueError("Embedding must be finite and nonzero")
    return value / norm


@dataclass(frozen=True)
class Policy:
    threshold: float = 0.45
    margin: float = 0.06
    min_samples: int = 3
    version: str = "cpu-multiview-temporal-v2-uncalibrated"

    def __post_init__(self):
        if not (-1 <= self.threshold <= 1 and 0 <= self.margin <= 2 and self.min_samples >= 1):
            raise ValueError("Invalid decision policy")


def identify(embedding, gallery, policy):
    if not gallery:
        return {"status": "empty_gallery", "participant": None, "score": None, "gap": None}
    query = unit(embedding)
    scores = []
    for key, value in gallery.items():
        templates = np.asarray(value, dtype=np.float32)
        if templates.ndim == 1:
            templates = templates[None, :]
        if templates.ndim != 2 or not len(templates):
            raise ValueError('Invalid enrollment templates')
        values = [float(np.clip(query @ unit(template), -1, 1)) for template in templates]
        index = int(np.argmax(values))
        scores.append((key, values[index], index))
    scores.sort(key=lambda item: item[1], reverse=True)
    key, score, view_index = scores[0]
    gap = score - scores[1][1] if len(scores) > 1 else None
    status = 'unknown'
    if score >= policy.threshold:
        status = 'ambiguous' if gap is not None and gap < policy.margin else 'candidate'
    return {'status': status, 'participant': key if status == 'candidate' else None,
            'score': score, 'gap': gap, 'nearest_id': key, 'view_index': view_index,
            'ranking': [{'participant': identity, 'score': value} for identity, value, _ in scores[:3]]}



def iou(a, b):
    x = max(a[0], b[0]); y = max(a[1], b[1])
    right = min(a[0] + a[2], b[0] + b[2]); bottom = min(a[1] + a[3], b[1] + b[3])
    intersection = max(0, right - x) * max(0, bottom - y)
    return intersection / max(1, a[2] * a[3] + b[2] * b[3] - intersection)


@dataclass
class Track:
    id: int
    box: list
    last_seen: float
    vectors: deque = field(default_factory=lambda: deque(maxlen=12))
    weights: deque = field(default_factory=lambda: deque(maxlen=12))
    decisions: deque = field(default_factory=lambda: deque(maxlen=3))
    good_count: int = 0
    reviewed_or_queued: bool = False

    def template(self):
        vectors = np.asarray(list(self.vectors)[-8:])
        quality = np.asarray(list(self.weights)[-8:] or [1.] * len(vectors))
        recency = np.exp(np.linspace(-1, 0, len(vectors)))
        return unit(np.average(vectors, axis=0, weights=quality * recency))


class Tracker:
    """Geometry association followed by an appearance consistency guard."""
    def __init__(self, ttl=2.0):
        self.ttl = ttl
        self.next_id = 1
        self.tracks = {}

    def update(self, observations, now):
        self.tracks = {key: t for key, t in self.tracks.items() if now - t.last_seen < self.ttl}
        pairs = []
        for index, obs in enumerate(observations):
            for key, track in self.tracks.items():
                overlap = iou(obs["box"], track.box)
                if overlap < 0.25:
                    continue
                pairs.append((overlap, index, key))
        assignment = {}; used = set()
        for _, index, key in sorted(pairs, reverse=True):
            if index not in assignment and key not in used:
                assignment[index] = key; used.add(key)
        result = []
        for index, obs in enumerate(observations):
            if index in assignment:
                track = self.tracks[assignment[index]]
                if obs["embedding"] is not None and track.vectors:
                    if float(unit(obs["embedding"]) @ track.template()) < 0.35:
                        # Geometry nominated this association; quarantine abrupt changes
                        # by starting a new buffer, without consulting gallery identities.
                        track = Track(self.next_id, obs["box"], now)
                        self.tracks[track.id] = track; self.next_id += 1
            else:
                track = Track(self.next_id, obs["box"], now)
                self.tracks[track.id] = track; self.next_id += 1
            track.box = obs["box"]; track.last_seen = now
            if obs["embedding"] is not None:
                track.vectors.append(unit(obs["embedding"])); track.good_count += 1
                track.weights.append(max(0.1, min(1., float(obs.get("quality", {}).get("utility", 1.)))))
            # Reject the current poor frame even when earlier evidence was usable.
            result.append((obs, track))
        return result


