from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import keyboard


def get_runtime_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = get_runtime_dir()
CONFIG_PATH = BASE_DIR / "config" / "sys_info.json"
BUY_ITEMS_CONFIG_PATH = BASE_DIR / "config" / "buy_items_info.json"
CORE_ENTRY_PATH = BASE_DIR / "core_entry.py"
CORE_EXE_PATH = BASE_DIR / "DeltaForceMarketBotCore.exe"
LOG_DIR = BASE_DIR / "log"
VENV_PYTHON = BASE_DIR / ".venv" / "Scripts" / "python.exe"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_running_as_admin() -> bool:
    if os.name != "nt":
        return True

    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ensure_running_as_admin() -> None:
    if is_running_as_admin():
        return

    if os.name != "nt":
        raise PermissionError("此程式需要以系統管理員身分執行。")

    import ctypes

    if getattr(sys, "frozen", False):
        executable = str(Path(sys.executable).resolve())
        arguments = subprocess.list2cmdline(sys.argv[1:])
    else:
        python_executable = str(VENV_PYTHON if VENV_PYTHON.exists() else Path(sys.executable).resolve())
        executable = python_executable
        arguments = subprocess.list2cmdline([str(Path(__file__).resolve()), *sys.argv[1:]])

    result = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        executable,
        arguments,
        str(BASE_DIR),
        1,
    )
    if result <= 32:
        raise PermissionError("未取得系統管理員權限，程式無法啟動。")
    raise SystemExit(0)


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as file:
        return json.load(file)


def save_json(path: Path, data: dict) -> None:
    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=4)


def detect_level(line: str) -> str:
    upper_line = line.upper()
    if "[ERROR]" in upper_line or " - ERROR - " in upper_line or "TRACEBACK" in upper_line:
        return "error"
    if " - WARNING - " in upper_line:
        return "warning"
    if " - INFO - " in upper_line:
        return "info"
    return "system"


def parse_positive_int(raw_value: str, field_name: str, allow_empty: bool = False) -> int | None:
    text = raw_value.strip()
    if not text:
        if allow_empty:
            return None
        raise ValueError(f"{field_name} 不能留空。")

    value = int(text)
    if value < 0:
        raise ValueError(f"{field_name} 不能小於 0。")
    return value


class BotLauncherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Delta Force Market Bot 控制台")
        self.root.geometry("1380x860")
        self.root.minsize(1180, 760)

        self.process: subprocess.Popen[str] | None = None
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.reader_threads: list[threading.Thread] = []
        self.error_dialog_keys: set[str] = set()

        self.buy_items_config: dict = {}
        self.bullet_items: list[dict] = []
        self.selected_bullet_index: int | None = None
        self.core_ready = False
        self.pending_hotkey: tuple[str, str] | None = None
        self.auto_start_requested = False

        self.process_status_var = tk.StringVar(value="未啟動")
        self.run_status_var = tk.StringVar(value="待命")
        self.mode_status_var = tk.StringVar(value="經典模式")
        self.last_error_var = tk.StringVar(value="目前沒有錯誤")
        self.ai_mode_var = tk.BooleanVar(value=self.load_ai_mode())
        self.enable_buy_var = tk.BooleanVar(value=True)

        self.bullet_category_var = tk.StringVar()
        self.bullet_name_var = tk.StringVar()
        self.buy_price_var = tk.StringVar()
        self.sell_price_var = tk.StringVar()
        self.position_var = tk.StringVar(value="1-1")
        self.one_time_buy_var = tk.StringVar(value="high")
        self.buy_times_limit_var = tk.StringVar(value="1")

        self.build_ui()
        self.load_bullet_config()
        self.refresh_mode_status()
        self.append_system_log("GUI 已就緒。")
        self.root.after(120, self.poll_log_queue)
        self.root.after(600, self.poll_process_state)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        main_frame = ttk.Frame(self.root, padding=12)
        main_frame.pack(fill="both", expand=True)

        title_label = ttk.Label(
            main_frame,
            text="Delta Force Market Bot 控制台",
            font=("Microsoft JhengHei UI", 18, "bold"),
        )
        title_label.pack(anchor="w")

        subtitle_label = ttk.Label(
            main_frame,
            text="直接啟動 Bot、查看錯誤日誌、切換 AI 模式，並在這裡編輯子彈買賣設定。",
        )
        subtitle_label.pack(anchor="w", pady=(4, 12))

        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill="x")

        ttk.Checkbutton(
            control_frame,
            text="AI 模式（實驗）",
            variable=self.ai_mode_var,
            command=self.toggle_ai_mode,
        ).grid(row=0, column=0, padx=(0, 12), pady=4, sticky="w")

        ttk.Button(control_frame, text="開始執行", command=self.request_start).grid(
            row=0, column=1, padx=4, pady=4, sticky="ew"
        )
        ttk.Button(control_frame, text="停止本輪", command=self.send_stop).grid(
            row=0, column=2, padx=4, pady=4, sticky="ew"
        )
        ttk.Button(control_frame, text="完整退出", command=self.send_exit).grid(
            row=0, column=3, padx=4, pady=4, sticky="ew"
        )
        ttk.Button(control_frame, text="重啟套用設定", command=self.restart_process).grid(
            row=0, column=4, padx=4, pady=4, sticky="ew"
        )

        for column in range(1, 5):
            control_frame.columnconfigure(column, weight=1)

        hint_label = ttk.Label(
            main_frame,
            text="提示：按「開始執行」會自動啟動核心並開始流程；修改設定後請按「重啟套用設定」。",
            foreground="#6a5d00",
        )
        hint_label.pack(anchor="w", pady=(8, 10))

        status_frame = ttk.LabelFrame(main_frame, text="目前狀態", padding=10)
        status_frame.pack(fill="x")
        status_frame.columnconfigure(1, weight=1)

        self.add_status_row(status_frame, 0, "核心狀態", self.process_status_var)
        self.add_status_row(status_frame, 1, "執行狀態", self.run_status_var)
        self.add_status_row(status_frame, 2, "模式", self.mode_status_var)
        self.add_status_row(status_frame, 3, "最後錯誤", self.last_error_var)

        content_pane = ttk.PanedWindow(main_frame, orient="horizontal")
        content_pane.pack(fill="both", expand=True, pady=(12, 0))

        editor_frame = ttk.LabelFrame(content_pane, text="子彈設定", padding=10)
        log_frame = ttk.LabelFrame(content_pane, text="執行日誌", padding=10)
        content_pane.add(editor_frame, weight=1)
        content_pane.add(log_frame, weight=2)

        self.build_bullet_editor(editor_frame)
        self.build_log_panel(log_frame)

    def build_bullet_editor(self, parent: ttk.Widget) -> None:
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill="x")

        ttk.Button(toolbar, text="新增項目", command=self.add_bullet_item).pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text="更新選取", command=self.update_selected_bullet).pack(side="left", padx=6)
        ttk.Button(toolbar, text="刪除選取", command=self.delete_selected_bullet).pack(side="left", padx=6)
        ttk.Button(toolbar, text="清空表單", command=self.reset_bullet_form).pack(side="left", padx=6)
        ttk.Button(toolbar, text="重新載入設定", command=self.reload_bullet_config).pack(side="left", padx=6)

        tree_frame = ttk.Frame(parent)
        tree_frame.pack(fill="both", expand=True, pady=(10, 10))

        columns = ("category", "name", "buy_price", "sell_price", "enabled")
        self.bullet_tree = ttk.Treeview(
            tree_frame,
            columns=columns,
            show="headings",
            height=12,
        )
        self.bullet_tree.heading("category", text="類別")
        self.bullet_tree.heading("name", text="子彈名稱")
        self.bullet_tree.heading("buy_price", text="期望買價")
        self.bullet_tree.heading("sell_price", text="期望賣價")
        self.bullet_tree.heading("enabled", text="啟用購買")

        self.bullet_tree.column("category", width=120, anchor="w")
        self.bullet_tree.column("name", width=210, anchor="w")
        self.bullet_tree.column("buy_price", width=90, anchor="center")
        self.bullet_tree.column("sell_price", width=90, anchor="center")
        self.bullet_tree.column("enabled", width=90, anchor="center")
        self.bullet_tree.pack(side="left", fill="both", expand=True)
        self.bullet_tree.bind("<<TreeviewSelect>>", self.on_bullet_tree_select)

        tree_scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.bullet_tree.yview)
        tree_scrollbar.pack(side="right", fill="y")
        self.bullet_tree.configure(yscrollcommand=tree_scrollbar.set)

        form_frame = ttk.LabelFrame(parent, text="編輯欄位", padding=10)
        form_frame.pack(fill="x")
        form_frame.columnconfigure(1, weight=1)
        form_frame.columnconfigure(3, weight=1)

        self.add_form_row(form_frame, 0, "類別", self.bullet_category_var)
        self.add_form_row(form_frame, 0, "子彈名稱", self.bullet_name_var, column_offset=2)
        self.add_form_row(form_frame, 1, "期望買價", self.buy_price_var)
        self.add_form_row(form_frame, 1, "期望賣價", self.sell_price_var, column_offset=2)
        self.add_form_row(form_frame, 2, "預設位置", self.position_var)
        self.add_form_row(form_frame, 2, "單次購買量", self.one_time_buy_var, column_offset=2)
        self.add_form_row(form_frame, 3, "購買次數上限", self.buy_times_limit_var)

        ttk.Checkbutton(
            form_frame,
            text="啟用購買",
            variable=self.enable_buy_var,
        ).grid(row=3, column=2, columnspan=2, sticky="w", pady=6)

        note_label = ttk.Label(
            parent,
            text="說明：期望賣價目前先存進設定檔，後續可接到賣出策略。修改後若核心已在執行，請按「重啟套用設定」套用。",
            foreground="#666666",
        )
        note_label.pack(anchor="w", pady=(8, 0))

    def build_log_panel(self, parent: ttk.Widget) -> None:
        self.log_text = ScrolledText(
            parent,
            wrap="word",
            font=("Consolas", 10),
            background="#111827",
            foreground="#e5e7eb",
            insertbackground="#e5e7eb",
            relief="flat",
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_configure("info", foreground="#c7d2fe")
        self.log_text.tag_configure("warning", foreground="#facc15")
        self.log_text.tag_configure("error", foreground="#f87171")
        self.log_text.tag_configure("system", foreground="#93c5fd")
        self.log_text.tag_configure("title", foreground="#f9fafb", font=("Consolas", 10, "bold"))
        self.log_text.insert("end", "歡迎使用 Delta Force Market Bot 控制台。\n", "title")
        self.log_text.configure(state="disabled")

    def add_status_row(
        self,
        parent: ttk.Widget,
        row: int,
        label_text: str,
        variable: tk.StringVar,
    ) -> None:
        ttk.Label(parent, text=f"{label_text}：").grid(row=row, column=0, sticky="nw", padx=(0, 8), pady=3)
        ttk.Label(parent, textvariable=variable).grid(row=row, column=1, sticky="nw", pady=3)

    def add_form_row(
        self,
        parent: ttk.Widget,
        row: int,
        label_text: str,
        variable: tk.StringVar,
        column_offset: int = 0,
    ) -> None:
        ttk.Label(parent, text=f"{label_text}：").grid(
            row=row,
            column=column_offset,
            sticky="w",
            padx=(0, 8),
            pady=6,
        )
        ttk.Entry(parent, textvariable=variable).grid(
            row=row,
            column=column_offset + 1,
            sticky="ew",
            pady=6,
        )

    def append_system_log(self, message: str) -> None:
        self.append_log_line(f"[SYSTEM] {message}", "system")

    def append_log_line(self, line: str, level: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{line}\n", level)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def show_error_dialog_once(self, key: str, title: str, message: str) -> None:
        if key in self.error_dialog_keys:
            return
        self.error_dialog_keys.add(key)
        self.root.after(0, lambda: messagebox.showerror(title, message))

    def load_ai_mode(self) -> bool:
        try:
            config = load_json(CONFIG_PATH)
        except Exception as error:
            self.last_error_var.set(f"讀取設定失敗：{error}")
            return False
        return bool(config.get("ai_mode_enabled", False))

    def save_ai_mode(self, value: bool) -> None:
        config = load_json(CONFIG_PATH)
        config["ai_mode_enabled"] = bool(value)
        save_json(CONFIG_PATH, config)

    def toggle_ai_mode(self) -> None:
        try:
            self.save_ai_mode(self.ai_mode_var.get())
        except Exception as error:
            self.last_error_var.set(f"儲存 AI 模式失敗：{error}")
            messagebox.showerror("儲存失敗", f"無法更新 AI 模式設定：\n{error}")
            return

        self.refresh_mode_status()
        mode_text = "AI 模式（實驗）" if self.ai_mode_var.get() else "經典模式"
        self.append_system_log(f"已切換為 {mode_text}。請按「重啟套用設定」後套用。")

    def refresh_mode_status(self) -> None:
        self.mode_status_var.set("AI 模式（實驗）" if self.ai_mode_var.get() else "經典模式")

    def load_bullet_config(self) -> None:
        self.buy_items_config = load_json(BUY_ITEMS_CONFIG_PATH)
        self.bullet_items = []

        bullets_config = self.buy_items_config.get("bullets", {})
        for category, items in bullets_config.items():
            for item in items:
                entry = dict(item)
                entry["_category"] = category
                entry.setdefault("expected_sell_price", "")
                self.bullet_items.append(entry)

        self.refresh_bullet_tree()
        self.refresh_category_suggestions()
        self.reset_bullet_form(clear_selection=True, log_message=False)

    def reload_bullet_config(self) -> None:
        try:
            self.load_bullet_config()
        except Exception as error:
            self.last_error_var.set(f"重新載入設定失敗：{error}")
            messagebox.showerror("載入失敗", f"無法重新載入 buy_items_info.json：\n{error}")
            return
        self.append_system_log("已重新載入子彈設定。")

    def refresh_category_suggestions(self) -> None:
        categories = sorted({item["_category"] for item in self.bullet_items if item.get("_category")})
        if categories and not self.bullet_category_var.get():
            self.bullet_category_var.set(categories[0])

    def refresh_bullet_tree(self) -> None:
        for item_id in self.bullet_tree.get_children():
            self.bullet_tree.delete(item_id)

        for index, item in enumerate(self.bullet_items):
            enabled = "是" if str(item.get("want_to_buy", "false")).lower() == "true" else "否"
            sell_price = item.get("expected_sell_price", "")
            self.bullet_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    item.get("_category", ""),
                    item.get("name", ""),
                    item.get("ideal_price", ""),
                    sell_price,
                    enabled,
                ),
            )

    def on_bullet_tree_select(self, _event=None) -> None:
        selection = self.bullet_tree.selection()
        if not selection:
            self.selected_bullet_index = None
            return

        index = int(selection[0])
        self.selected_bullet_index = index
        item = self.bullet_items[index]
        self.bullet_category_var.set(item.get("_category", ""))
        self.bullet_name_var.set(item.get("name", ""))
        self.buy_price_var.set(str(item.get("ideal_price", "")))
        self.sell_price_var.set(str(item.get("expected_sell_price", "")))
        self.position_var.set(str(item.get("position", "1-1")))
        self.one_time_buy_var.set(str(item.get("one_time_buy_num", "high")))
        self.buy_times_limit_var.set(str(item.get("buy_times_limit", 1)))
        self.enable_buy_var.set(str(item.get("want_to_buy", "false")).lower() == "true")

    def reset_bullet_form(self, clear_selection: bool = True, log_message: bool = True) -> None:
        self.bullet_category_var.set("")
        self.bullet_name_var.set("")
        self.buy_price_var.set("")
        self.sell_price_var.set("")
        self.position_var.set("1-1")
        self.one_time_buy_var.set("high")
        self.buy_times_limit_var.set("1")
        self.enable_buy_var.set(True)

        if clear_selection:
            self.selected_bullet_index = None
            for item_id in self.bullet_tree.selection():
                self.bullet_tree.selection_remove(item_id)

        if log_message:
            self.append_system_log("已清空子彈編輯表單。")

    def build_bullet_payload(self, existing: dict | None = None) -> dict:
        category = self.bullet_category_var.get().strip()
        name = self.bullet_name_var.get().strip()
        if not category:
            raise ValueError("類別不能留空。")
        if not name:
            raise ValueError("子彈名稱不能留空。")

        buy_price = parse_positive_int(self.buy_price_var.get(), "期望買價")
        sell_price = parse_positive_int(self.sell_price_var.get(), "期望賣價", allow_empty=True)
        buy_times_limit = parse_positive_int(self.buy_times_limit_var.get(), "購買次數上限")
        position = self.position_var.get().strip() or "1-1"
        one_time_buy_num = self.one_time_buy_var.get().strip() or "high"

        payload = dict(existing or {})
        payload["_category"] = category
        payload["name"] = name
        payload["ideal_price"] = buy_price
        payload["expected_sell_price"] = sell_price if sell_price is not None else ""
        payload["position"] = position
        payload["one_time_buy_num"] = one_time_buy_num
        payload["buy_times_limit"] = buy_times_limit
        payload["want_to_buy"] = "true" if self.enable_buy_var.get() else "false"
        payload.setdefault("buyed_times", 0)
        return payload

    def persist_bullet_config(self) -> None:
        bullets_grouped: dict[str, list[dict]] = {}

        for item in self.bullet_items:
            category = item.get("_category", "").strip()
            if not category:
                continue

            payload = dict(item)
            payload.pop("_category", None)
            bullets_grouped.setdefault(category, []).append(payload)

        self.buy_items_config["bullets"] = bullets_grouped
        save_json(BUY_ITEMS_CONFIG_PATH, self.buy_items_config)

    def add_bullet_item(self) -> None:
        try:
            payload = self.build_bullet_payload()
        except Exception as error:
            self.last_error_var.set(str(error))
            messagebox.showerror("欄位錯誤", str(error))
            return

        self.bullet_items.append(payload)
        self.persist_bullet_config()
        self.refresh_bullet_tree()
        self.refresh_category_suggestions()
        self.append_system_log(f"已新增子彈設定：{payload['name']}（{payload['_category']}）。")

    def update_selected_bullet(self) -> None:
        if self.selected_bullet_index is None:
            messagebox.showwarning("未選取項目", "請先在上方列表選一筆子彈設定。")
            return

        self.core_ready = False
        try:
            updated_item = self.build_bullet_payload(self.bullet_items[self.selected_bullet_index])
        except Exception as error:
            self.last_error_var.set(str(error))
            messagebox.showerror("欄位錯誤", str(error))
            return

        self.bullet_items[self.selected_bullet_index] = updated_item
        self.persist_bullet_config()
        self.refresh_bullet_tree()
        self.bullet_tree.selection_set(str(self.selected_bullet_index))
        self.append_system_log(f"已更新子彈設定：{updated_item['name']}。")

    def delete_selected_bullet(self) -> None:
        if self.selected_bullet_index is None:
            messagebox.showwarning("未選取項目", "請先在上方列表選一筆子彈設定。")
            return

        item = self.bullet_items[self.selected_bullet_index]
        should_delete = messagebox.askyesno(
            "刪除子彈設定",
            f"確定要刪除 {item.get('name', '')}（{item.get('_category', '')}）嗎？",
        )
        if not should_delete:
            return

        deleted_name = item.get("name", "")
        del self.bullet_items[self.selected_bullet_index]
        self.persist_bullet_config()
        self.refresh_bullet_tree()
        self.reset_bullet_form(clear_selection=True, log_message=False)
        self.append_system_log(f"已刪除子彈設定：{deleted_name}。")

    def queue_stream(self, stream, stream_name: str) -> None:
        try:
            for line in iter(stream.readline, ""):
                if not line:
                    break
                self.log_queue.put((stream_name, line.rstrip()))
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def resolve_core_command(self) -> list[str]:
        if getattr(sys, "frozen", False):
            if CORE_EXE_PATH.exists():
                return [str(CORE_EXE_PATH)]
            raise FileNotFoundError(
                f"找不到 {CORE_EXE_PATH.name}，請確認 GUI exe 與核心 exe 在同一個資料夾。"
            )

        if VENV_PYTHON.exists() and CORE_ENTRY_PATH.exists():
            return [str(VENV_PYTHON), "-u", str(CORE_ENTRY_PATH)]

        raise FileNotFoundError("找不到可用的 Bot 核心啟動方式，請先完成 .venv 安裝。")

    def is_process_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start_process(self) -> None:
        if self.is_process_running():
            self.append_system_log("核心已在執行中。")
            return

        try:
            self.save_ai_mode(self.ai_mode_var.get())
            command = self.resolve_core_command()
        except Exception as error:
            self.last_error_var.set(str(error))
            messagebox.showerror("無法啟動", str(error))
            return

        self.error_dialog_keys.discard("missing_game")

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["DFMB_AI_MODE"] = "1" if self.ai_mode_var.get() else "0"
        env["DFMB_AUTO_START"] = "1" if self.auto_start_requested else "0"
        env["DFMB_BASE_DIR"] = str(BASE_DIR)

        try:
            self.process = subprocess.Popen(
                command,
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
                env=env,
            )
        except Exception as error:
            self.last_error_var.set(f"啟動失敗：{error}")
            messagebox.showerror("無法啟動", f"啟動 Bot 核心失敗：\n{error}")
            return

        self.process_status_var.set("已啟動")
        self.run_status_var.set("待命")
        self.last_error_var.set("目前沒有錯誤")
        self.refresh_mode_status()
        self.append_system_log("Bot 核心已啟動。")

        self.root.after(250, self.minimize_for_run)
        self.auto_start_requested = False
        self.reader_threads = []
        assert self.process.stdout is not None
        assert self.process.stderr is not None

        for stream_name, stream in (("stdout", self.process.stdout), ("stderr", self.process.stderr)):
            thread = threading.Thread(
                target=self.queue_stream,
                args=(stream, stream_name),
                daemon=True,
            )
            thread.start()
            self.reader_threads.append(thread)

    def restart_process(self) -> None:
        self.append_system_log("正在重啟 Bot 核心。")
        self.force_stop_process()
        self.root.after(250, self.start_process)

    def request_start(self) -> None:
        if not self.is_process_running():
            self.auto_start_requested = True
            self.start_process()
            if self.is_process_running():
                self.run_status_var.set("準備中")
            return

        self.send_hotkey("f8", "開始")
        self.run_status_var.set("執行中")

    def minimize_for_run(self) -> None:
        try:
            self.root.iconify()
        except Exception:
            pass

    def restore_from_run(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
        except Exception:
            pass

    def dispatch_hotkey(self, hotkey: str, action_name: str) -> bool:
        try:
            keyboard.press_and_release(hotkey)
        except Exception as error:
            self.last_error_var.set(f"送出 {hotkey} 指令失敗：{error}")
            messagebox.showerror("控制失敗", f"無法送出 {hotkey} 指令：\n{error}")
            return False

        self.append_system_log(f"已送出 {action_name} 指令。")
        return True

    def flush_pending_hotkey(self) -> None:
        if not self.pending_hotkey or not self.is_process_running() or not self.core_ready:
            return

        hotkey, action_name = self.pending_hotkey
        self.pending_hotkey = None
        if self.dispatch_hotkey(hotkey, action_name):
            if hotkey == "f8":
                self.run_status_var.set("執行中")
            elif hotkey == "f9":
                self.run_status_var.set("待命")
            elif hotkey == "f10":
                self.run_status_var.set("退出中")

    def send_hotkey(self, hotkey: str, action_name: str) -> None:
        if not self.is_process_running():
            self.start_process()
            if not self.is_process_running():
                return

        try:
            keyboard.press_and_release(hotkey)
        except Exception as error:
            self.last_error_var.set(f"送出 {hotkey} 失敗：{error}")
            messagebox.showerror("控制失敗", f"無法送出 {hotkey}：\n{error}")
            return

        self.append_system_log(f"已送出 {action_name} 指令。")

    def send_start(self) -> None:
        self.send_hotkey("f8", "開始")
        self.run_status_var.set("執行中")

    def send_stop(self) -> None:
        self.send_hotkey("f9", "停止本輪")
        self.run_status_var.set("停止中")

    def send_exit(self) -> None:
        if not self.is_process_running():
            self.append_system_log("核心目前未執行。")
            return
        self.send_hotkey("f10", "完整退出")
        self.run_status_var.set("退出中")
        self.root.after(1800, self.ensure_process_closed)

    def ensure_process_closed(self) -> None:
        if self.is_process_running():
            self.force_stop_process()

    def force_stop_process(self) -> None:
        if not self.process:
            return

        if self.process.poll() is None:
            try:
                self.process.terminate()
            except Exception:
                pass

        self.core_ready = False
        self.process = None
        self.restore_from_run()
        self.process_status_var.set("未啟動")
        self.run_status_var.set("待命")
        self.append_system_log("Bot 核心已停止。")

    def poll_log_queue(self) -> None:
        while True:
            try:
                stream_name, line = self.log_queue.get_nowait()
            except queue.Empty:
                break

            if not line:
                continue

            level = detect_level(line)
            self.append_log_line(line, level)
            self.update_status_from_log(line, level, stream_name)

        self.root.after(120, self.poll_log_queue)

    def update_status_from_log(self, line: str, level: str, stream_name: str) -> None:
        if "找不到遊戲視窗" in line:
            self.process_status_var.set("找不到遊戲")
            self.run_status_var.set("未啟動")
            self.last_error_var.set("找不到 Garena Delta Force 視窗，請先開啟遊戲。")
            self.show_error_dialog_once(
                "missing_game",
                "找不到遊戲",
                "找不到 Garena Delta Force 視窗。\n請先開啟遊戲，再從控制台啟動核心。",
            )
            return

        if "程式初始化完成" in line or "核心已就緒" in line:
            self.core_ready = True

        if level == "error":
            self.last_error_var.set(line)
            self.run_status_var.set("錯誤")
        elif "按 F8 開始" in line:
            self.run_status_var.set("待命")
        elif "已開始執行" in line or "Loop started" in line:
            self.run_status_var.set("執行中")
        elif "已停止本輪執行" in line or "Loop stopped" in line:
            self.run_status_var.set("待命")
        elif "程式已退出" in line:
            self.run_status_var.set("已退出")

        if "目前模式：AI 輔助模式" in line:
            self.mode_status_var.set("AI 模式（實驗）")
        elif "目前模式：經典模式" in line:
            self.mode_status_var.set("經典模式")

        if stream_name == "stderr" and level != "error":
            self.last_error_var.set(line)

    def poll_process_state(self) -> None:
        if self.process and self.process.poll() is not None:
            exit_code = self.process.poll()
            self.core_ready = False
            self.process = None
            self.restore_from_run()
            self.process_status_var.set(f"已結束（代碼 {exit_code}）")
            if exit_code == 0:
                self.run_status_var.set("已退出")
            elif self.run_status_var.get() != "錯誤":
                self.run_status_var.set("異常結束")
            self.append_system_log(f"Bot 核心已結束，代碼 {exit_code}。")

        self.root.after(600, self.poll_process_state)

    def open_log_folder(self) -> None:
        LOG_DIR.mkdir(exist_ok=True)
        os.startfile(str(LOG_DIR))

    def open_config_folder(self) -> None:
        os.startfile(str(CONFIG_PATH.parent))

    def on_close(self) -> None:
        if self.is_process_running():
            should_close = messagebox.askyesno(
                "關閉控制台",
                "Bot 核心仍在執行中，要先送出退出指令並關閉控制台嗎？",
            )
            if not should_close:
                return
            self.send_exit()
            self.root.after(1200, self.finish_close)
            return

        self.root.destroy()

    def finish_close(self) -> None:
        self.force_stop_process()
        self.root.destroy()


def main() -> None:
    try:
        ensure_running_as_admin()
    except PermissionError as error:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("需要系統管理員權限", str(error))
        root.destroy()
        return

    root = tk.Tk()
    BotLauncherApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
