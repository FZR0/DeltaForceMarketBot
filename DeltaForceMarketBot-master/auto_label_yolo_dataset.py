from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parent
DATASET_ROOT = PROJECT_ROOT / "datasets" / "delta_force_market"
IMAGES_DIR = DATASET_ROOT / "images"
LABELS_DIR = DATASET_ROOT / "labels"
REPORT_PATH = DATASET_ROOT / "auto_label_report.json"
CLASSES_PATH = DATASET_ROOT / "classes.txt"
CONFIG_PATH = PROJECT_ROOT / "config" / "sys_info.json"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
IMAGE_WIDTH = 1920
IMAGE_HEIGHT = 1080
MANUAL_LABEL_OVERRIDES = {
    "market_idle_0009.png": [
        ("inventory_screen", (0, 0, IMAGE_WIDTH, IMAGE_HEIGHT)),
    ],
}


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as file:
        return json.load(file)


def imread_unicode(path: Path) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def read_lines(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def yolo_line(class_id: int, bbox: tuple[int, int, int, int]) -> str:
    x1, y1, x2, y2 = bbox
    width = max(1, x2 - x1)
    height = max(1, y2 - y1)
    x_center = x1 + (width / 2)
    y_center = y1 + (height / 2)
    return (
        f"{class_id} "
        f"{x_center / IMAGE_WIDTH:.6f} "
        f"{y_center / IMAGE_HEIGHT:.6f} "
        f"{width / IMAGE_WIDTH:.6f} "
        f"{height / IMAGE_HEIGHT:.6f}"
    )


def clamp_bbox(bbox: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    x1 = max(0, min(IMAGE_WIDTH - 1, int(x1)))
    y1 = max(0, min(IMAGE_HEIGHT - 1, int(y1)))
    x2 = max(x1 + 1, min(IMAGE_WIDTH, int(x2)))
    y2 = max(y1 + 1, min(IMAGE_HEIGHT, int(y2)))
    return (x1, y1, x2, y2)


def region_from_ratios(region_config: dict) -> tuple[int, int, int, int]:
    left = int(IMAGE_WIDTH * float(region_config["left"]))
    top = int(IMAGE_HEIGHT * float(region_config["top"]))
    width = int(IMAGE_WIDTH * float(region_config["width"]))
    height = int(IMAGE_HEIGHT * float(region_config["height"]))
    return (left, top, width, height)


def expand_bbox(bbox: tuple[int, int, int, int], padding: int = 6) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    return clamp_bbox((x1 - padding, y1 - padding, x2 + padding, y2 + padding))


def template_bbox(
    image: np.ndarray,
    template: np.ndarray,
    threshold: float,
    search_region: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, int, int] | None:
    if search_region is None:
        left, top, width, height = 0, 0, image.shape[1], image.shape[0]
    else:
        left, top, width, height = search_region

    roi = image[top : top + height, left : left + width]
    if roi.size == 0:
        return None
    if roi.shape[0] < template.shape[0] or roi.shape[1] < template.shape[1]:
        return None

    roi_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    template_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    result = cv2.matchTemplate(roi_gray, template_gray, cv2.TM_CCOEFF_NORMED)
    _, max_value, _, max_location = cv2.minMaxLoc(result)
    if max_value < threshold:
        return None

    x1 = left + max_location[0]
    y1 = top + max_location[1]
    x2 = x1 + template.shape[1]
    y2 = y1 + template.shape[0]
    return expand_bbox((x1, y1, x2, y2))


def save_label_file(label_path: Path, lines: list[str]) -> None:
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main() -> int:
    config = load_json(CONFIG_PATH)
    class_names = read_lines(CLASSES_PATH)
    class_to_id = {class_name: index for index, class_name in enumerate(class_names)}

    ai_regions = config["ai_regions"]
    item_name_region = config["item_name_region"]["window"]
    item_price_region = config["item_price_region"]["window"]

    top_navigation_region = region_from_ratios(ai_regions["top_navigation_region"]["window"])
    market_header_region = region_from_ratios(ai_regions["market_header_region"]["window"])
    left_category_region = region_from_ratios(ai_regions["left_category_region"]["window"])
    market_tabs_region = (0, 40, 760, 180)
    inventory_screen_bbox = clamp_bbox((0, 0, IMAGE_WIDTH, IMAGE_HEIGHT))
    item_name_bbox = clamp_bbox(
        (
            int(IMAGE_WIDTH * item_name_region["left"]),
            int(IMAGE_HEIGHT * item_name_region["top"]),
            int(IMAGE_WIDTH * (item_name_region["left"] + item_name_region["width"])),
            int(IMAGE_HEIGHT * (item_name_region["top"] + item_name_region["height"])),
        )
    )
    price_box_bbox = clamp_bbox(
        (
            int(IMAGE_WIDTH * item_price_region["left"]),
            int(IMAGE_HEIGHT * item_price_region["top"]),
            int(IMAGE_WIDTH * (item_price_region["left"] + item_price_region["width"])),
            int(IMAGE_HEIGHT * (item_price_region["top"] + item_price_region["height"])),
        )
    )

    templates = {
        "market_entry": [
            (imread_unicode(PROJECT_ROOT / "img" / "jiaoyisuo_garena.png"), 0.60, top_navigation_region),
            (imread_unicode(PROJECT_ROOT / "img" / "jiaoyisuo_tab.png"), 0.65, top_navigation_region),
            (imread_unicode(PROJECT_ROOT / "img" / "jiaoyihang.png"), 0.65, top_navigation_region),
        ],
        "market_on": [
            (imread_unicode(PROJECT_ROOT / "img" / "market_on.png"), 0.60, market_tabs_region),
        ],
        "buy_tab": [
            (imread_unicode(PROJECT_ROOT / "img" / "buy_menu.png"), 0.90, market_tabs_region),
        ],
        "ammo_menu": [
            (imread_unicode(PROJECT_ROOT / "img" / "danyao.png"), 0.60, left_category_region),
        ],
        "inventory_full": [
            (imread_unicode(PROJECT_ROOT / "img" / "full.png"), 0.60, None),
        ],
        "category_9x19mm": [
            (imread_unicode(PROJECT_ROOT / "img" / "bullet" / "9x19mm.png"), 0.60, left_category_region),
        ],
    }

    missing_templates = [
        class_name
        for class_name, candidates in templates.items()
        if any(template is None for template, _, _ in candidates)
    ]
    if missing_templates:
        raise FileNotFoundError(f"Missing template images for: {', '.join(sorted(set(missing_templates)))}")

    summary_counter: Counter[str] = Counter()
    image_reports: list[dict] = []

    image_paths = sorted(path for path in IMAGES_DIR.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES)
    for image_path in image_paths:
        image = imread_unicode(image_path)
        if image is None:
            continue

        detections: list[tuple[str, tuple[int, int, int, int]]] = []
        prefix = image_path.stem.rsplit("_", 1)[0]

        if prefix == "market_entry":
            target_classes = ["market_entry"]
        elif prefix == "market_idle":
            target_classes = ["buy_tab"]
        elif prefix == "inventory_screen":
            target_classes = []
        elif prefix == "inventory_full":
            target_classes = ["inventory_full"]
        else:
            target_classes = ["market_on", "buy_tab", "ammo_menu", "category_9x19mm"]

        for class_name in target_classes:
            for template, threshold, search_region in templates[class_name]:
                bbox = template_bbox(image, template, threshold, search_region)
                if bbox is None:
                    continue
                detections.append((class_name, bbox))
                break

        if prefix == "market_scene":
            detections.append(("item_name_box", item_name_bbox))
            detections.append(("price_box", price_box_bbox))
        elif prefix == "inventory_screen":
            detections.append(("inventory_screen", inventory_screen_bbox))

        for class_name, bbox in MANUAL_LABEL_OVERRIDES.get(image_path.name, []):
            detections.append((class_name, clamp_bbox(bbox)))

        unique_detections: list[tuple[str, tuple[int, int, int, int]]] = []
        seen_keys: set[tuple[str, tuple[int, int, int, int]]] = set()
        for class_name, bbox in detections:
            key = (class_name, bbox)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            unique_detections.append((class_name, bbox))
            summary_counter[class_name] += 1

        label_lines = [yolo_line(class_to_id[class_name], bbox) for class_name, bbox in unique_detections]
        save_label_file(LABELS_DIR / f"{image_path.stem}.txt", label_lines)

        image_reports.append(
            {
                "image": image_path.name,
                "prefix": prefix,
                "label_count": len(label_lines),
                "classes": [class_name for class_name, _ in unique_detections],
            }
        )

    report = {
        "image_count": len(image_paths),
        "class_summary": dict(summary_counter),
        "images": image_reports,
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Auto-labeled {len(image_paths)} images.")
    print(f"Report written to: {REPORT_PATH}")
    for class_name in class_names:
        print(f"{class_name}: {summary_counter.get(class_name, 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
