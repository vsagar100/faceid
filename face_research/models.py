"""Pinned model retrieval. Verify both length and SHA-256 before use."""
import hashlib
import json
from pathlib import Path
import urllib.request

REVISION = "f12e12798e8314f7c074a6656816c048dcc95b7a"
ASSETS = {
    "face_detection_yunet_2023mar.onnx": {
        "directory": "face_detection_yunet", "size": 232589,
        "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"},
    "face_recognition_sface_2021dec.onnx": {
        "directory": "face_recognition_sface", "size": 38696353,
        "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"},
}


def verify(path, spec):
    path = Path(path)
    if not path.exists() or path.stat().st_size != spec["size"]:
        raise ValueError(f"Missing or incomplete model: {path}. Run face-research models.")
    if hashlib.sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
        raise ValueError(f"Model checksum mismatch: {path}")


def download(root):
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    for filename, spec in ASSETS.items():
        target = root / filename
        if target.exists():
            verify(target, spec)
            continue
        url = f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{REVISION}/models/{spec['directory']}/{filename}"
        temporary = target.with_suffix(".part")
        try:
            with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as output:
                count = 0
                while chunk := response.read(1024 * 1024):
                    count += len(chunk)
                    if count > spec["size"]:
                        raise ValueError("Model download exceeds expected size")
                    output.write(chunk)
            verify(temporary, spec); temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    (root / "manifest.json").write_text(json.dumps({"repository": "opencv/opencv_zoo",
        "revision": REVISION, "assets": ASSETS}, indent=2), encoding="utf-8")

