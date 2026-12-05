"""CPU reference adapter; a different adapter can preserve this observation contract."""
from pathlib import Path
import cv2
import numpy as np
from .models import ASSETS, verify
from .core import unit


class OpenCVEngine:
    def __init__(self, root):
        root = Path(root)
        for name, spec in ASSETS.items():
            verify(root / name, spec)
        detector_name, recognizer_name = ASSETS
        self.model_id = "yunet-2023mar+sface-2021dec:align5-bgr-unit-mean12-v1:" + ASSETS[recognizer_name]["sha256"]
        self.detector = cv2.FaceDetectorYN.create(str(root / detector_name), "", (320, 320), 0.85, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(root / recognizer_name), "",
                            cv2.dnn.DNN_BACKEND_OPENCV, cv2.dnn.DNN_TARGET_CPU)

    def analyze(self, image):
        height, width = image.shape[:2]
        self.detector.setInputSize((width, height))
        _, faces = self.detector.detect(image)
        observations = []
        if faces is None:
            return observations
        for face in faces:
            x, y, w, h = map(float, face[:4])
            left = max(0, int(x)); top = max(0, int(y))
            right = min(width, int(x + w)); bottom = min(height, int(y + h))
            crop = image[top:bottom, left:right]
            if crop.size == 0:
                continue
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            brightness = float(gray.mean())
            # Heuristic gates for the demo. They are not a trained face-quality model.
            reasons = []
            if min(w, h) < 70: reasons.append("face_too_small")
            if blur < 40: reasons.append("blur")
            if not 35 <= brightness <= 225: reasons.append("lighting")
            vector = None
            if not reasons:
                aligned = self.recognizer.alignCrop(image, face)
                vector = unit(self.recognizer.feature(aligned))
            observations.append({"box": [x, y, w, h], "embedding": vector,
                "quality": {"blur_variance": round(blur, 2), "brightness": round(brightness, 2),
                            "reasons": reasons}})
        return observations


def decode_jpeg(body):
    # Parse JPEG SOF dimensions before allocating decoded pixels (decompression bound).
    if len(body) < 4 or body[:2] != b"\xff\xd8":
        raise ValueError("Expected JPEG camera frame")
    position = 2; dimensions = None
    while position < len(body):
        if body[position] != 0xFF: raise ValueError("Malformed JPEG")
        while position < len(body) and body[position] == 0xFF: position += 1
        if position >= len(body): break
        marker = body[position]; position += 1
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7: continue
        if marker == 0xDA: break
        if position + 2 > len(body): break
        length = int.from_bytes(body[position:position+2], "big")
        if length < 2 or position + length > len(body): raise ValueError("Malformed JPEG segment")
        if marker in (0xC0, 0xC1, 0xC2):
            if length < 8: raise ValueError("Malformed JPEG dimensions")
            height = int.from_bytes(body[position+3:position+5], "big")
            width = int.from_bytes(body[position+5:position+7], "big")
            dimensions = (height, width)
            break
        position += length
    if dimensions is None or not (32 <= dimensions[0] <= 720 and 32 <= dimensions[1] <= 1280):
        raise ValueError("Camera frame must be between 32×32 and 1280×720")
    image = cv2.imdecode(np.frombuffer(body, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != dimensions:
        raise ValueError("Cannot decode camera JPEG")
    return image
