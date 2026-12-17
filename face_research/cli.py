import argparse
import json
import platform
import secrets
import threading
import webbrowser
from importlib.metadata import version
from pathlib import Path
import cv2
import uvicorn
from .models import download


def main():
    parser = argparse.ArgumentParser(description="Local face recognition research baseline")
    parser.add_argument("command", choices=["models", "doctor", "serve", "audit"])
    parser.add_argument("--models", default="models", help="Model directory")
    parser.add_argument("--data", help="Encrypted local data directory (default: data or data/apple-coreml)")
    parser.add_argument("--backend", choices=("cpu", "coreml"), default="cpu")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the private workspace in your browser")
    args = parser.parse_args()
    if args.data is None:
        args.data = 'data/apple-coreml' if args.backend == 'coreml' else 'data'
    if args.command == "models":
        download(args.models); print("Downloaded and verified YuNet and SFace."); return
    if args.command == "doctor":
        try:
            cuda_count = cv2.cuda.getCudaEnabledDeviceCount()
        except (AttributeError, cv2.error):
            cuda_count = None
        try:
            import onnxruntime as ort
            providers = ort.get_available_providers()
        except ImportError:
            providers = []
        result = {"python": platform.python_version(), "os": platform.platform(),
                  "architecture": platform.machine(), "opencv": cv2.__version__, "fastapi": version("fastapi"),
                  "cuda_devices_visible_to_opencv": cuda_count, "onnxruntime_available_providers": providers,
                  "requested_backend": args.backend, "runtime_verified": False,
                  "camera": "Browser permission requested when Start camera is clicked"}
        print(json.dumps(result, indent=2)); return
    from .storage import Store
    from .vision import OpenCVEngine
    from .telemetry import OperationalLog
    from . import __version__
    operations = OperationalLog(Path(args.data), __version__)
    try:
        engine = OpenCVEngine(args.models) if args.backend == 'cpu' else OpenCVEngine(args.models, backend=args.backend)
        store = Store(Path(args.data), engine.model_id)
    except Exception as error:
        operations.emit('startup_failure', 'ERROR', error=error)
        operations.close()
        raise
    if args.command == "audit":
        path = Path(args.data) / "audit.enc.jsonl"
        if path.exists():
            for line in path.read_bytes().splitlines():
                print(store.cipher.decrypt(line).decode("utf-8"))
        operations.close()
        return
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port between 1024 and 65535")
    from .app import create_app
    token = secrets.token_urlsafe(32)
    try:
        app = create_app(engine, store, token, operations=operations)
    except Exception as error:
        operations.emit('startup_failure','ERROR',error=error)
        operations.close()
        raise
    print(f'Inference: {engine.runtime}', flush=True)
    url = f"http://127.0.0.1:{args.port}/#token={token}"
    print(f"\nOpen this private local URL:\n{url}\n", flush=True)
    if args.open:
        timer = threading.Timer(1.5, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()

