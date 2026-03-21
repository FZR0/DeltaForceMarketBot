from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText


def get_runtime_dir() -> Path:
    return Path(__file__).resolve().parent


BASE_DIR = get_runtime_dir()
SETTINGS_PATH = BASE_DIR / "config" / "yolo_trainer_settings.json"
WORKER_PATH = BASE_DIR / "yolo_train_worker.py"
VENV_PYTHON = BASE_DIR / ".venv" / "Scripts" / "python.exe"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULT_SETTINGS = {
    "dataset_root": str(BASE_DIR / "datasets" / "delta_force_market"),
    "class_names": "market_entry, market_on, buy_tab, ammo_menu, inventory_full, category_9x19mm, item_name_box, price_box, inventory_screen",
    "base_model": "yolov8n.pt",
    "epochs": "100",
    "imgsz": "960",
    "batch": "16",
    "workers": "0" if os.name == "nt" else "8",
    "device": "",
    "project": str(BASE_DIR / "runs" / "yolo"),
    "run_name": "",
    "val_ratio": "0.2",
    "output_model": str(BASE_DIR / "models" / "delta_force_market_best.pt"),
}


def load_settings() -> dict:
    if not SETTINGS_PATH.exists():
        return dict(DEFAULT_SETTINGS)
    try:
        with SETTINGS_PATH.open("r", encoding="utf-8") as file:
            loaded = json.load(file)
    except Exception:
        return dict(DEFAULT_SETTINGS)

    merged = dict(DEFAULT_SETTINGS)
    merged.update({key: str(value) for key, value in loaded.items()})
    return merged


def save_settings(data: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SETTINGS_PATH.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def detect_level(line: str) -> str:
    upper_line = line.upper()
    if "[ERROR]" in upper_line or "TRACEBACK" in upper_line:
        return "error"
    if "[TRAIN]" in upper_line:
        return "info"
    return "system"


class YoloTrainerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Delta Force YOLO 訓練工具")
        self.root.geometry("1280x860")
        self.root.minsize(1080, 760)

        self.process: subprocess.Popen[str] | None = None
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.reader_threads: list[threading.Thread] = []

        settings = load_settings()
        self.dataset_root_var = tk.StringVar(value=settings["dataset_root"])
        self.class_names_var = tk.StringVar(value=settings["class_names"])
        self.base_model_var = tk.StringVar(value=settings["base_model"])
        self.epochs_var = tk.StringVar(value=settings["epochs"])
        self.imgsz_var = tk.StringVar(value=settings["imgsz"])
        self.batch_var = tk.StringVar(value=settings["batch"])
        self.workers_var = tk.StringVar(value=settings["workers"])
        self.device_var = tk.StringVar(value=settings["device"])
        self.project_var = tk.StringVar(value=settings["project"])
        self.run_name_var = tk.StringVar(value=settings["run_name"])
        self.val_ratio_var = tk.StringVar(value=settings["val_ratio"])
        self.output_model_var = tk.StringVar(value=settings["output_model"])
        self.status_var = tk.StringVar(value="待命")

        self.build_ui()
        self.append_log("歡迎使用 Delta Force YOLO 訓練工具。", "system")
        self.root.after(120, self.poll_log_queue)
        self.root.after(500, self.poll_process_state)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        main_frame = ttk.Frame(self.root, padding=12)
        main_frame.pack(fill="both", expand=True)

        ttk.Label(
            main_frame,
            text="Delta Force YOLO 訓練工具",
            font=("Microsoft JhengHei UI", 18, "bold"),
        ).pack(anchor="w")

        ttk.Label(
            main_frame,
            text="負責檢查資料集、產生 dataset yaml、啟動 Ultralytics 訓練，並把 best.pt 複製回 Bot 的 models 目錄。",
        ).pack(anchor="w", pady=(4, 12))

        form_frame = ttk.LabelFrame(main_frame, text="訓練設定", padding=10)
        form_frame.pack(fill="x")
        for column in range(1, 5):
            form_frame.columnconfigure(column, weight=1)

        self.add_entry_row(form_frame, 0, "資料集路徑", self.dataset_root_var, browse="dir")
        self.add_entry_row(form_frame, 1, "YOLO 類別", self.class_names_var)
        self.add_entry_row(form_frame, 2, "基礎模型", self.base_model_var, browse="file")
        self.add_entry_row(form_frame, 3, "輸出目錄", self.project_var, browse="dir")
        self.add_entry_row(form_frame, 4, "輸出模型", self.output_model_var, browse="save")

        self.add_simple_row(form_frame, 5, "Epochs", self.epochs_var, 0)
        self.add_simple_row(form_frame, 5, "影像尺寸", self.imgsz_var, 2)
        self.add_simple_row(form_frame, 6, "Batch", self.batch_var, 0)
        self.add_simple_row(form_frame, 6, "Workers", self.workers_var, 2)
        self.add_simple_row(form_frame, 7, "驗證比例", self.val_ratio_var, 0)
        self.add_simple_row(form_frame, 7, "Device", self.device_var, 2)
        self.add_simple_row(form_frame, 8, "Run 名稱", self.run_name_var, 0)

        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill="x", pady=(12, 10))

        ttk.Button(control_frame, text="檢查資料集", command=self.validate_dataset).pack(side="left", padx=(0, 8))
        ttk.Button(control_frame, text="開始訓練", command=self.start_training).pack(side="left", padx=8)
        ttk.Button(control_frame, text="停止訓練", command=self.stop_training).pack(side="left", padx=8)
        ttk.Button(control_frame, text="開啟資料集", command=self.open_dataset_root).pack(side="left", padx=8)
        ttk.Button(control_frame, text="開啟輸出目錄", command=self.open_project_root).pack(side="left", padx=8)

        status_frame = ttk.Frame(main_frame)
        status_frame.pack(fill="x", pady=(0, 10))
        ttk.Label(status_frame, text="目前狀態：").pack(side="left")
        ttk.Label(status_frame, textvariable=self.status_var).pack(side="left")

        self.log_text = ScrolledText(
            main_frame,
            wrap="word",
            font=("Consolas", 10),
            background="#111827",
            foreground="#e5e7eb",
            insertbackground="#e5e7eb",
            relief="flat",
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_configure("info", foreground="#c7d2fe")
        self.log_text.tag_configure("error", foreground="#f87171")
        self.log_text.tag_configure("system", foreground="#93c5fd")
        self.log_text.configure(state="disabled")

    def add_entry_row(
        self,
        parent: ttk.Widget,
        row: int,
        label_text: str,
        variable: tk.StringVar,
        browse: str | None = None,
    ) -> None:
        ttk.Label(parent, text=f"{label_text}：").grid(row=row, column=0, sticky="w", padx=(0, 8), pady=6)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, columnspan=3, sticky="ew", pady=6)
        if browse:
            ttk.Button(
                parent,
                text="瀏覽",
                command=lambda mode=browse, target_var=variable: self.browse_path(mode, target_var),
            ).grid(row=row, column=4, padx=(8, 0), pady=6, sticky="ew")

    def add_simple_row(
        self,
        parent: ttk.Widget,
        row: int,
        label_text: str,
        variable: tk.StringVar,
        column_offset: int,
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

    def browse_path(self, mode: str, variable: tk.StringVar) -> None:
        current_value = variable.get().strip()
        initial_dir = str(Path(current_value).expanduser().parent) if current_value else str(BASE_DIR)

        if mode == "dir":
            selected = filedialog.askdirectory(initialdir=initial_dir)
        elif mode == "file":
            selected = filedialog.askopenfilename(initialdir=initial_dir)
        else:
            selected = filedialog.asksaveasfilename(
                initialdir=initial_dir,
                defaultextension=".pt",
                filetypes=[("PyTorch model", "*.pt"), ("All files", "*.*")],
            )

        if selected:
            variable.set(selected)

    def append_log(self, line: str, level: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{line}\n", level)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def enqueue_stream(self, stream, stream_name: str) -> None:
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

    def collect_args(self) -> list[str]:
        if not VENV_PYTHON.exists():
            raise FileNotFoundError("找不到 .venv\\Scripts\\python.exe，請先建立虛擬環境。")
        if not WORKER_PATH.exists():
            raise FileNotFoundError("找不到 yolo_train_worker.py。")

        settings = {
            "dataset_root": self.dataset_root_var.get().strip(),
            "class_names": self.class_names_var.get().strip(),
            "base_model": self.base_model_var.get().strip(),
            "epochs": self.epochs_var.get().strip(),
            "imgsz": self.imgsz_var.get().strip(),
            "batch": self.batch_var.get().strip(),
            "workers": self.workers_var.get().strip(),
            "device": self.device_var.get().strip(),
            "project": self.project_var.get().strip(),
            "run_name": self.run_name_var.get().strip(),
            "val_ratio": self.val_ratio_var.get().strip(),
            "output_model": self.output_model_var.get().strip(),
        }
        save_settings(settings)

        return [
            str(VENV_PYTHON),
            "-u",
            str(WORKER_PATH),
            "--dataset-root", settings["dataset_root"],
            "--class-names", settings["class_names"],
            "--base-model", settings["base_model"] or "yolov8n.pt",
            "--epochs", settings["epochs"] or "100",
            "--imgsz", settings["imgsz"] or "960",
            "--batch", settings["batch"] or "16",
            "--workers", settings["workers"] or DEFAULT_SETTINGS["workers"],
            "--device", settings["device"],
            "--project", settings["project"],
            "--run-name", settings["run_name"],
            "--val-ratio", settings["val_ratio"] or "0.2",
            "--output-model", settings["output_model"],
        ]

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def launch_process(self, validate_only: bool) -> None:
        if self.is_running():
            self.append_log("[SYSTEM] 目前已有訓練程序在執行。", "system")
            return

        try:
            command = self.collect_args()
        except Exception as error:
            messagebox.showerror("啟動失敗", str(error))
            return

        if validate_only:
            command.append("--validate-only")

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"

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
            messagebox.showerror("啟動失敗", f"無法啟動訓練程序：\n{error}")
            self.process = None
            return

        self.status_var.set("檢查資料集中..." if validate_only else "訓練中...")
        self.append_log(
            "[SYSTEM] 已啟動資料集檢查。" if validate_only else "[SYSTEM] 已啟動 YOLO 訓練。",
            "system",
        )

        self.reader_threads = []
        assert self.process.stdout is not None
        assert self.process.stderr is not None
        for stream_name, stream in (("stdout", self.process.stdout), ("stderr", self.process.stderr)):
            thread = threading.Thread(
                target=self.enqueue_stream,
                args=(stream, stream_name),
                daemon=True,
            )
            thread.start()
            self.reader_threads.append(thread)

    def validate_dataset(self) -> None:
        self.launch_process(validate_only=True)

    def start_training(self) -> None:
        self.launch_process(validate_only=False)

    def stop_training(self) -> None:
        if not self.process:
            return
        if self.process.poll() is None:
            try:
                self.process.terminate()
            except Exception:
                pass
        self.append_log("[SYSTEM] 已要求停止訓練程序。", "system")
        self.status_var.set("停止中...")

    def open_dataset_root(self) -> None:
        dataset_root = Path(self.dataset_root_var.get().strip())
        dataset_root.mkdir(parents=True, exist_ok=True)
        os.startfile(str(dataset_root))

    def open_project_root(self) -> None:
        project_root = Path(self.project_var.get().strip() or (BASE_DIR / "runs" / "yolo"))
        project_root.mkdir(parents=True, exist_ok=True)
        os.startfile(str(project_root))

    def poll_log_queue(self) -> None:
        while True:
            try:
                _, line = self.log_queue.get_nowait()
            except queue.Empty:
                break

            if not line:
                continue
            level = detect_level(line)
            self.append_log(line, level)

        self.root.after(120, self.poll_log_queue)

    def poll_process_state(self) -> None:
        if self.process and self.process.poll() is not None:
            code = self.process.returncode
            self.process = None
            if code == 0:
                self.status_var.set("完成")
                self.append_log("[SYSTEM] 訓練程序已完成。", "system")
            else:
                self.status_var.set("失敗")
                self.append_log(f"[SYSTEM] 訓練程序已結束，代碼 {code}。", "error")

        self.root.after(500, self.poll_process_state)

    def on_close(self) -> None:
        if self.is_running():
            should_close = messagebox.askyesno("關閉", "訓練仍在進行中，確定要直接關閉嗎？")
            if not should_close:
                return
            self.stop_training()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    YoloTrainerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
