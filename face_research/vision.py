"""OpenCV reference pipeline with an optional Apple SFace inference backend."""
from pathlib import Path
import cv2
import numpy as np
from .models import ASSETS, verify
from .core import unit


class OpenCVEngine:
    def __init__(self, root, backend='cpu'):
        if backend not in ('cpu', 'coreml'):
            raise ValueError('Unsupported inference backend')
        self.runtime = 'OpenCV CPU'
        root = Path(root)
        for name, spec in ASSETS.items():
            verify(root / name, spec)
        detector_name, recognizer_name = ASSETS
        self.model_id = "yunet-2023mar+sface-2021dec:align5-bgr-unit-mean12-v1:" + ASSETS[recognizer_name]["sha256"]
        self.detector = cv2.FaceDetectorYN.create(str(root / detector_name), "", (320, 320), 0.85, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(root / recognizer_name), "",
                            cv2.dnn.DNN_BACKEND_OPENCV, cv2.dnn.DNN_TARGET_CPU)
        self.features = self.recognizer
        if backend == 'coreml':
            from .apple import CoreMLFeatures
            self.features = CoreMLFeatures(root / recognizer_name, self.recognizer)
            self.runtime = 'YuNet CPU / SFace Core ML (CPU/GPU eligible)'
            self.model_id += ':coreml-v1:' + self.features.version

    def analyze(self, image):
        height, width = image.shape[:2]
        self.detector.setInputSize((width, height))
        _, faces = self.detector.detect(image)
        observations = []
        if faces is None:
            return observations
        for face in faces:
            x, y, w, h = map(float, face[:4])
            crop = image[max(0,int(y)):min(height,int(y+h)), max(0,int(x)):min(width,int(x+w))]
            if not crop.size:
                continue
            reasons, warnings = [], []
            clipped = x <= 1 or y <= 1 or x+w >= width-1 or y+h >= height-1
            if clipped:
                reasons.append('face_clipped')
            if min(w, h) < 70:
                reasons.append('face_too_small')
            points = np.asarray(face[4:14], dtype=np.float32).reshape(5,2)
            eye_span = float(np.linalg.norm(points[1]-points[0]))
            pose_proxy = None
            if eye_span < 8 or not np.isfinite(points).all():
                reasons.append('alignment_unreliable')
            else:
                direction = (points[1]-points[0])/eye_span
                pose_proxy = abs(float((points[2]-(points[0]+points[1])/2) @ direction))/eye_span
                if pose_proxy > .35:
                    warnings.append('side_pose')
            aligned = self.recognizer.alignCrop(image, face)
            gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
            gray = gray[12:-12,12:-12]
            blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            brightness = float(gray.mean())
            if blur < 40:
                reasons.append('blur')
            if not 35 <= brightness <= 225:
                reasons.append('lighting')
            utility = float(np.clip(min(1,blur/150) * max(.2,1-abs(brightness-128)/128), .1, 1))
            vector = None if reasons else unit(self.features.feature(aligned))
            observations.append({'box': [x,y,w,h], 'embedding': vector,
                'quality': {'blur_variance': round(blur,2), 'brightness': round(brightness,2),
                            'utility': round(utility,3), 'face_pixels': [round(w,1),round(h,1)],
                            'detector_confidence': float(face[-1]), 'eye_span_pixels': round(eye_span,2),
                            'pose_proxy': round(pose_proxy,3) if pose_proxy is not None else None,
                            'dark_fraction': float(np.mean(gray<35)), 'bright_fraction': float(np.mean(gray>245)),
                            'reasons': reasons, 'warnings': warnings}})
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

