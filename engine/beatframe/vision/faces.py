"""Swappable FaceDetector plugins: OpenCV YuNet (MIT ONNX) + built-in Haar cascade fallback."""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

from beatframe.core.model_manager import ModelManager
from beatframe.core.registry import registry
from beatframe.schema.vision import BBox, FaceDetection

logger = logging.getLogger(__name__)


def _make_padded_box(box: BBox) -> BBox:
    """Head-and-shoulders box P_j per PRD §10.1: top +0.45h, bottom +0.90h, left/right +0.50w."""
    x1 = max(0.0, box.x - 0.50 * box.w)
    y1 = max(0.0, box.y - 0.45 * box.h)
    x2 = min(1.0, box.x2 + 0.50 * box.w)
    y2 = min(1.0, box.y2 + 0.90 * box.h)
    return BBox(
        x=round(x1, 5),
        y=round(y1, 5),
        w=round(max(1e-4, x2 - x1), 5),
        h=round(max(1e-4, y2 - y1), 5),
    )


def _filter_background_faces(
    faces: list[FaceDetection], bg_area_ratio: float
) -> list[FaceDetection]:
    """Keep all faces unless foreground faces exist; then ignore tiny background faces < 1.2%."""
    if len(faces) <= 1:
        return faces
    has_fg = any(f.box.area >= bg_area_ratio for f in faces)
    if not has_fg:
        return faces
    kept = [f for f in faces if f.box.area >= bg_area_ratio]
    return kept or faces


def _resize_for_inference(bgr: np.ndarray, max_edge: int = 960) -> tuple[np.ndarray, float]:
    h, w = bgr.shape[:2]
    scale = min(1.0, max_edge / float(max(w, h)))
    if scale < 1.0:
        resized = cv2.resize(
            bgr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA
        )
        return resized, scale
    return bgr, 1.0


def _check_yunet_available() -> tuple[bool, str]:
    if not hasattr(cv2, "FaceDetectorYN"):
        return False, "cv2.FaceDetectorYN missing in installed OpenCV"
    mm = ModelManager()
    path = mm.get_local_path("opencv_yunet")
    if path and path.exists():
        return True, f"YuNet ONNX ready at {path.name}"
    # Allow lazy download unless explicitly offline
    return True, "YuNet ONNX downloadable via ModelManager"


@registry.register(
    slot="face_detector",
    name="opencv_yunet",
    version="2023mar",
    licence="MIT",
    requires_gpu=False,
    description="OpenCV YuNet face + 5-landmark detector (~230KB ONNX, CPU-fast).",
    availability_check=_check_yunet_available,
    tags=("faces", "landmarks", "onnx"),
)
class OpenCvYuNetFaceDetector:
    def __init__(
        self,
        min_conf: float = 0.65,
        bg_face_area_ratio: float = 0.012,
        allow_download: bool = True,
    ) -> None:
        self.min_conf = float(min_conf)
        self.bg_face_area_ratio = float(bg_face_area_ratio)
        self.model_path: Path | None = ModelManager().ensure_model(
            "opencv_yunet", allow_download=allow_download
        )
        if self.model_path is None or not self.model_path.exists():
            raise RuntimeError("YuNet ONNX weights not locally available and download failed")
        self._detector: cv2.FaceDetectorYN | None = None

    def _get_detector(self, size: tuple[int, int]) -> cv2.FaceDetectorYN:
        """Load the network once and reuse it; only the input size changes per photo."""
        if self._detector is None:
            # OpenCV 5's new DNN graph engine logs a harmless "Targets are not supported"
            # warning when the detector sets its (CPU) target; keep it out of the console.
            logging = cv2.utils.logging
            previous = logging.getLogLevel()
            logging.setLogLevel(logging.LOG_LEVEL_ERROR)
            try:
                self._detector = cv2.FaceDetectorYN.create(
                    str(self.model_path),
                    "",
                    size,
                    score_threshold=self.min_conf,
                    nms_threshold=0.3,
                    top_k=50,
                )
            finally:
                logging.setLogLevel(previous)
        else:
            self._detector.setInputSize(size)
        return self._detector

    def detect(self, bgr: np.ndarray) -> list[FaceDetection]:
        small, _ = _resize_for_inference(bgr, max_edge=960)
        sh, sw = small.shape[:2]
        _, raw = self._get_detector((sw, sh)).detect(small)
        if raw is None or len(raw) == 0:
            return []

        faces: list[FaceDetection] = []
        for idx, row in enumerate(raw):
            x, y, w, h = float(row[0]), float(row[1]), float(row[2]), float(row[3])
            score = float(row[14])
            if score < self.min_conf or w <= 2 or h <= 2:
                continue
            nx = float(np.clip(x / sw, 0.0, 0.999))
            ny = float(np.clip(y / sh, 0.0, 0.999))
            nw = float(np.clip(w / sw, 1e-4, 1.0 - nx))
            nh = float(np.clip(h / sh, 1e-4, 1.0 - ny))
            box = BBox(x=round(nx, 5), y=round(ny, 5), w=round(nw, 5), h=round(nh, 5))

            # 5 landmarks: right_eye, left_eye, nose, right_mouth, left_mouth
            lm = [
                (
                    round(float(np.clip(row[4] / sw, 0.0, 1.0)), 5),
                    round(float(np.clip(row[5] / sh, 0.0, 1.0)), 5),
                ),
                (
                    round(float(np.clip(row[6] / sw, 0.0, 1.0)), 5),
                    round(float(np.clip(row[7] / sh, 0.0, 1.0)), 5),
                ),
                (
                    round(float(np.clip(row[8] / sw, 0.0, 1.0)), 5),
                    round(float(np.clip(row[9] / sh, 0.0, 1.0)), 5),
                ),
                (
                    round(float(np.clip(row[10] / sw, 0.0, 1.0)), 5),
                    round(float(np.clip(row[11] / sh, 0.0, 1.0)), 5),
                ),
                (
                    round(float(np.clip(row[12] / sw, 0.0, 1.0)), 5),
                    round(float(np.clip(row[13] / sh, 0.0, 1.0)), 5),
                ),
            ]
            eye_y = float(np.clip(0.5 * (lm[0][1] + lm[1][1]), box.y, box.y2))
            eye_mid_x = 0.5 * (lm[0][0] + lm[1][0])
            nose_x = lm[2][0]
            yaw = float(np.clip((nose_x - eye_mid_x) / max(1e-4, box.w * 0.35), -1.0, 1.0))

            faces.append(
                FaceDetection(
                    id=f"face{idx}",
                    box=box,
                    padded_box=_make_padded_box(box),
                    landmarks=lm,
                    eye_y=round(eye_y, 5),
                    score=round(score, 4),
                    yaw=round(yaw, 4),
                )
            )

        faces.sort(key=lambda f: f.box.area, reverse=True)
        faces = _filter_background_faces(faces, self.bg_face_area_ratio)
        for i, f in enumerate(faces):
            f.id = f"face{i}"
        return faces


@registry.register(
    slot="face_detector",
    name="opencv_haar_fallback",
    version="1.0.0",
    licence="Apache-2.0",
    requires_gpu=False,
    description="Zero-download OpenCV Haar cascade fallback face detector.",
    tags=("faces", "offline", "fallback"),
)
class OpenCvHaarFaceDetector:
    def __init__(self, bg_face_area_ratio: float = 0.012) -> None:
        self.bg_face_area_ratio = float(bg_face_area_ratio)
        cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
        self.cascade = cv2.CascadeClassifier(cascade_path)

    def detect(self, bgr: np.ndarray) -> list[FaceDetection]:
        small, _ = _resize_for_inference(bgr, max_edge=800)
        sh, sw = small.shape[:2]
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        rects = self.cascade.detectMultiScale(
            gray, scaleFactor=1.12, minNeighbors=5, minSize=(24, 24)
        )
        faces: list[FaceDetection] = []
        for idx, (x, y, w, h) in enumerate(rects):
            nx = float(np.clip(x / sw, 0.0, 0.999))
            ny = float(np.clip(y / sh, 0.0, 0.999))
            nw = float(np.clip(w / sw, 1e-4, 1.0 - nx))
            nh = float(np.clip(h / sh, 1e-4, 1.0 - ny))
            box = BBox(x=round(nx, 5), y=round(ny, 5), w=round(nw, 5), h=round(nh, 5))
            faces.append(
                FaceDetection(
                    id=f"face{idx}",
                    box=box,
                    padded_box=_make_padded_box(box),
                    landmarks=[],
                    eye_y=round(box.y + 0.38 * box.h, 5),
                    score=0.75,
                    yaw=0.0,
                )
            )
        faces.sort(key=lambda f: f.box.area, reverse=True)
        faces = _filter_background_faces(faces, self.bg_face_area_ratio)
        for i, f in enumerate(faces):
            f.id = f"face{i}"
        return faces
