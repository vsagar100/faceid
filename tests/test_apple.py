import os
import platform

import cv2
import numpy as np
import pytest

from face_research.apple import is_apple_silicon, sface_input


def test_sface_input_matches_opencv_reference():
    image = np.zeros((112, 112, 3), np.uint8)
    image[:] = (20, 40, 90)
    blob = sface_input(image)
    assert blob.shape == (1, 3, 112, 112)
    assert blob.dtype == np.float32
    np.testing.assert_array_equal(blob[0, :, 0, 0], [90, 40, 20])


def test_native_apple_detection():
    assert is_apple_silicon() == (platform.system() == 'Darwin' and platform.machine() == 'arm64')


@pytest.mark.skipif(os.getenv('FACEID_TEST_COREML') != '1', reason='opt-in native Apple runner and real models required')
def test_coreml_real_model_parity():
    from face_research.vision import OpenCVEngine
    from face_research.core import unit
    cpu = OpenCVEngine('models')
    apple = OpenCVEngine('models', backend='coreml')
    assert apple.runtime != cpu.runtime
    assert apple.model_id != cpu.model_id
    image = cv2.imread('.e2e-fixtures/face.jpg')
    assert image is not None
    cpu.detector.setInputSize((image.shape[1], image.shape[0]))
    _, faces = cpu.detector.detect(image)
    assert faces is not None and len(faces)
    aligned = cpu.recognizer.alignCrop(image, faces[0])
    expected = unit(cpu.recognizer.feature(aligned))
    actual = unit(apple.features.feature(aligned))
    assert float(expected @ actual) >= 0.999
