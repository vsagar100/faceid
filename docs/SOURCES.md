# Source and model provenance

Original application code was written for this project. Model files are third-party artifacts from OpenCV Zoo:

- Repository: https://github.com/opencv/opencv_zoo
- Pinned revision: `f12e12798e8314f7c074a6656816c048dcc95b7a`
- YuNet: https://github.com/opencv/opencv_zoo/tree/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet — MIT; full notice in `models/face_detection_yunet_LICENSE.txt`.
- SFace: https://github.com/opencv/opencv_zoo/tree/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_recognition_sface — Apache-2.0; full license in `models/face_recognition_sface_LICENSE.txt`.
- OpenCV tutorial: https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html
- API reference: https://docs.opencv.org/4.8.0/da/d09/classcv_1_1FaceRecognizerSF.html

`models/manifest.json` records model filenames, expected lengths and SHA-256 digests. Models are checked before inference. The downloader uses a pinned commit URL, not a moving branch.

The engineering smoke check used `samples/data/lena.jpg` from the official OpenCV 4.10.0 repository transiently. This sample is not shipped, enrolled in a research gallery or treated as an accuracy dataset. It supports only a model-loading/detection/embedding check.

No InsightFace checkpoints, public face datasets or participant data are redistributed in this package. Future model, code and dataset permissions must be checked independently at acquisition time.
