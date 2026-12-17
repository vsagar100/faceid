"""Experimental Apple Silicon SFace adapter; no change to YuNet or alignment."""
import json
import platform
import tempfile
from pathlib import Path

import cv2
import numpy as np

from .core import unit


def is_apple_silicon():
    return platform.system() == "Darwin" and platform.machine().lower() == "arm64"


def sface_input(aligned):
    # Match FaceRecognizerSF::feature: RGB NCHW float32, raw 0-255 pixels.
    return cv2.dnn.blobFromImage(aligned, 1.0, (112, 112), (0, 0, 0),
                                 swapRB=True, crop=False)


class CoreMLFeatures:
    def __init__(self, path, reference):
        if not is_apple_silicon():
            raise RuntimeError("Core ML requires native arm64 Python on macOS.")
        try:
            import onnxruntime as ort
        except ImportError as error:
            raise RuntimeError("Install Apple dependencies using python3 run.py --backend coreml.") from error
        if "CoreMLExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("Core ML provider is unavailable in this ONNX Runtime build.")
        self.version = ort.__version__
        with tempfile.TemporaryDirectory(prefix="faceid-provider-") as temporary:
            options = ort.SessionOptions()
            options.enable_profiling = True
            options.profile_file_prefix = str(Path(temporary) / "startup")
            self.session = ort.InferenceSession(str(path), sess_options=options, providers=[
                ("CoreMLExecutionProvider", {"MLComputeUnits": "CPUAndGPU"}),
                "CPUExecutionProvider"])
            self.session.disable_fallback()
            if "CoreMLExecutionProvider" not in self.session.get_providers():
                raise RuntimeError("Core ML failed to initialize.")
            inputs = self.session.get_inputs()
            if len(inputs) != 1 or len(self.session.get_outputs()) != 1:
                raise RuntimeError("Unexpected SFace ONNX input/output signature.")
            self.input_name = inputs[0].name
            # A deterministic non-biometric startup probe checks preprocessing and parity.
            rng = np.random.default_rng(41)
            probe = rng.integers(0, 256, (112, 112, 3), dtype=np.uint8)
            try:
                actual = unit(self.feature(probe))
                expected = unit(reference.feature(probe))
            finally:
                profile = Path(self.session.end_profiling())
            if actual.size != 128 or expected.size != 128 or float(actual @ expected) < 0.999:
                raise RuntimeError("Core ML SFace startup parity check failed; use --backend cpu.")
            events = json.loads(profile.read_text())
            if not any(event.get("args", {}).get("provider") == "CoreMLExecutionProvider"
                       for event in events):
                raise RuntimeError("No SFace nodes were delegated to Core ML; use --backend cpu.")
        # No permanent profiling files or participant data are retained.
        # Core ML may still execute delegated operators on CPU; this is not GPU proof.

    def feature(self, aligned):
        vector = np.asarray(self.session.run(None, {self.input_name: sface_input(aligned)})[0],
                            dtype=np.float32).reshape(-1)
        if vector.size != 128 or not np.isfinite(vector).all() or np.linalg.norm(vector) <= 1e-12:
            raise RuntimeError("Invalid SFace embedding returned by Core ML.")
        return vector
