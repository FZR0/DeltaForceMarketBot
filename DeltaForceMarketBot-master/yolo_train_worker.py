from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def configure_console_encoding() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    if os.name != "nt":
        return

    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleCP(65001)
        kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass


def log(message: str) -> None:
    print(message, flush=True)


@dataclass(slots=True)
class SamplePair:
    image_path: Path
    label_path: Path


def parse_class_names(raw_value: str) -> list[str]:
    parts = [part.strip() for part in raw_value.replace("\n", ",").split(",")]
    names = [part for part in parts if part]
    deduplicated: list[str] = []
    seen: set[str] = set()
    for name in names:
        if name in seen:
            continue
        deduplicated.append(name)
        seen.add(name)
    if not deduplicated:
        raise ValueError("至少要提供一個 YOLO 類別名稱。")
    return deduplicated


def resolve_base_model(project_root: Path, model_value: str) -> str:
    model_text = model_value.strip() or "yolov8n.pt"
    candidate = Path(model_text)
    if candidate.is_file():
        return str(candidate)

    project_candidate = project_root / model_text
    if project_candidate.is_file():
        return str(project_candidate)

    return model_text


def iter_image_files(directory: Path) -> list[Path]:
    return sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def collect_flat_pairs(dataset_root: Path) -> list[SamplePair]:
    images_dir = dataset_root / "images"
    labels_dir = dataset_root / "labels"
    if not images_dir.is_dir() or not labels_dir.is_dir():
        raise FileNotFoundError("資料集根目錄下必須有 images/ 與 labels/ 資料夾。")

    pairs: list[SamplePair] = []
    missing_labels: list[str] = []
    for image_path in iter_image_files(images_dir):
        label_path = labels_dir / f"{image_path.stem}.txt"
        if not label_path.is_file():
            missing_labels.append(image_path.name)
            continue
        pairs.append(SamplePair(image_path=image_path, label_path=label_path))

    if missing_labels:
        preview = ", ".join(missing_labels[:10])
        raise FileNotFoundError(f"以下圖片缺少對應標註檔：{preview}")

    if not pairs:
        raise ValueError("images/ 內沒有可用的訓練圖片。")
    return pairs


def collect_split_pairs(dataset_root: Path) -> dict[str, list[SamplePair]] | None:
    images_root = dataset_root / "images"
    labels_root = dataset_root / "labels"
    split_names = ("train", "val")

    if not all((images_root / split).is_dir() for split in split_names):
        return None
    if not all((labels_root / split).is_dir() for split in split_names):
        return None

    grouped_pairs: dict[str, list[SamplePair]] = {}
    for split_name in split_names:
        split_pairs: list[SamplePair] = []
        for image_path in iter_image_files(images_root / split_name):
            label_path = labels_root / split_name / f"{image_path.stem}.txt"
            if not label_path.is_file():
                raise FileNotFoundError(f"{split_name} 缺少標註檔：{image_path.name}")
            split_pairs.append(SamplePair(image_path=image_path, label_path=label_path))
        if not split_pairs:
            raise ValueError(f"{split_name} 沒有可用的圖片。")
        grouped_pairs[split_name] = split_pairs

    return grouped_pairs


def validate_label_file(label_path: Path, class_count: int) -> bool:
    content = label_path.read_text(encoding="utf-8", errors="ignore").strip()
    if not content:
        return True

    for line_number, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 5:
            raise ValueError(f"標註格式錯誤：{label_path} 第 {line_number} 行應為 5 個欄位。")
        try:
            class_id = int(float(parts[0]))
            values = [float(part) for part in parts[1:]]
        except ValueError as error:
            raise ValueError(f"標註內容不是合法數字：{label_path} 第 {line_number} 行。") from error

        if class_id < 0 or class_id >= class_count:
            raise ValueError(f"class_id 超出範圍：{label_path} 第 {line_number} 行。")
        if any(value < 0 or value > 1 for value in values):
            raise ValueError(f"YOLO 標註座標必須介於 0 到 1：{label_path} 第 {line_number} 行。")
    return False


def ensure_prepared_dataset(
    dataset_root: Path,
    class_names: list[str],
    val_ratio: float,
    seed: int,
) -> tuple[Path, dict[str, int], bool, int]:
    split_pairs = collect_split_pairs(dataset_root)
    if split_pairs is not None:
        empty_label_count = 0
        for pairs in split_pairs.values():
            for pair in pairs:
                if validate_label_file(pair.label_path, len(class_names)):
                    empty_label_count += 1
        counts = {split_name: len(pairs) for split_name, pairs in split_pairs.items()}
        return dataset_root, counts, False, empty_label_count

    flat_pairs = collect_flat_pairs(dataset_root)
    empty_label_count = 0
    for pair in flat_pairs:
        if validate_label_file(pair.label_path, len(class_names)):
            empty_label_count += 1

    if len(flat_pairs) < 2:
        raise ValueError("至少需要 2 張有標註的圖片，才能自動切分 train/val。")

    prepared_root = dataset_root / "prepared_yolo"
    if prepared_root.exists():
        shutil.rmtree(prepared_root)

    for relative_path in (
        Path("images/train"),
        Path("images/val"),
        Path("labels/train"),
        Path("labels/val"),
    ):
        (prepared_root / relative_path).mkdir(parents=True, exist_ok=True)

    shuffled_pairs = list(flat_pairs)
    random.Random(seed).shuffle(shuffled_pairs)
    val_count = max(1, int(round(len(shuffled_pairs) * val_ratio)))
    if val_count >= len(shuffled_pairs):
        val_count = len(shuffled_pairs) - 1

    val_pairs = shuffled_pairs[:val_count]
    train_pairs = shuffled_pairs[val_count:]

    for split_name, pairs in (("train", train_pairs), ("val", val_pairs)):
        for pair in pairs:
            shutil.copy2(pair.image_path, prepared_root / "images" / split_name / pair.image_path.name)
            shutil.copy2(pair.label_path, prepared_root / "labels" / split_name / pair.label_path.name)

    counts = {"train": len(train_pairs), "val": len(val_pairs)}
    return prepared_root, counts, True, empty_label_count


def write_dataset_yaml(dataset_root: Path, class_names: list[str]) -> Path:
    yaml_path = dataset_root / "dataset_auto.yaml"
    lines = [
        f"path: {dataset_root.as_posix()}",
        "train: images/train",
        "val: images/val",
        "names:",
    ]
    for index, class_name in enumerate(class_names):
        lines.append(f"  {index}: {json.dumps(class_name, ensure_ascii=False)}")
    yaml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return yaml_path


def ensure_parent_dir(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train a YOLO model for Delta Force Market Bot.")
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--class-names", required=True)
    parser.add_argument("--base-model", default="yolov8n.pt")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--workers", type=int, default=-1)
    parser.add_argument("--device", default="")
    parser.add_argument("--project", default="")
    parser.add_argument("--run-name", default="")
    parser.add_argument("--val-ratio", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-model", default="")
    parser.add_argument("--validate-only", action="store_true")
    return parser


def main() -> int:
    configure_console_encoding()
    parser = build_parser()
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent
    dataset_root = Path(args.dataset_root).expanduser().resolve()
    class_names = parse_class_names(args.class_names)

    if not dataset_root.exists():
        raise FileNotFoundError(f"找不到資料集路徑：{dataset_root}")
    if not (0.05 <= args.val_ratio < 0.95):
        raise ValueError("val_ratio 必須介於 0.05 到 0.95 之間。")
    if args.epochs <= 0 or args.imgsz <= 0 or args.batch <= 0:
        raise ValueError("epochs、imgsz、batch 必須都大於 0。")
    if args.workers < -1:
        raise ValueError("workers 必須是 -1 或非負整數。")

    log(f"[TRAIN] 檢查資料集：{dataset_root}")
    prepared_root, counts, was_prepared, empty_label_count = ensure_prepared_dataset(
        dataset_root=dataset_root,
        class_names=class_names,
        val_ratio=args.val_ratio,
        seed=args.seed,
    )
    yaml_path = write_dataset_yaml(prepared_root, class_names)

    log(f"[TRAIN] 類別數量：{len(class_names)}")
    log(f"[TRAIN] 類別名稱：{', '.join(class_names)}")
    log(f"[TRAIN] train/val：{counts['train']}/{counts['val']}")
    log(f"[TRAIN] dataset yaml：{yaml_path}")
    log(f"[TRAIN] 資料集模式：{'自動切分' if was_prepared else '已提供 train/val'}")
    if empty_label_count:
        log(f"[TRAIN] 空白標註檔數量：{empty_label_count}，會視為合法負樣本。")

    if args.validate_only:
        log("[TRAIN] 資料集檢查完成。")
        return 0

    from ultralytics import YOLO

    base_model = resolve_base_model(project_root, args.base_model)
    project_dir = Path(args.project).expanduser().resolve() if args.project.strip() else (project_root / "runs" / "yolo")
    run_name = args.run_name.strip() or datetime.now().strftime("delta_force_%Y%m%d_%H%M%S")
    output_model = (
        Path(args.output_model).expanduser().resolve()
        if args.output_model.strip()
        else (project_root / "models" / "delta_force_market_best.pt")
    )
    resolved_workers = args.workers if args.workers >= 0 else (0 if os.name == "nt" else 8)

    ensure_parent_dir(output_model)
    project_dir.mkdir(parents=True, exist_ok=True)

    log(f"[TRAIN] 基礎模型：{base_model}")
    log(f"[TRAIN] 訓練輪數：{args.epochs}")
    log(f"[TRAIN] 影像尺寸：{args.imgsz}")
    log(f"[TRAIN] Batch：{args.batch}")
    log(f"[TRAIN] Workers：{resolved_workers}")
    log(f"[TRAIN] Device：{args.device or 'auto'}")
    log(f"[TRAIN] 輸出目錄：{project_dir}")
    log(f"[TRAIN] 執行名稱：{run_name}")
    log(f"[TRAIN] 目標模型輸出：{output_model}")
    log("[TRAIN] 開始訓練 YOLO 模型...")

    model = YOLO(base_model)
    model.train(
        data=str(yaml_path),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        workers=resolved_workers,
        device=args.device.strip() or None,
        project=str(project_dir),
        name=run_name,
        exist_ok=True,
        verbose=True,
    )

    best_model_path = project_dir / run_name / "weights" / "best.pt"
    if not best_model_path.exists():
        trainer = getattr(model, "trainer", None)
        trainer_best = getattr(trainer, "best", None) if trainer is not None else None
        if trainer_best:
            best_model_path = Path(str(trainer_best))

    if not best_model_path.exists():
        raise FileNotFoundError("訓練完成後仍找不到 best.pt。")

    shutil.copy2(best_model_path, output_model)
    log(f"[TRAIN] 已將最佳模型複製到：{output_model}")
    log("[TRAIN] YOLO 訓練完成。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as error:
        print(f"[ERROR] {error}", flush=True)
        traceback.print_exc()
        raise SystemExit(1)
