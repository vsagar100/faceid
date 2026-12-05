"""Prepare disposable engineering fixtures; these are not research enrollment data."""
from pathlib import Path
import urllib.request
import cv2
import numpy as np
from face_research.models import download

root = Path('.e2e-fixtures')
root.mkdir(exist_ok=True)
download('models')
url = 'https://raw.githubusercontent.com/opencv/opencv/4.10.0/samples/data/lena.jpg'
(root / 'face.jpg').write_bytes(urllib.request.urlopen(url, timeout=30).read())
assert cv2.imread(str(root / 'face.jpg')) is not None
cv2.imwrite(str(root / 'blank.jpg'), np.full((480, 640, 3), 110, dtype=np.uint8))
print('Disposable upstream OpenCV image and blank-frame fixtures prepared. Not an accuracy benchmark.')
