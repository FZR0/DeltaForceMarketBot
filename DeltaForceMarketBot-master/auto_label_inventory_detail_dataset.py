from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parent
DATASET_ROOT = PROJECT_ROOT / "datasets" / "delta_force_inventory_detail"
IMAGES_DIR = DATASET_ROOT / "images"
LABELS_DIR = DATASET_ROOT / "labels"
CLASSES_PATH = DATASET_ROOT / "classes.txt"
REPORT_PATH = DATASET_ROOT / "auto_label_report.json"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

# These regions are tuned for the current Garena inventory layout screenshots.
REGION_RATIOS = {
    "inventory_screen": (0.0, 0.0, 1.0, 1.0),
    "inventory_grid_region": (0.618, 0.085, 0.317, 0.785),
    "hafu_coin_icon": (0.786, 0.020, 0.015, 0.023),
    "hafu_coin_value_region": (0.802, 0.015, 0.060, 0.032),
}
GRID_COLUMNS = 6
GRID_ROWS = 10
ITEM_NAME_HEIGHT_RATIO = 0.20


def imread_unicode(path: Path) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def read_lines(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def clamp_bbox(bbox: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    x1 = max(0, min(width - 1, int(round(x1))))
    y1 = max(0, min(height - 1, int(round(y1))))
    x2 = max(x1 + 1, min(width, int(round(x2))))
    y2 = max(y1 + 1, min(height, int(round(y2))))
    return (x1, y1, x2, y2)


def bbox_from_ratios(ratios: tuple[float, float, float, float], width: int, height: int) -> tuple[int, int, int, int]:
    left_ratio, top_ratio, width_ratio, height_ratio = ratios
    x1 = width * left_ratio
    y1 = height * top_ratio
    x2 = width * (left_ratio + width_ratio)
    y2 = height * (top_ratio + height_ratio)
    return clamp_bbox((x1, y1, x2, y2), width, height)


def yolo_line(class_id: int, bbox: tuple[int, int, int, int], width: int, height: int) -> str:
    x1, y1, x2, y2 = bbox
    box_width = max(1, x2 - x1)
    box_height = max(1, y2 - y1)
    x_center = x1 + (box_width / 2)
    y_center = y1 + (box_height / 2)
    return (
        f"{class_id} "
        f"{x_center / width:.6f} "
        f"{y_center / height:.6f} "
        f"{box_width / width:.6f} "
        f"{box_height / height:.6f}"
    )


def iter_image_files(directory: Path) -> list[Path]:
    return sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def build_grid_cells(grid_bbox: tuple[int, int, int, int], width: int, height: int) -> list[tuple[int, int, int, int]]:
    x1, y1, x2, y2 = grid_bbox
    grid_width = x2 - x1
    grid_height = y2 - y1
    cell_width = grid_width / GRID_COLUMNS
    cell_height = grid_height / GRID_ROWS

    cells: list[tuple[int, int, int, int]] = []
    for row in range(GRID_ROWS):
        for column in range(GRID_COLUMNS):
            left = x1 + (cell_width * column)
            top = y1 + (cell_height * row)
            right = left + cell_width
            bottom = top + cell_height
            cells.append(clamp_bbox((left, top, right, bottom), width, height))
    return cells


def build_item_name_regions(cells: list[tuple[int, int, int, int]], width: int, height: int) -> list[tuple[int, int, int, int]]:
    regions: list[tuple[int, int, int, int]] = []
    for x1, y1, x2, y2 in cells:
        cell_height = y2 - y1
        name_bottom = y1 + max(10, cell_height * ITEM_NAME_HEIGHT_RATIO)
        regions.append(clamp_bbox((x1, y1, x2, name_bottom), width, height))
    return regions


def save_label_file(label_path: Path, lines: list[str]) -> None:
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main() -> int:
    class_names = read_lines(CLASSES_PATH)
    class_to_id = {class_name: index for index, class_name in enumerate(class_names)}
    summary_counter: Counter[str] = Counter()
    image_reports: list[dict] = []

    for image_path in iter_image_files(IMAGES_DIR):
        image = imread_unicode(image_path)
        if image is None:
            continue

        height, width = image.shape[:2]
        inventory_screen_bbox = bbox_from_ratios(REGION_RATIOS["inventory_screen"], width, height)
        grid_bbox = bbox_from_ratios(REGION_RATIOS["inventory_grid_region"], width, height)
        hafu_icon_bbox = bbox_from_ratios(REGION_RATIOS["hafu_coin_icon"], width, height)
        hafu_value_bbox = bbox_from_ratios(REGION_RATIOS["hafu_coin_value_region"], width, height)
        grid_cells = build_grid_cells(grid_bbox, width, height)
        item_name_regions = build_item_name_regions(grid_cells, width, height)

        detections: list[tuple[str, tuple[int, int, int, int]]] = [
            ("inventory_screen", inventory_screen_bbox),
            ("hafu_coin_icon", hafu_icon_bbox),
            ("hafu_coin_value_region", hafu_value_bbox),
        ]
        detections.extend(("inventory_grid_cell", bbox) for bbox in grid_cells)
        detections.extend(("inventory_item_name_region", bbox) for bbox in item_name_regions)

        label_lines = []
        for class_name, bbox in detections:
            summary_counter[class_name] += 1
            label_lines.append(yolo_line(class_to_id[class_name], bbox, width, height))

        save_label_file(LABELS_DIR / f"{image_path.stem}.txt", label_lines)
        image_reports.append(
            {
                "image": image_path.name,
                "label_count": len(label_lines),
                "classes": [class_name for class_name, _ in detections],
            }
        )

    report = {
        "image_count": len(iter_image_files(IMAGES_DIR)),
        "class_summary": dict(summary_counter),
        "images": image_reports,
        "notes": {
            "inventory_category": "Current selected inventory category is not auto-labeled yet; add manual labels later for OCR-driven category recognition.",
            "grid_layout": f"{GRID_COLUMNS} columns x {GRID_ROWS} rows",
        },
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Auto-labeled {report['image_count']} inventory detail images.")
    print(f"Report written to: {REPORT_PATH}")
    for class_name in class_names:
        print(f"{class_name}: {summary_counter.get(class_name, 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
