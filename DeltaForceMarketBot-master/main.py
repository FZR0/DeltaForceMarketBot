import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

import cv2
import pytesseract
import keyboard
import numpy as np
import pandas as pd
import pyautogui
import pygetwindow as gw
from PIL import Image
from pyautogui import ImageNotFoundException
from pytesseract import Output

from yolo_detector import YoloScreenDetector


BASE_DIR = os.environ.get("DFMB_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)


def configure_console_encoding() -> None:
    """Force UTF-8 console output on Windows so Chinese logs display correctly."""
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


configure_console_encoding()


TESSERACT_CANDIDATES = [
    os.environ.get("TESSERACT_CMD"),
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"D:\Program Files\Tesseract-OCR\tesseract.exe",
]

for tesseract_cmd in TESSERACT_CANDIDATES:
    if tesseract_cmd and os.path.exists(tesseract_cmd):
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        break

# ?蔭?亙?
if not os.path.exists("log"):
    os.makedirs("log")
log_timestamp = datetime.now().strftime("%Y%m%d_%H-%M-%S")
log_file = f"log/log_{log_timestamp}.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger()


# ?蔭?典?
ITEM_CONFIG_FILE = "config/buy_items_info.json"
SYS_CONFIG_FILE = "config/sys_info.json"
LOG_FILE = "log/price_log.xlsx"
LOG_COLUMNS = ["timestamp", "target_name", "detected_name", "quantity", "price"]
AI_REGION_DEFAULTS = {
    "market_header_region": {
        "window": {"left": 0.58, "top": 0.015, "width": 0.34, "height": 0.12},
        "borderless_window": {"left": 0.58, "top": 0.015, "width": 0.34, "height": 0.12},
    },
    "top_navigation_region": {
        "window": {"left": 0.015, "top": 0.0, "width": 0.94, "height": 0.10},
        "borderless_window": {"left": 0.015, "top": 0.0, "width": 0.94, "height": 0.10},
    },
    "left_category_region": {
        "window": {"left": 0.015, "top": 0.14, "width": 0.24, "height": 0.80},
        "borderless_window": {"left": 0.015, "top": 0.12, "width": 0.24, "height": 0.82},
    },
}


def load_config(file_path: str):
    """Load a JSON config file."""
    try:
        with open(file_path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"[ERROR] 找不到設定檔：{file_path}")
    except json.JSONDecodeError:
        print(f"[ERROR] 設定檔 JSON 格式錯誤：{file_path}")
    except Exception as e:
        print(f"[ERROR] 載入設定檔失敗 {file_path}: {e}")
    return {}


def parse_bool(value, default: bool = False) -> bool:
    """Parse a flexible boolean-like value."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def parse_detector_mode(value, default: str = "classic") -> str:
    """Normalize the configured image detector backend."""
    allowed_modes = {"classic", "yolo", "hybrid"}
    candidate = str(value or default).strip().lower()
    return candidate if candidate in allowed_modes else default


# 視窗搜尋
def select_best_window(windows: list):
    candidates = []
    for matched_window in windows:
        try:
            if getattr(matched_window, "isMinimized", False):
                continue
            width = int(getattr(matched_window, "width", 0) or 0)
            height = int(getattr(matched_window, "height", 0) or 0)
            area = max(width, 0) * max(height, 0)
            if area <= 0:
                continue
            title = getattr(matched_window, "title", "").strip()
            candidates.append((area, len(title), matched_window))
        except Exception:
            continue

    if candidates:
        return max(candidates, key=lambda item: (item[0], item[1]))[2]

    return windows[0] if windows else None


def get_exact_title_windows(expected_title: str) -> list:
    exact_matches = []
    for matched_window in gw.getWindowsWithTitle(expected_title):
        try:
            actual_title = (getattr(matched_window, "title", "") or "").strip()
            if actual_title == expected_title:
                exact_matches.append(matched_window)
        except Exception:
            continue
    return exact_matches


def get_active_window_title() -> str:
    try:
        active_window = gw.getActiveWindow()
        if active_window is None:
            return ""
        return (getattr(active_window, "title", "") or "").strip()
    except Exception:
        return ""


def find_game_window(expected_title: str):
    visible_titles = [title for title in gw.getAllTitles() if title.strip()]
    selected_window = select_best_window(get_exact_title_windows(expected_title))
    if selected_window is not None:
        logger.info(f"已選擇遊戲視窗：{selected_window.title}")
        return selected_window

    sample_titles = ", ".join(visible_titles[:10]) if visible_titles else "no visible window titles"
    raise RuntimeError(
        "找不到遊戲視窗。"
        f"只接受標題完全符合「{expected_title}」的視窗。"
        "請先開啟遊戲，切成視窗化或無邊框模式，"
        "並確認不是其他啟動器或子視窗。"
        f"目前可見視窗標題範例：{sample_titles}"
    )


def prepare_game_window(window, target_size: list[int] | tuple[int, int]):
    """Resize and move the game window; fail fast if the geometry is not usable."""
    resize_error = None
    move_error = None

    try:
        window.resizeTo(target_size[0], target_size[1])
    except Exception as e:
        resize_error = e

    try:
        window.moveTo(0, 0)
    except Exception as e:
        move_error = e

    time.sleep(0.2)

    region = (int(window.left), int(window.top), int(window.width), int(window.height))
    geometry_errors = []
    if resize_error is not None:
        geometry_errors.append(f"無法調整遊戲視窗大小：{resize_error}")
    if move_error is not None:
        geometry_errors.append(f"無法將遊戲視窗移到左上角：{move_error}")
    if region[0] != 0 or region[1] != 0:
        geometry_errors.append(
            f"遊戲視窗位置不正確：目前為 ({region[0]}, {region[1]})，預期為 (0, 0)"
        )
    if region[2] != target_size[0] or region[3] != target_size[1]:
        geometry_errors.append(
            "遊戲視窗大小不正確："
            f"目前為 {region[2]}x{region[3]}，預期為 {target_size[0]}x{target_size[1]}"
        )

    if geometry_errors:
        raise RuntimeError(
            "無法正確讀取遊戲視窗，程式已停止。"
            + "｜".join(geometry_errors)
            + "｜請確認遊戲是 Garena Delta Force 視窗，並使用視窗化或無邊框模式，"
            + "且遊戲與 Bot 使用相同權限執行。"
        )
    return region


def build_window_region(region_config: dict) -> tuple[int, int, int, int]:
    """Convert a normalized region config into an absolute screen region."""
    return (
        REGION[0] + int(SCREEN_WIDTH * region_config["left"]),
        REGION[1] + int(SCREEN_HEIGHT * region_config["top"]),
        int(SCREEN_WIDTH * region_config["width"]),
        int(SCREEN_HEIGHT * region_config["height"]),
    )


def get_region_config(config_key: str, fallback_config: dict) -> dict:
    """Get a region config for the current window type with a fallback."""
    region_groups = SYS_CONFIG.get("ai_regions", {})
    typed_config = region_groups.get(config_key, {})
    return typed_config.get(WINDOW_TYPE, fallback_config[WINDOW_TYPE])


def move_to_window_position(x_ratio: float, y_ratio: float) -> None:
    """Move the cursor to a position relative to the game window."""
    require_game_window_ready(f"移動到視窗相對座標 {x_ratio:.3f},{y_ratio:.3f}")
    pyautogui.moveTo(REGION[0] + (SCREEN_WIDTH * x_ratio), REGION[1] + (SCREEN_HEIGHT * y_ratio))


def refresh_game_window_region() -> None:
    """Refresh the cached game window geometry."""
    global REGION, SCREEN_WIDTH, SCREEN_HEIGHT

    REGION = (int(window.left), int(window.top), int(window.width), int(window.height))
    SCREEN_WIDTH = REGION[2]
    SCREEN_HEIGHT = REGION[3]


def ensure_game_window_ready(action_name: str, auto_focus: bool = True) -> bool:
    """Verify that the exact game window exists and remains usable."""
    global window

    selected_window = select_best_window(get_exact_title_windows(STRICT_WINDOW_TITLE))
    if selected_window is None:
        logger.error(
            f"視窗檢查[{action_name}]：異常｜"
            f"找不到標題完全符合「{STRICT_WINDOW_TITLE}」的視窗。"
        )
        return False

    window = selected_window
    if auto_focus:
        focus_game_window()
    else:
        refresh_game_window_region()

    active_title = get_active_window_title()
    actual_title = (getattr(window, "title", "") or "").strip()
    minimized = bool(getattr(window, "isMinimized", False))
    left = int(getattr(window, "left", 0) or 0)
    top = int(getattr(window, "top", 0) or 0)
    width = int(getattr(window, "width", 0) or 0)
    height = int(getattr(window, "height", 0) or 0)
    title_ok = actual_title == STRICT_WINDOW_TITLE
    active_ok = active_title == STRICT_WINDOW_TITLE
    size_ok = width > 0 and height > 0
    is_normal = title_ok and active_ok and not minimized and size_ok

    logger.info(
        f"視窗檢查[{action_name}]：{'正常' if is_normal else '異常'}｜"
        f"視窗標題：{actual_title or '空白'}｜"
        f"前景視窗：{active_title or '空白'}｜"
        f"最小化：{'是' if minimized else '否'}｜"
        f"位置：({left}, {top})｜大小：{width}x{height}"
    )
    return is_normal


def require_game_window_ready(action_name: str, auto_focus: bool = True) -> None:
    global IS_RUNNING, IS_PAUSED, SHOULD_EXIT

    if not ensure_game_window_ready(action_name, auto_focus=auto_focus):
        IS_RUNNING = False
        IS_PAUSED = False
        SHOULD_EXIT = True
        raise RuntimeError(
            f"視窗檢查失敗：{action_name}。"
            f"目前只接受標題完全符合「{STRICT_WINDOW_TITLE}」的 Garena Delta Force 視窗。"
            "程式已停止。"
        )


def focus_game_window() -> None:
    """Try to bring the game window back to the foreground."""
    try:
        if getattr(window, "isMinimized", False):
            window.restore()
            controlled_sleep(0.2, break_on_stop=False)
    except Exception:
        pass

    try:
        window.activate()
        controlled_sleep(0.2, break_on_stop=False)
    except Exception as e:
        logger.warning(f"無法將遊戲視窗切回前景：{e}")

    refresh_game_window_region()


def save_debug_screenshot(tag: str) -> str:
    """Save a screenshot of the current game region for debugging."""
    require_game_window_ready(f"儲存偵錯截圖 {tag}")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = os.path.join("log", f"{tag}_{timestamp}.png")
    pyautogui.screenshot(region=REGION).save(file_path)
    return file_path


def ocr_image_to_string(image, config: str) -> str:
    """Run OCR with language fallbacks defined in config."""
    for language in OCR_LANGUAGES:
        try:
            return pytesseract.image_to_string(image, lang=language, config=config)
        except pytesseract.TesseractError as e:
            logger.warning(f"OCR failed with language '{language}': {e}")
    raise RuntimeError(f"All OCR language candidates failed: {OCR_LANGUAGES}")


IS_RUNNING = False
IS_PAUSED = False
SHOULD_EXIT = False

# ?蝸?蔭?辣
ITEM_CONFIG = load_config(ITEM_CONFIG_FILE)
SYS_CONFIG = load_config(SYS_CONFIG_FILE)
OCR_LANGUAGES = SYS_CONFIG.get("ocr_languages", ["chi_tra+eng", "chi_sim+eng", "eng"])
if isinstance(OCR_LANGUAGES, str):
    OCR_LANGUAGES = [OCR_LANGUAGES]
ITEM_MATCH_THRESHOLD = float(SYS_CONFIG.get("item_match_threshold", 0.95))
RETRY_DELAY_SECONDS = float(SYS_CONFIG.get("retry_delay_seconds", 3))
AI_MODE_ENABLED = parse_bool(
    os.environ.get("DFMB_AI_MODE"),
    parse_bool(SYS_CONFIG.get("ai_mode_enabled", False)),
)
AUTO_START_ON_LAUNCH = parse_bool(os.environ.get("DFMB_AUTO_START"), False)
DETECTOR_MODE = parse_detector_mode(
    os.environ.get("DFMB_DETECTOR_MODE"),
    SYS_CONFIG.get("detector_mode", "classic"),
)
YOLO_CONFIG = SYS_CONFIG.get("yolo", {})
YOLO_CLASS_ALIASES = SYS_CONFIG.get("yolo_class_aliases", {})
AI_TEXT_THRESHOLDS = SYS_CONFIG.get("ai_text_thresholds", {})
AI_MARKET_TEXT_THRESHOLD = float(AI_TEXT_THRESHOLDS.get("market_text", 0.72))
AI_CATEGORY_TEXT_THRESHOLD = float(AI_TEXT_THRESHOLDS.get("category_text", 0.76))
AI_MARKET_TAB_TEXT_THRESHOLD = float(AI_TEXT_THRESHOLDS.get("market_tab_text", 0.82))

# 視窗設定
STRICT_WINDOW_TITLE = str(SYS_CONFIG.get("strict_window_title", "Garena Delta Force")).strip() or "Garena Delta Force"
WINDOW_TITLES = [STRICT_WINDOW_TITLE]
WINDOW_RESIZE = SYS_CONFIG["windows_resize"]
window = find_game_window(STRICT_WINDOW_TITLE)
REGION = prepare_game_window(window, WINDOW_RESIZE)
SCREEN_WIDTH = REGION[2]
SCREEN_HEIGHT = REGION[3]

WINDOW_TYPE = "window"

# ?遣?啣銝剜???
MAP_NAME_CH = SYS_CONFIG["name_cn_mapping"]

# 雿蔭????
POSITION_MAP = SYS_CONFIG["position_mapping"]

# 韐凋僭?雿蔭
BUY_BUTTON_POSITION = SYS_CONFIG["buy_button_position"]

# 韐凋僭?圈???
ONE_TIME_BUY_NUM_MAPPING = SYS_CONFIG["one_time_buy_num_mapping"]

# ????曄?頝臬?
MENU_BUTTON_IMG_PATH_MAPPING = SYS_CONFIG["menu_button_img_path_mapping"]


def deduplicate_strings(values: list[str]) -> list[str]:
    """Return strings without duplicates while preserving order."""
    deduplicated: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        deduplicated.append(normalized)
        seen.add(normalized)
    return deduplicated


def resolve_model_path(model_path: str) -> str:
    """Resolve the configured model path against the project root."""
    if os.path.isabs(model_path):
        return model_path
    return os.path.join(BASE_DIR, model_path)


def get_yolo_class_aliases(img_path: str) -> list[str]:
    """Translate a legacy template path into candidate YOLO class names."""
    normalized_path = img_path.replace("\\", "/")
    image_name = os.path.basename(normalized_path)
    stem = Path(image_name).stem
    parent = os.path.basename(os.path.dirname(normalized_path))

    configured_aliases: list[str] = []
    for lookup_key in (
        normalized_path,
        image_name,
        stem,
        f"{parent}/{image_name}" if parent else "",
        f"{parent}/{stem}" if parent else "",
    ):
        alias_value = YOLO_CLASS_ALIASES.get(lookup_key)
        if isinstance(alias_value, str):
            configured_aliases.append(alias_value)
        elif isinstance(alias_value, list):
            configured_aliases.extend(str(alias).strip() for alias in alias_value if str(alias).strip())

    generated_aliases = [
        stem,
        stem.replace("_", " "),
        stem.replace("-", " "),
        stem.replace("_", "-"),
        stem.replace("-", "_"),
    ]
    if parent and parent != "img":
        generated_aliases.extend(
            [
                f"{parent}/{stem}",
                f"{parent}:{stem}",
                f"{parent} {stem}",
            ]
        )

    return deduplicate_strings(configured_aliases + generated_aliases)


def capture_region_frame(region: tuple[int, int, int, int]) -> np.ndarray:
    """Capture a raw RGB frame for YOLO detection."""
    screenshot = pyautogui.screenshot(region=region)
    return np.array(screenshot)


def build_yolo_detector() -> YoloScreenDetector:
    """Create the YOLO detector from config."""
    model_path = str(YOLO_CONFIG.get("model_path", "")).strip()
    if not model_path:
        raise RuntimeError("已啟用 YOLO 偵測模式，但尚未設定 yolo.model_path。")

    resolved_model_path = resolve_model_path(model_path)
    return YoloScreenDetector(
        model_path=resolved_model_path,
        confidence=float(YOLO_CONFIG.get("confidence", 0.55)),
        image_size=int(YOLO_CONFIG.get("image_size", 960)),
        max_detections=int(YOLO_CONFIG.get("max_detections", 40)),
        device=str(YOLO_CONFIG.get("device", "")).strip() or None,
    )


YOLO_DETECTOR: YoloScreenDetector | None = None
YOLO_DETECTOR_ERROR: str | None = None
if DETECTOR_MODE in {"yolo", "hybrid"}:
    try:
        YOLO_DETECTOR = build_yolo_detector()
        logger.info(
            f"已載入 YOLO 偵測模型：{YOLO_DETECTOR.model_path}｜"
            f"模式：{DETECTOR_MODE}"
        )
    except Exception as error:
        YOLO_DETECTOR_ERROR = str(error)
        if DETECTOR_MODE == "yolo":
            raise RuntimeError(f"YOLO 偵測模式初始化失敗：{error}") from error
        logger.warning(
            f"YOLO 偵測初始化失敗，將退回經典模板模式：{error}"
        )


if not os.path.exists(LOG_FILE):
    df = pd.DataFrame(columns=LOG_COLUMNS)
    df.to_excel(LOG_FILE, index=False)
else:
    try:
        existing_data = pd.read_excel(LOG_FILE)
        empty_row = pd.DataFrame(
            {
                "timestamp": [datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
                "target_name": ["----------------"],
                "detected_name": ["session-start"],
                "quantity": ["--------"],
                "price": ["--------"],
            }
        )
        updated_data = pd.concat([existing_data, empty_row], ignore_index=True)
        updated_data.to_excel(LOG_FILE, index=False)
        logger.info("已在價格紀錄中新增分隔列。")
    except Exception as e:
        logger.error(f"初始化價格紀錄失敗：{e}")
        df = pd.DataFrame(columns=LOG_COLUMNS)
        df.to_excel(LOG_FILE, index=False)


def log_to_excel(
    item_name: str, buyed_name: str, buyed_num: int, price: int | None
) -> None:
    """Append a purchase record to the Excel log."""
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_data = pd.DataFrame(
        {
            "timestamp": [current_time],
            "target_name": [item_name],
            "detected_name": [buyed_name],
            "quantity": [buyed_num],
            "price": [price if price is not None else "N/A"],
        }
    )
    try:
        existing_data = pd.read_excel(LOG_FILE)
        updated_data = pd.concat([existing_data, new_data], ignore_index=True)
        updated_data.to_excel(LOG_FILE, index=False)
    except Exception as e:
        logger.error(f"寫入 Excel 紀錄失敗：{e}")
        new_data.to_excel(LOG_FILE, index=False)


def take_screenshot(region: tuple[int, int, int, int], scale_percent: int = 400) -> np.ndarray:
    """Capture and preprocess a screenshot for OCR."""
    require_game_window_ready(f"OCR 截圖 {region}")
    screenshot = pyautogui.screenshot(region=region)
    screenshot_np = np.array(screenshot)
    screenshot_bgr = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(screenshot_bgr, cv2.COLOR_BGR2GRAY)
    denoised = cv2.fastNlMeansDenoising(
        gray,
        h=15,
        templateWindowSize=7,
        searchWindowSize=21,
    )
    scale_percent = 175
    width = int(denoised.shape[1] * scale_percent / 100)
    height = int(denoised.shape[0] * scale_percent / 100)
    resized = cv2.resize(denoised, (width, height), interpolation=cv2.INTER_CUBIC)
    cv2.imwrite("./img/name.png", resized)
    return resized


def take_text_screenshot(region: tuple[int, int, int, int], scale_percent: int = 220) -> tuple[np.ndarray, float]:
    """Capture a region and preprocess it for OCR text detection."""
    require_game_window_ready(f"文字 OCR 截圖 {region}")
    screenshot = pyautogui.screenshot(region=region)
    screenshot_np = np.array(screenshot)
    gray = cv2.cvtColor(screenshot_np, cv2.COLOR_RGB2GRAY)
    denoised = cv2.fastNlMeansDenoising(gray, h=12, templateWindowSize=7, searchWindowSize=21)
    scale_ratio = scale_percent / 100
    resized = cv2.resize(
        denoised,
        None,
        fx=scale_ratio,
        fy=scale_ratio,
        interpolation=cv2.INTER_CUBIC,
    )
    thresholded = cv2.threshold(resized, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    return thresholded, scale_ratio


def ocr_image_to_data(image, config: str) -> dict | None:
    """Run OCR with detailed bounding boxes and language fallbacks."""
    for language in OCR_LANGUAGES:
        try:
            return pytesseract.image_to_data(
                image,
                lang=language,
                config=config,
                output_type=Output.DICT,
            )
        except pytesseract.TesseractError as e:
            logger.warning(f"OCR data extraction failed with language '{language}': {e}")
    return None


def normalize_visual_text(text: str) -> str:
    """Normalize OCR text for market and category matching."""
    normalized = (text or "").upper()
    normalized = normalized.replace("（", "(").replace("）", ")")
    normalized = normalized.replace("．", ".").replace("：", ":")
    normalized = normalized.replace("，", ",").replace("。", ".")
    normalized = normalized.replace("一", "-").replace("—", "-").replace("_", "-")
    normalized = re.sub(r"\s+", "", normalized)
    return normalized.strip()


def get_visual_text_similarity(candidate: str, target: str) -> float:
    """Score OCR text against a target label."""
    candidate_text = normalize_visual_text(candidate)
    target_text = normalize_visual_text(target)
    if not candidate_text or not target_text:
        return 0.0

    ratio = SequenceMatcher(None, candidate_text, target_text).ratio()
    if target_text in candidate_text or candidate_text in target_text:
        overlap = min(len(candidate_text), len(target_text)) / max(len(candidate_text), len(target_text))
        ratio = max(ratio, 0.82 + (0.18 * overlap))
    return ratio


def extract_text_candidates_from_region(
    region: tuple[int, int, int, int],
    config: str = "--psm 6",
    min_confidence: float = 25,
) -> list[dict]:
    """Extract OCR text blocks with approximate screen positions."""
    processed, scale_ratio = take_text_screenshot(region)
    data = ocr_image_to_data(processed, config=config)
    if not data:
        return []

    word_candidates: list[dict] = []
    line_groups: dict[tuple[int, int, int], list[dict]] = {}

    text_entries = data.get("text", [])
    for index, raw_text in enumerate(text_entries):
        text = (raw_text or "").strip()
        if not text:
            continue

        raw_confidence = str(data.get("conf", ["-1"])[index]).strip()
        try:
            confidence = float(raw_confidence)
        except ValueError:
            confidence = -1

        if confidence < min_confidence:
            continue

        left = int(data["left"][index])
        top = int(data["top"][index])
        width = int(data["width"][index])
        height = int(data["height"][index])

        word_candidate = {
            "text": text,
            "confidence": confidence,
            "center": (
                int(region[0] + ((left + (width / 2)) / scale_ratio)),
                int(region[1] + ((top + (height / 2)) / scale_ratio)),
            ),
            "left": int(region[0] + (left / scale_ratio)),
            "top": int(region[1] + (top / scale_ratio)),
            "width": int(width / scale_ratio),
            "height": int(height / scale_ratio),
        }
        word_candidates.append(word_candidate)

        group_key = (
            int(data.get("block_num", [0])[index]),
            int(data.get("par_num", [0])[index]),
            int(data.get("line_num", [0])[index]),
        )
        line_groups.setdefault(group_key, []).append(word_candidate)

    line_candidates: list[dict] = []
    for words in line_groups.values():
        ordered_words = sorted(words, key=lambda word: word["left"])
        left = min(word["left"] for word in ordered_words)
        top = min(word["top"] for word in ordered_words)
        right = max(word["left"] + word["width"] for word in ordered_words)
        bottom = max(word["top"] + word["height"] for word in ordered_words)
        line_candidates.append(
            {
                "text": " ".join(word["text"] for word in ordered_words),
                "confidence": sum(word["confidence"] for word in ordered_words) / len(ordered_words),
                "center": (int((left + right) / 2), int((top + bottom) / 2)),
                "left": left,
                "top": top,
                "width": right - left,
                "height": bottom - top,
            }
        )

    return line_candidates + word_candidates


def find_best_text_candidate_in_region(
    target_text: str,
    region: tuple[int, int, int, int],
    threshold: float,
    configs: list[str] | None = None,
    min_confidence: float = 25,
) -> dict | None:
    """Find the OCR candidate in a region that best matches the target text."""
    best_match = None
    best_score = 0.0
    ocr_configs = configs or ["--psm 6", "--psm 11"]

    for ocr_config in ocr_configs:
        for candidate in extract_text_candidates_from_region(
            region,
            config=ocr_config,
            min_confidence=min_confidence,
        ):
            score = get_visual_text_similarity(candidate["text"], target_text)
            if score > best_score:
                best_score = score
                best_match = {
                    **candidate,
                    "score": score,
                    "target_text": target_text,
                }

    if best_match and best_score >= threshold:
        return best_match
    return None


def extract_numeric_value(text: str) -> int | None:
    """Extract a plausible integer price from OCR text."""
    normalized = (
        (text or "")
        .replace("o", "0")
        .replace("O", "0")
        .replace("l", "1")
        .replace("I", "1")
        .replace(",", "")
        .replace(".", "")
        .replace(" ", "")
    )
    digits = "".join(character for character in normalized if character.isdigit())
    return int(digits) if digits else None


def get_best_item_name_candidate(target_name: str) -> dict | None:
    """Use OCR to find the best visible item name candidate for the target item."""
    item_name_region = SYS_CONFIG["item_name_region"][WINDOW_TYPE]
    region = build_window_region(item_name_region)
    return find_best_text_candidate_in_region(
        target_name,
        region,
        threshold=0.0,
        configs=["--psm 7", "--psm 6", "--psm 11"],
        min_confidence=10,
    )


def get_best_price_candidate() -> dict | None:
    """Use OCR to read the price region and return the most plausible numeric candidate."""
    item_price_region = SYS_CONFIG["item_price_region"][WINDOW_TYPE]
    region = build_window_region(item_price_region)
    best_candidate = None
    best_score = -1.0

    for config in ["--psm 7", "--psm 8", "--psm 10", "--psm 11"]:
        for candidate in extract_text_candidates_from_region(
            region,
            config=config,
            min_confidence=5,
        ):
            value = extract_numeric_value(candidate["text"])
            if value is None:
                continue

            digit_count = len(str(value))
            score = (digit_count * 10) + candidate["confidence"]
            if score > best_score:
                best_score = score
                best_candidate = {
                    **candidate,
                    "value": value,
                    "score": score,
                }

    return best_candidate


def getItemPrice() -> int | None:
    """Read the current item price from the screen."""
    item_price_region = SYS_CONFIG["item_price_region"][WINDOW_TYPE]
    region = build_window_region(item_price_region)

    if AI_MODE_ENABLED:
        best_candidate = get_best_price_candidate()
        if best_candidate:
            logger.info(
                f"AI 視覺辨識價格：{best_candidate['text']}｜"
                f"解析價格：{best_candidate['value']}"
            )
            return best_candidate["value"]
        logger.warning("AI 視覺未能穩定讀到價格，將退回傳統 OCR。")

    screenshot = take_screenshot(region=region)

    price_text = ocr_image_to_string(screenshot, config="--psm 10")

    if price_text:
        logger.info(f"辨識到的價格文字：{price_text}")
        return extract_numeric_value(price_text)
    return None


def getItemName(expected_name: str | None = None) -> str | None:
    """Read the current item name from the screen."""
    item_name_region = SYS_CONFIG["item_name_region"][WINDOW_TYPE]
    region = build_window_region(item_name_region)

    if AI_MODE_ENABLED and expected_name:
        best_candidate = get_best_item_name_candidate(expected_name)
        if best_candidate:
            logger.info(
                f"AI 視覺辨識商品名稱：{best_candidate['text']}｜"
                f"預期商品：{expected_name}｜相似度：{best_candidate['score']:.2%}"
            )
            return best_candidate["text"]
        logger.warning("AI 視覺未能穩定讀到商品名稱，將退回傳統 OCR。")

    screenshot = take_screenshot(region=region)

    name = ocr_image_to_string(screenshot, config="--psm 10")

    if name:
        logger.info(f"辨識到的商品名稱：{name}")
    return name


def normalize_item_name(name: str) -> str:
    """Normalize OCR text before comparing item names."""
    return (
        (name or "")
        .replace("'", "")
        .replace('"', "")
        .replace(" ", "")
        .replace("\n", "")
        .replace("\r", "")
        .strip()
    )


def get_item_similarity(detected_name: str, expected_name: str) -> float:
    """Compare two item names with normalized OCR text."""
    return SequenceMatcher(
        None,
        normalize_item_name(detected_name),
        normalize_item_name(expected_name),
    ).ratio()


def get_ordered_position_keys(preferred_position: str | None) -> list[str]:
    """Return position keys with the preferred slot first and the rest in grid order."""
    ordered_keys = sorted(
        POSITION_MAP.keys(),
        key=lambda key: tuple(int(part) for part in key.split("-")),
    )
    if preferred_position in ordered_keys:
        ordered_keys.remove(preferred_position)
        ordered_keys.insert(0, preferred_position)
    return ordered_keys


def locate_target_item_in_current_category(item_info: dict) -> bool:
    """Select the expected item inside the current category page."""
    target_name = item_info["name"]

    for position_key in get_ordered_position_keys(item_info.get("position")):
        process_pending_control_keys()
        if SHOULD_EXIT or not IS_RUNNING:
            return False

        position = POSITION_MAP[position_key]
        focus_game_window()
        move_to_window_position(position[0], position[1])
        clicked_delay()
        if not controlled_sleep(0.2):
            return False

        detected_name = (getItemName(target_name) or "").strip()
        similarity = get_item_similarity(detected_name, target_name)
        logger.info(
            f"掃描位置 {position_key}：辨識商品：{detected_name}｜"
            f"預期商品：{target_name}｜相似度：{similarity:.2%}"
        )

        if similarity >= ITEM_MATCH_THRESHOLD:
            item_info["position"] = position_key
            logger.info(f"已定位到目標商品 {target_name}，位置 {position_key}。")
            return True

        press_esc_delay()
        logger.info(
            f"商品相似度未達 {ITEM_MATCH_THRESHOLD:.0%}，"
            "將返回左側類別列表重新定位後再試。"
        )
        return False

    logger.warning(f"在目前頁面找不到相似度達 {ITEM_MATCH_THRESHOLD:.0%} 的目標商品：{target_name}")
    return False


def process_pending_control_keys() -> None:
    """Poll emergency control keys so stop/exit works even inside long-running loops."""
    try:
        if keyboard.is_pressed("f10"):
            exit_program()
            time.sleep(0.2)
        elif keyboard.is_pressed("f9"):
            stop_loop()
            time.sleep(0.2)
    except Exception:
        pass


def controlled_sleep(
    duration: float,
    interval: float = 0.05,
    break_on_stop: bool = True,
) -> bool:
    """Sleep in short slices so stop/exit hotkeys can interrupt long waits."""
    end_time = time.time() + max(duration, 0)
    while time.time() < end_time:
        process_pending_control_keys()
        if SHOULD_EXIT:
            return False
        if break_on_stop and not IS_RUNNING:
            return False
        time.sleep(min(interval, end_time - time.time()))
    return True


def clicked_delay(delay: float = 0.1) -> None:
    """Click and wait briefly."""
    require_game_window_ready("滑鼠點擊")
    pyautogui.click()
    controlled_sleep(delay, break_on_stop=False)


def press_esc_delay(delay: float = 0.1) -> None:
    """Press ESC and wait briefly."""
    require_game_window_ready("送出 ESC")
    pyautogui.press("esc")
    controlled_sleep(delay, break_on_stop=False)


def locate_center_via_yolo(
    img_path: str,
    confidence: float,
    min_confidence: float,
    search_region: tuple[int, int, int, int] | None,
) -> pyautogui.Point | None:
    """Locate an object on screen with YOLO using class aliases mapped from the template path."""
    if YOLO_DETECTOR is None:
        if DETECTOR_MODE == "yolo":
            detail = f"：{YOLO_DETECTOR_ERROR}" if YOLO_DETECTOR_ERROR else ""
            raise RuntimeError(f"YOLO 模式未就緒{detail}")
        return None

    target_region = search_region or REGION
    alias_names = get_yolo_class_aliases(img_path)
    if not alias_names:
        if DETECTOR_MODE == "yolo":
            raise RuntimeError(f"YOLO 模式找不到 {img_path} 對應的 class alias。")
        return None

    model_confidence = max(float(YOLO_CONFIG.get("confidence", 0.55)), float(min_confidence))
    if confidence < 0.9:
        model_confidence = min(model_confidence, max(confidence, 0.25))

    frame = capture_region_frame(target_region)
    detection = YOLO_DETECTOR.find_best_detection(
        frame,
        class_names=alias_names,
        confidence=model_confidence,
    )
    if detection is None:
        return None

    screen_x = int(target_region[0] + detection.center[0])
    screen_y = int(target_region[1] + detection.center[1])
    logger.info(
        f"YOLO 已辨識目標：{img_path}｜"
        f"class={detection.label}｜"
        f"信心={detection.confidence:.2%}"
    )
    return pyautogui.Point(screen_x, screen_y)


def locate_center_on_screen(img_path: str, confidence: float = 0.95, min_confidence: float = 0.8) -> pyautogui.Point | None:
    """?交?曄?銝剖???, ??2k銝??芸?其???颲函?銝??交

    Args:
        img_path: ?曄?頝臬?
        confidence (float): ?寥?摨?        min_confidence (float): ?雿?漲

    Returns:
        pyautogui.Point | None: ?曉???葉敹??嚗???one
    """
    require_game_window_ready(f"找圖 {img_path}")
    search_region = REGION
    if DETECTOR_MODE == "yolo":
        center = locate_center_via_yolo(
            img_path,
            confidence=confidence,
            min_confidence=min_confidence,
            search_region=search_region,
        )
        if center is not None:
            return center
        raise ImageNotFoundException(
            f"YOLO 找不到目標：{img_path}｜最低信心門檻：{min_confidence:.2f}"
        )

    if DETECTOR_MODE == "hybrid":
        center = locate_center_via_yolo(
            img_path,
            confidence=confidence,
            min_confidence=min_confidence,
            search_region=search_region,
        )
        if center is not None:
            return center

    original_image = Image.open(img_path)
    warned_region_fallback = False

    while confidence >= min_confidence:
        process_pending_control_keys()
        if SHOULD_EXIT or not IS_RUNNING:
            raise ImageNotFoundException("搜尋已被停止。")
        try:
            locate_kwargs = {"confidence": confidence}
            if search_region is not None:
                locate_kwargs["region"] = search_region
            center = pyautogui.locateCenterOnScreen(original_image, **locate_kwargs)
            if center is not None:
                # logger.info(f"?牢onfidence={confidence:.2f}?嗆?啣?img_path}")
                return center
             
        except pyautogui.ImageNotFoundException:
            pass
        except ValueError as e:
            if search_region is not None:
                if not warned_region_fallback:
                    logger.warning(
                        f"Region search failed for {img_path}; retrying on the full screen. "
                        f"Region={search_region}, error={e}"
                    )
                    warned_region_fallback = True
                search_region = None
                continue
            raise
        confidence -= 0.01

    raise ImageNotFoundException(
        f"?芾?曉?曄? {img_path}嚗歇撠??雿?漲 {min_confidence}"
    )


def find_image_by_scroll(
    img_path: str,
    scroll_direction: int = -100,
    timeout: int = 10,
    confidence: float = 0.95,
    min_confidence: float = 0.8,
) -> pyautogui.Point | None:
    """
    ??皛?交?曄?嚗銝?嗅?霂?雿?漲

    Args:
        img_path (str): ?曄?頝臬?
        scroll_direction (int): 皛?孵???摨佗?甇???皛嚗??啣?銝???        timeout (int): 頞?園嚗?嚗?        confidence (float): ?寥?摨?        min_confidence (float): ?雿?漲
    Returns:
        pyautogui.Point | None: ?曉??葉敹????芣?啣?餈?None
    """
    start_time = time.time()

    while time.time() - start_time < timeout:
        process_pending_control_keys()
        if SHOULD_EXIT or not IS_RUNNING:
            return None
        try:
            center = locate_center_on_screen(img_path, confidence=confidence, min_confidence=min_confidence)
            return center
        except ImageNotFoundException:
            # 撠?皛
            pyautogui.scroll(scroll_direction)
            if not controlled_sleep(0.1):
                return None
    return None


def move_to_click_found_image(
    img_path: str,
    scroll_direction: int = -100,
    timeout: int = 10,
    confidence: float = 0.95,
    min_confidence: float = 0.8,
) -> bool:
    """
    ?交?曄?撟嗥?鳴??曆??唳撠?皛?交

    Args:
        img_path (str): ?曄?頝臬?
        scroll_direction (int): 皛?孵???摨佗?甇???皛嚗??啣?銝???        timeout (int): 頞?園嚗?嚗?        confidence (float): ?寥?摨?        min_confidence (float): ?雿?漲
    Returns:
        bool: ?臬???曉撟嗥?餃??    """
    result = find_image_by_scroll(
        img_path=img_path,
        scroll_direction=scroll_direction,
        timeout=timeout,
        confidence=confidence,
        min_confidence=min_confidence,
    )

    if result:
        center = result
        pyautogui.moveTo(center)
        clicked_delay()
        return True
    return False


def check_img_in_screen(check_img: str, confidence: float = 0.95, min_confidence: float = 0.8) -> bool:
    """Return whether an image can be found on screen."""
    try:
        locate_center_on_screen(check_img, confidence=confidence, min_confidence=min_confidence)
        return True
    except ImageNotFoundException:
        return False


def wait_for_image(
    img_path: str,
    timeout: float = 3.0,
    interval: float = 0.2,
    confidence: float = 0.95,
    min_confidence: float = 0.8,
) -> bool:
    """Wait for an image to appear on the screen."""
    start_time = time.time()
    while time.time() - start_time < timeout:
        process_pending_control_keys()
        if SHOULD_EXIT or not IS_RUNNING:
            return False
        if check_img_in_screen(img_path, confidence=confidence, min_confidence=min_confidence):
            return True
        if not controlled_sleep(interval):
            return False
    return False


def check_window_type() -> str:
    """Detect whether the game is windowed or borderless."""
    try:
        if check_img_in_screen("img/sanjiaozhou.png"):
            return "window"
    except Exception as e:
        logger.warning(f"無法透過參考圖片判斷視窗模式：{e}")
    return "borderless_window"


def click_market_entry() -> bool:
    """Open the market from the top navigation tabs."""
    entry_image_candidates = SYS_CONFIG.get(
        "market_entry_img_candidates",
        [
            "img/jiaoyisuo_garena.png",
            "img/jiaoyisuo_tab.png",
            "img/jiaoyihang.png",
        ],
    )

    for img_path in entry_image_candidates:
        if not os.path.exists(img_path):
            continue
        try:
            move_to_click_img(img_path=img_path, confidence=0.9, min_confidence=0.72)
            logger.info(f"已點擊交易所入口圖片：{img_path}")
            return True
        except ImageNotFoundException:
            continue

    navigation_region = build_window_region(
        get_region_config("top_navigation_region", AI_REGION_DEFAULTS["top_navigation_region"])
    )
    candidate = find_best_text_candidate_in_region(
        "交易所",
        navigation_region,
        threshold=AI_MARKET_TAB_TEXT_THRESHOLD,
        configs=["--psm 6", "--psm 11"],
        min_confidence=15,
    )
    if candidate:
        require_game_window_ready("點擊交易所文字入口")
        pyautogui.moveTo(candidate["center"])
        clicked_delay()
        logger.info(
            f"已透過 OCR 點擊交易所入口：{candidate['text']}｜"
            f"相似度：{candidate['score']:.2%}"
        )
        return True

    screenshot_path = save_debug_screenshot("market_entry_not_found")
    logger.error(
        "找不到上方交易所入口。"
        f"偵錯截圖已儲存到 {screenshot_path}"
    )
    return False


def log_market_entry_confirmed(source: str) -> None:
    logger.info(f"已確認進入交易所｜來源：{source}")


def click_buy_menu_entry() -> bool:
    """Open the buy sub-tab inside the market UI."""
    buy_menu_img = MENU_BUTTON_IMG_PATH_MAPPING["buy_menu"]
    if os.path.exists(buy_menu_img):
        try:
            move_to_click_img(buy_menu_img, min_confidence=0.72)
            logger.info(f"已點擊購買分頁圖片：{buy_menu_img}")
            return True
        except ImageNotFoundException:
            pass

    header_region = build_window_region(
        get_region_config("market_header_region", AI_REGION_DEFAULTS["market_header_region"])
    )
    candidate = find_best_text_candidate_in_region(
        "購買",
        header_region,
        threshold=max(AI_MARKET_TEXT_THRESHOLD, 0.78),
        configs=["--psm 6", "--psm 11"],
        min_confidence=15,
    )
    if candidate:
        require_game_window_ready("點擊購買分頁")
        pyautogui.moveTo(candidate["center"])
        clicked_delay()
        logger.info(
            f"已透過 OCR 點擊購買分頁：{candidate['text']}｜"
            f"相似度：{candidate['score']:.2%}"
        )
        return True

    return False


def move_into_market() -> bool:
    """Open the market UI."""
    market_on_img = MENU_BUTTON_IMG_PATH_MAPPING["market_on"]

    if wait_for_image(market_on_img, timeout=1.0, min_confidence=0.75):
        log_market_entry_confirmed("交易所狀態圖示已存在")
        return True

    if not click_market_entry():
        return False

    if not controlled_sleep(0.6):
        return False

    if wait_for_image(market_on_img, timeout=1.2, min_confidence=0.75):
        log_market_entry_confirmed("已點擊上方交易所導覽列")
        return True

    if is_market_ui_visible_by_ai():
        log_market_entry_confirmed("OCR 交易所介面文字")
        if not click_buy_menu_entry():
            logger.warning("未找到購買分頁圖片或文字，將直接以目前交易所頁面繼續。")
            return True
        if not controlled_sleep(0.5):
            return False
        if wait_for_image(market_on_img, timeout=1.5, min_confidence=0.75) or is_market_ui_visible_by_ai():
            log_market_entry_confirmed("已點擊購買分頁")
            return True

    if not click_buy_menu_entry():
        screenshot_path = save_debug_screenshot("buy_menu_not_found")
        logger.error(
            "進入交易所後，仍找不到購買頁按鈕圖片或購買文字。"
            f"偵錯截圖已儲存到 {screenshot_path}"
        )
        return False

    if not controlled_sleep(0.5):
        return False

    if wait_for_image(market_on_img, timeout=2.0, min_confidence=0.75) or is_market_ui_visible_by_ai():
        log_market_entry_confirmed("已點擊購買分頁")
        return True

    screenshot_path = save_debug_screenshot("market_on_not_found")
    logger.error(
        "已點擊購買頁按鈕，但仍無法確認目前位於交易所頁面。"
        f"偵錯截圖已儲存到 {screenshot_path}"
    )
    return False


def is_market_ui_visible_by_ai() -> bool:
    """Use OCR to determine whether the market UI is currently visible."""
    header_region = build_window_region(
        get_region_config("market_header_region", AI_REGION_DEFAULTS["market_header_region"])
    )
    market_keywords = ["交易所", "購買", "出售"]

    for keyword in market_keywords:
        match = find_best_text_candidate_in_region(
            keyword,
            header_region,
            threshold=AI_MARKET_TEXT_THRESHOLD,
            configs=["--psm 6", "--psm 11"],
            min_confidence=20,
        )
        if match:
            logger.info(
                f"AI 視覺已辨識交易所介面文字：{match['text']}｜"
                f"目標：{keyword}｜相似度：{match['score']:.2%}"
            )
            return True
    return False


def ensure_market_page_ready() -> bool:
    """Make sure the bot is on the market page before selecting a category."""
    market_on_img = MENU_BUTTON_IMG_PATH_MAPPING["market_on"]

    if is_market_ui_visible_by_ai():
        log_market_entry_confirmed("OCR / AI 視覺辨識")
        logger.info("已確認進入交易所，準備尋找左側類別。")
        return True

    if wait_for_image(market_on_img, timeout=1.0, min_confidence=0.75):
        log_market_entry_confirmed("交易所狀態圖示")
        logger.info("已確認進入交易所，準備尋找左側類別。")
        return True

    logger.warning("目前不在交易所頁面，正在重新進入交易所。")
    if not move_into_market():
        return False

    return is_market_ui_visible_by_ai() or wait_for_image(
        market_on_img,
        timeout=1.0,
        min_confidence=0.75,
    )


def move_to_left_menu() -> None:
    """Move the cursor to the left menu area."""
    move_to_window_position(0.1, 0.5)
    controlled_sleep(0.1, break_on_stop=False)


def reset_left_menu_scroll(scroll_step: int = 600, scroll_times: int = 8) -> bool:
    """Scroll the left-side category list back near the top before searching."""
    move_to_left_menu()
    for _ in range(scroll_times):
        process_pending_control_keys()
        if SHOULD_EXIT or not IS_RUNNING:
            return False
        pyautogui.scroll(scroll_step)
        if not controlled_sleep(0.03):
            return False
    return True


def select_category_from_left_list_ai(
    item_type: Literal["key_card", "bullet"],
    type_name: str,
) -> bool:
    """Use OCR to find the target category text in the left-side list."""
    target_label = MAP_NAME_CH.get(type_name, type_name) if item_type == "key_card" else type_name
    category_region = build_window_region(
        get_region_config("left_category_region", AI_REGION_DEFAULTS["left_category_region"])
    )

    if not reset_left_menu_scroll():
        return False

    for _ in range(12):
        process_pending_control_keys()
        if SHOULD_EXIT or not IS_RUNNING:
            return False

        focus_game_window()
        match = find_best_text_candidate_in_region(
            target_label,
            category_region,
            threshold=AI_CATEGORY_TEXT_THRESHOLD,
            configs=["--psm 6", "--psm 11"],
            min_confidence=20,
        )
        if match:
            pyautogui.moveTo(match["center"])
            clicked_delay()
            logger.info(
                f"AI 視覺已定位左側類別：{type_name}｜"
                f"辨識文字：{match['text']}｜相似度：{match['score']:.2%}"
            )
            return True

        move_to_left_menu()
        pyautogui.scroll(-260)
        if not controlled_sleep(0.08):
            return False

    logger.warning(f"AI 視覺在左側列表中找不到類別：{type_name}")
    return False


def select_category_from_left_list(
    item_type: Literal["key_card", "bullet"],
    type_name: str,
) -> bool:
    """Re-select the expected left-side category before scanning items."""
    category_img = f"img/{item_type}/{type_name}.png"

    if AI_MODE_ENABLED and select_category_from_left_list_ai(item_type, type_name):
        return True
    if AI_MODE_ENABLED:
        logger.warning(f"AI 視覺未能定位類別 {type_name}，將退回圖片模板搜尋。")

    if not reset_left_menu_scroll():
        return False

    found = move_to_click_found_image(
        category_img,
        scroll_direction=-200,
        timeout=8,
        min_confidence=0.75,
    )
    if found:
        logger.info(f"已重新定位左側類別：{type_name}")
        return True

    if SHOULD_EXIT or not IS_RUNNING:
        return False

    screenshot_path = save_debug_screenshot(f"{type_name}_category_not_found")
    logger.error(
        f"找不到左側類別圖片：{category_img}。"
        f"偵錯截圖已儲存到 {screenshot_path}"
    )
    return False


def move_to_click_img(img_path: str, confidence: float = 0.95, min_confidence: float = 0.8) -> None:
    """Move to an image and click it."""
    center = locate_center_on_screen(img_path, confidence=confidence, min_confidence=min_confidence)
    pyautogui.moveTo(center)
    clicked_delay()

def ensure_menu_expanded(menu_name: str) -> bool:
    """Ensure the requested left-side menu is visible and clickable."""
    move_to_left_menu()

    if menu_name == "yaoshi":
        scroll_direction = -200
        sub_menu_path = "img/key_card/ling_hao_da_ba.png"
    else:
        scroll_direction = 200
        sub_menu_path = "img/bullet/.50 AE.png"

    menu_img_path = MENU_BUTTON_IMG_PATH_MAPPING[menu_name]

    if check_img_in_screen(sub_menu_path):
        return True

    if not wait_for_image(menu_img_path, timeout=2.0, min_confidence=0.75):
        found = move_to_click_found_image(
            menu_img_path,
            scroll_direction=scroll_direction,
            min_confidence=0.75,
        )
        if not found:
            screenshot_path = save_debug_screenshot(f"{menu_name}_not_found")
            logger.error(
                f"找不到選單圖片 {menu_img_path}。"
                f"偵錯截圖已儲存到 {screenshot_path}"
            )
            return False

    try:
        move_to_click_img(menu_img_path, min_confidence=0.75)
    except ImageNotFoundException:
        screenshot_path = save_debug_screenshot(f"{menu_name}_click_failed")
        logger.error(
            f"雖然已進入 {menu_name} 流程，但點擊 {menu_img_path} 失敗。"
            f"偵錯截圖已儲存到 {screenshot_path}"
        )
        return False

    if not controlled_sleep(0.3):
        return False
    return True



def buy_item(
    item_info: dict,
    item_type: Literal["key_card", "bullet"],
    item_already_selected: bool = False,
) -> bool:
    """Attempt to buy a single configured item."""
    global IS_RUNNING

    buy_button_position = BUY_BUTTON_POSITION[item_type]
    buy_times_limit = item_info.get("buy_times_limit", 2)
    buyed_times = item_info.get("buyed_times", 0)

    process_pending_control_keys()
    if SHOULD_EXIT or not IS_RUNNING:
        return False

    if buyed_times >= buy_times_limit:
        logger.info(f"{item_info['name']} reached its buy limit ({buy_times_limit}).")
        return False

    if not item_already_selected:
        position = POSITION_MAP[item_info.get("position")]
        move_to_window_position(position[0], position[1])
        clicked_delay()
        if not controlled_sleep(0.2):
            return False

    try:
        focus_game_window()
        item_name = (getItemName(item_info.get("name")) or "").strip()
        current_price = getItemPrice()
        if current_price is None:
            logger.warning("無法正確讀取目前商品價格。")
            press_esc_delay()
            return False
    except Exception as e:
        logger.error(f"讀取目前商品資訊失敗：{e}")
        press_esc_delay()
        return False

    ideal_price = item_info.get("ideal_price")
    max_premium_percent = (
        int(SYS_CONFIG.get("max_premium_percent", "10%").replace("%", "")) / 100
    )
    max_price = ideal_price * (1 + max_premium_percent)
    premium = (current_price / ideal_price) - 1  # * 100

    check_item_name = item_info.get("name")
    similarity = get_item_similarity(item_name, check_item_name)

    logger.info(
        f"辨識商品：{item_name}｜預期商品：{check_item_name}｜相似度：{similarity:.2%}"
    )

    if similarity < ITEM_MATCH_THRESHOLD:
        logger.info(
            f"辨識到的商品名稱未達 {ITEM_MATCH_THRESHOLD:.0%} 相似度，"
            "不進行購買，將回到左側類別重新定位。"
        )
        press_esc_delay()
        return False

    logger.info(
        f"理想價格：{ideal_price}｜目前價格：{current_price}｜"
        f"溢價：{premium * 100:.2f}%｜可接受溢價：{max_premium_percent * 100:.2f}%｜"
        f"最高可接受價格：{max_price:.2f}"
    )

    if AI_MODE_ENABLED:
        if current_price < ideal_price or premium < 0 or premium <= max_premium_percent:
            logger.info("AI 輔助判斷：目前價格在可接受範圍內，可嘗試購買。")
        else:
            logger.info("AI 輔助判斷：目前價格超出可接受範圍，不購買。")

    if current_price < ideal_price or premium < 0 or premium <= max_premium_percent:
        one_time_setting = item_info.get("one_time_buy_num", "low")
        buy_num = ONE_TIME_BUY_NUM_MAPPING[item_type][one_time_setting]
        move_to_window_position(
            buy_button_position[WINDOW_TYPE][one_time_setting][0],
            buy_button_position[WINDOW_TYPE][one_time_setting][1],
        )
        clicked_delay()

        move_to_window_position(
            buy_button_position[WINDOW_TYPE]["buy"][0],
            buy_button_position[WINDOW_TYPE]["buy"][1],
        )
        clicked_delay()
        if not controlled_sleep(0.1):
            return False

        if check_img_in_screen(MENU_BUTTON_IMG_PATH_MAPPING["full"], min_confidence=0.75):
            screenshot_path = save_debug_screenshot("inventory_full")
            logger.error(
                "倉庫已滿，停止本輪。"
                f"偵錯截圖已儲存到 {screenshot_path}"
            )
            IS_RUNNING = False
            press_esc_delay()
            return False
        elif check_img_in_screen(MENU_BUTTON_IMG_PATH_MAPPING["buy_failed"]):
            logger.info(">> 購買失敗，這次不計入成功次數。 <<\n")
            press_esc_delay()
            return False
        else:
            logger.info(
                f"[+] 已購買 {item_name}，價格 {current_price}，溢價 {premium * 100:.2f}%"
            )
            item_info["buyed_times"] = item_info.get("buyed_times", 0) + 1
            logger.info(
                f"已購買次數：{item_info.get('buyed_times', 0)}/{buy_times_limit}\n"
            )
            log_to_excel(check_item_name, item_name, buy_num, current_price)
            press_esc_delay()
            return True
    else:
        logger.info(">> 目前價格超出可接受範圍，略過本次購買。 <<\n")
        press_esc_delay()
        return False


def process_category(
    item_info: dict,
    item_type: Literal["key_card", "bullet"],
    menu_name: Literal["yaoshi", "danyao"],
) -> bool:
    """Process all configured items in one category."""
    global IS_RUNNING

    max_time_per = SYS_CONFIG.get("max_time_per", 120)
    if not ensure_menu_expanded(menu_name):
        logger.error(f"無法準備 {menu_name} 選單。")
        return False

    category_name = "鑰匙卡" if item_type == "key_card" else "子彈"

    logger.info(
        f"<--------------------------------{category_name}-------------------------------->"
    )

    for type_name, items in item_info.items():
        if not IS_RUNNING:
            break

        if item_type == "key_card":
            logger.info(f"地圖：{MAP_NAME_CH[type_name]}")
        else:
            logger.info(f"子類別：{type_name}")

        for item in items:
            if not IS_RUNNING:
                break

            if item_type == "key_card":
                logger.info(f"準備購買鑰匙卡：{item['name']}")
            else:
                logger.info(f"準備購買子彈：{item['name']}")

            start_time = time.time()

            while (
                item.get("buyed_times", 0) < item.get("buy_times_limit", 2)
                and IS_RUNNING
                and time.time() - start_time < max_time_per
            ):
                process_pending_control_keys()
                if SHOULD_EXIT or not IS_RUNNING:
                    return True

                if not ensure_market_page_ready():
                    if SHOULD_EXIT or not IS_RUNNING:
                        return True
                    logger.error("無法確認目前位於交易所頁面。")
                    return False

                if not select_category_from_left_list(item_type, type_name):
                    if SHOULD_EXIT or not IS_RUNNING:
                        return True
                    return False

                if not locate_target_item_in_current_category(item):
                    if SHOULD_EXIT or not IS_RUNNING:
                        return True
                    logger.warning(
                        f"商品 {item['name']} 未通過相似度檢查，"
                        "將回到交易所左側類別重新定位後再試一次。"
                    )
                    if not controlled_sleep(0.5):
                        return True
                    continue

                if not buy_item(item, item_type, item_already_selected=True):
                    if SHOULD_EXIT or not IS_RUNNING:
                        return True
                    if not controlled_sleep(0.3):
                        return True
                    continue

            if time.time() - start_time >= max_time_per:
                if item_type == "key_card":
                    logger.warning(f"{item['name']} 在時限內未完成鑰匙卡購買。\n")
                else:
                    logger.warning(f"{item['name']} 在時限內未完成子彈購買。\n")
            else:
                logger.info(
                    f"{item['name']} 本輪完成 {item.get('buyed_times', 0)}/{item.get('buy_times_limit', 2)} 次購買。"
                )

        if item_type == "key_card":
            logger.info(f"已完成地圖 {MAP_NAME_CH[type_name]}。")
        else:
            logger.info(f"已完成子類別 {type_name}。")

        move_to_left_menu()

    move_to_click_found_image(
        MENU_BUTTON_IMG_PATH_MAPPING[menu_name],
        scroll_direction=200,
        min_confidence=0.75
    )

    logger.info(
        f"<--------------------------------完成{category_name}-------------------------------->"
    )

    return True


def buy_key_card(key_cards_to_buy: dict) -> bool:
    """?亙??踹韐凋僭瘚?"""
    return process_category(key_cards_to_buy, "key_card", "yaoshi")


def buy_bullet(bullets_to_buy: dict) -> bool:
    """撘寡韐凋僭瘚?"""
    return process_category(bullets_to_buy, "bullet", "danyao")


def start_loop():
    """Start the buying loop."""
    global IS_RUNNING, IS_PAUSED, SHOULD_EXIT
    if IS_RUNNING and not IS_PAUSED:
        return
    SHOULD_EXIT = False
    IS_RUNNING = True
    IS_PAUSED = False
    focus_game_window()
    print("已開始執行。")


def stop_loop():
    """?迫敺芰"""
    global IS_RUNNING, IS_PAUSED
    if not IS_RUNNING:
        return
    IS_RUNNING = False
    IS_PAUSED = False
    print("已停止本輪執行。")


def exit_program():
    """Request the program to exit cleanly."""
    global IS_RUNNING, IS_PAUSED, SHOULD_EXIT
    if SHOULD_EXIT:
        return
    IS_RUNNING = False
    IS_PAUSED = False
    SHOULD_EXIT = True
    print("已收到退出指令，程式將結束。")


def register_hotkeys(suppress: bool = True):
    # 雿輻 suppress=True ?遣?典??剝
    keyboard.add_hotkey("f8", start_loop, suppress=suppress)
    keyboard.add_hotkey("f9", stop_loop, suppress=suppress)
    keyboard.add_hotkey("f10", exit_program, suppress=suppress)


def collect_items_to_buy() -> tuple[dict, dict]:
    """Collect enabled key cards and bullets from the config."""
    key_cards_config = ITEM_CONFIG.get("key_cards", {})
    bullets_config = ITEM_CONFIG.get("bullets", {})

    key_cards_to_buy = key_cards_config.copy()
    for cards in key_cards_to_buy.values():
        for i in range(len(cards) - 1, -1, -1):
            if cards[i].get("want_to_buy", "false").lower() != "true":
                del cards[i]

    key_cards_to_buy = {k: v for k, v in key_cards_to_buy.items() if v}

    bullets_to_buy = bullets_config.copy()
    for bullets in bullets_to_buy.values():
        for i in range(len(bullets) - 1, -1, -1):
            if bullets[i].get("want_to_buy", "false").lower() != "true":
                del bullets[i]

    bullets_to_buy = {k: v for k, v in bullets_to_buy.items() if v}

    if key_cards_to_buy or bullets_to_buy:
        logger.info("目前設定要購買的品項：")

        if key_cards_to_buy:
            logger.info("--------------鑰匙卡------------------")
            for map_name, cards in key_cards_to_buy.items():
                logger.info(f"-----地圖：{MAP_NAME_CH[map_name]}-----")
                for card in cards:
                    one_time_setting = card.get("one_time_buy_num", "low")
                    buy_num = ONE_TIME_BUY_NUM_MAPPING["key_card"][one_time_setting]
                    logger.info(
                        f"     {card['name']} * {int(card['buy_times_limit']) * buy_num}"
                    )
            logger.info("")

        if bullets_to_buy:
            logger.info("--------------子彈------------------")
            for type, bullets in bullets_to_buy.items():
                logger.info(f"-----子彈類型：{type}-----")
                for bullet in bullets:
                    one_time_setting = bullet.get("one_time_buy_num", "low")
                    buy_num = ONE_TIME_BUY_NUM_MAPPING["bullet"][one_time_setting]
                    logger.info(
                        f"     {bullet['name']} * {int(bullet['buy_times_limit']) * buy_num}"
                    )
            logger.info("")

    return key_cards_to_buy, bullets_to_buy


def main():
    global IS_RUNNING, IS_PAUSED, WINDOW_TYPE, SHOULD_EXIT

    WINDOW_TYPE = check_window_type()

    if not ITEM_CONFIG or not SYS_CONFIG:
        logger.info("設定檔不存在或內容為空。")
        return

    key_cards_to_buy, bullets_to_buy = collect_items_to_buy()

    if not key_cards_to_buy and not bullets_to_buy:
        logger.info("目前沒有啟用任何購買品項。")
        return

    logger.info("程式初始化完成。")
    if AI_MODE_ENABLED:
        logger.info("目前模式：AI 輔助模式（實驗）。")
        logger.info("AI 開關已啟用，但目前辨識流程仍以既有 OCR 與圖像規則為主。")
    else:
        logger.info("目前模式：經典模式。")
    logger.info(f"目前影像偵測後端：{DETECTOR_MODE}。")
    if YOLO_DETECTOR is not None:
        logger.info(f"YOLO 模型路徑：{YOLO_DETECTOR.model_path}")
    elif DETECTOR_MODE in {"yolo", "hybrid"} and YOLO_DETECTOR_ERROR:
        logger.warning(f"YOLO 偵測目前未就緒：{YOLO_DETECTOR_ERROR}")

    register_hotkeys()
    logger.info("核心已就緒。")
    if AUTO_START_ON_LAUNCH:
        logger.info("收到自動開始指令。")
        start_loop()

    while not SHOULD_EXIT:
        if IS_RUNNING and not IS_PAUSED:
            focus_game_window()
            if not move_into_market():
                if SHOULD_EXIT or not IS_RUNNING:
                    continue
                logger.error(f"無法開啟交易介面，{RETRY_DELAY_SECONDS:.0f} 秒後重試。")
                controlled_sleep(RETRY_DELAY_SECONDS)
                continue

            if key_cards_to_buy:
                if not buy_key_card(key_cards_to_buy):
                    if SHOULD_EXIT or not IS_RUNNING:
                        continue
                    logger.error(f"處理鑰匙卡時失敗，{RETRY_DELAY_SECONDS:.0f} 秒後重試。")
                    controlled_sleep(RETRY_DELAY_SECONDS)
                    continue

            if bullets_to_buy:
                if not buy_bullet(bullets_to_buy):
                    if SHOULD_EXIT or not IS_RUNNING:
                        continue
                    logger.error(f"處理子彈時失敗，{RETRY_DELAY_SECONDS:.0f} 秒後重試。")
                    controlled_sleep(RETRY_DELAY_SECONDS)
                    continue

            key_cards_finished = (
                all(
                    card.get("buyed_times", 0) >= card.get("buy_times_limit", 2)
                    for cards in key_cards_to_buy.values()
                    for card in cards
                )
                if key_cards_to_buy
                else True
            )
            bullets_finished = (
                all(
                    bullet.get("buyed_times", 0) >= bullet.get("buy_times_limit", 2)
                    for bullets in bullets_to_buy.values()
                    for bullet in bullets
                )
                if bullets_to_buy
                else True
            )

            if key_cards_finished and bullets_finished:
                logger.info("所有設定的品項都已達購買上限，停止本輪。")
                IS_RUNNING = False

        elif IS_PAUSED:
            print("目前已停止，等待重新開始...")
            controlled_sleep(1, break_on_stop=False)
        else:
            controlled_sleep(0.1, break_on_stop=False)

    logger.info("程式已退出。")


if __name__ == "__main__":
    main()

