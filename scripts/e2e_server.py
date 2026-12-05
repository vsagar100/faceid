"""Disposable loopback server for browser tests. Never use as the normal launcher."""
from pathlib import Path
import sys
import tempfile
import uvicorn
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from face_research.app import create_app
from face_research.storage import Store
from face_research.vision import OpenCVEngine

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='faceid-e2e-') as data:
        engine = OpenCVEngine('models')
        uvicorn.run(create_app(engine, Store(data, engine.model_id), 'playwright-test-token'),
                    host='127.0.0.1', port=8766, access_log=False)
