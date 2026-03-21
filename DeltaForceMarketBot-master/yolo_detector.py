from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable

import numpy as np

try:
    from ultralytics import YOLO
except ImportError:
    YOLO = None


def normalize_yolo_label(text: str) -> str:
    normalized = (text or "").strip().lower()
    normalized = normalized.replace("\\", "/")
    normalized = normalized.replace("_", " ").replace("-", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


@dataclass(slots=True)
class Detection:
    label: str
    confidence: float
    box: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.box
        return (int((x1 + x2) / 2), int((y1 + y2) / 2))

    def matches_any(self, class_names: Iterable[str]) -> bool:
        normalized_label = normalize_yolo_label(self.label)
        for class_name in class_names:
            candidate = normalize_yolo_label(class_name)
            if not candidate:
                continue
            if normalized_label == candidate or candidate in normalized_label or normalized_label in candidate:
                return True
        return False


class YoloScreenDetector:
    def __init__(
        self,
        model_path: str,
        confidence: float = 0.55,
        image_size: int = 960,
        max_detections: int = 40,
        device: str | None = None,
    ) -> None:
        if YOLO is None:
            raise ModuleNotFoundError("Missing ultralytics. Run `pip install ultralytics` first.")
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Missing YOLO model file: {model_path}")

        self.model_path = model_path
        self.confidence = float(confidence)
        self.image_size = int(image_size)
        self.max_detections = int(max_detections)
        self.device = device or None
        self.model = YOLO(model_path)

    def detect(
        self,
        frame: np.ndarray,
        class_names: Iterable[str] | None = None,
        confidence: float | None = None,
    ) -> list[Detection]:
        results = self.model.predict(
            source=frame,
            conf=float(confidence if confidence is not None else self.confidence),
            imgsz=self.image_size,
            max_det=self.max_detections,
            device=self.device,
            verbose=False,
        )
        if not results:
            return []

        result = results[0]
        boxes = getattr(result, "boxes", None)
        names = getattr(result, "names", {}) or {}
        if boxes is None:
            return []

        detections: list[Detection] = []
        for box in boxes:
            cls_tensor = getattr(box, "cls", None)
            conf_tensor = getattr(box, "conf", None)
            xyxy_tensor = getattr(box, "xyxy", None)
            if cls_tensor is None or conf_tensor is None or xyxy_tensor is None:
                continue

            class_id = int(cls_tensor[0].item())
            label = str(names.get(class_id, class_id))
            confidence_value = float(conf_tensor[0].item())
            x1, y1, x2, y2 = [int(value) for value in xyxy_tensor[0].tolist()]
            detections.append(
                Detection(
                    label=label,
                    confidence=confidence_value,
                    box=(x1, y1, x2, y2),
                )
            )

        if class_names is None:
            return sorted(detections, key=lambda item: item.confidence, reverse=True)

        filtered = [
            detection
            for detection in detections
            if detection.matches_any(class_names)
        ]
        return sorted(filtered, key=lambda item: item.confidence, reverse=True)

    def find_best_detection(
        self,
        frame: np.ndarray,
        class_names: Iterable[str],
        confidence: float | None = None,
    ) -> Detection | None:
        detections = self.detect(frame, class_names=class_names, confidence=confidence)
        return detections[0] if detections else None
