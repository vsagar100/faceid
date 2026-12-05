import cv2
import numpy as np
from fastapi.testclient import TestClient
from face_research.app import create_app
from face_research.storage import Store


class FakeEngine:
    model_id = 'workspace-fixture-only'
    def analyze(self, image):
        vector = np.zeros(128); vector[0] = 1
        return [{'box': [10, 10, 90, 90], 'embedding': vector,
                 'quality': {'reasons': [], 'brightness': 128, 'blur_variance': 100}}]


def jpeg():
    return cv2.imencode('.jpg', np.full((120, 160, 3), 128, dtype=np.uint8))[1].tobytes()


def client_fixture(tmp_path):
    engine = FakeEngine(); store = Store(tmp_path, engine.model_id)
    app = create_app(engine, store, 'test-key')
    client = TestClient(app, base_url='http://127.0.0.1', headers={'X-Research-Token': 'test-key'})
    return engine, store, app, client
