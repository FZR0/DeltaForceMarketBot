from __future__ import annotations

import os
import subprocess
import sys
import traceback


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
        raise RuntimeError("此程式需要以系統管理員身分執行。")

    import ctypes

    if getattr(sys, "frozen", False):
        executable = os.path.abspath(sys.executable)
        arguments = subprocess.list2cmdline(sys.argv[1:])
    else:
        executable = os.path.abspath(sys.executable)
        arguments = subprocess.list2cmdline([os.path.abspath(__file__), *sys.argv[1:]])

    result = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        executable,
        arguments,
        None,
        1,
    )
    if result <= 32:
        raise RuntimeError("未取得系統管理員權限，程式無法啟動。")
    raise SystemExit(0)


def main() -> int:
    configure_console_encoding()
    ensure_running_as_admin()
    try:
        import main as bot_core

        bot_core.main()
        return 0
    except RuntimeError as error:
        print(f"[ERROR] {error}", flush=True)
        return 1
    except Exception as error:
        print(f"[ERROR] Bot 核心執行失敗：{error}", flush=True)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
