# -*- coding: utf-8 -*-
"""BondProvenance Desktop launcher.

Starts the local FastAPI backend in a background thread, shows a small loading
window while the model and reaction knowledge base load, then opens the UI in
an Edge "app mode" window (no tabs / address bar) and shuts the backend down
when that window is closed.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "BondProvenance"
LOCAL_APP_DIR = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / APP_NAME
LOG_PATH = LOCAL_APP_DIR / "desktop.log"


def _resource_paths() -> tuple[Path, Path]:
    if getattr(sys, "frozen", False):
        root = Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent / "_internal")))
        return root / "app", root / "BondProvenance_Web_Bundle_20261222"
    workspace = Path(__file__).resolve().parents[2]
    return workspace / "BondProvenance_Web", workspace / "BondProvenance_Web_Bundle_20261222"


APP_DIR, BUNDLE_DIR = _resource_paths()


def _configure_environment() -> None:
    LOCAL_APP_DIR.mkdir(parents=True, exist_ok=True)
    threads = str(max(1, min(4, os.cpu_count() or 4)))
    env_defaults = {
        "BP_APP_DIR": str(APP_DIR),
        "BP_BUNDLE_DIR": str(BUNDLE_DIR),
        "BP_REACTION_KB": str(APP_DIR / "data" / "reaction_kb.json"),
        "BP_DEVICE": "cpu",
        "OMP_NUM_THREADS": threads,
        "MKL_NUM_THREADS": threads,
        "OPENBLAS_NUM_THREADS": threads,
        "TOKENIZERS_PARALLELISM": "false",
        "USE_HUB_KERNELS": "NO",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONUTF8": "1",
    }
    for key, value in env_defaults.items():
        os.environ[key] = value
    for path in (str(APP_DIR), str(BUNDLE_DIR / "src")):
        if path not in sys.path:
            sys.path.insert(0, path)


def _redirect_output_if_needed() -> None:
    if not getattr(sys, "frozen", False):
        return
    try:
        log = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        sys.stdout = log
        sys.stderr = log
    except Exception:
        pass


def log(message: str) -> None:
    try:
        LOCAL_APP_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except Exception:
        pass


def show_message(text: str, error: bool = False) -> None:
    try:
        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(0, str(text), APP_NAME, flags)
    except Exception:
        pass


class Splash:
    """Placeholder for loading-window updates.

    The app window opens as soon as the backend is ready; no third-party GUI
    toolkit is required here, which keeps the packaged program self-contained.
    """

    def __init__(self) -> None:
        pass

    def update(self, text: str | None = None) -> None:
        pass

    def close(self) -> None:
        pass


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def find_edge() -> str | None:
    candidates = []
    for env_name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("msedge")


def launch_app_window(url: str):
    edge = find_edge()
    if not edge:
        return None
    profile = LOCAL_APP_DIR / "edge-profile"
    profile.mkdir(parents=True, exist_ok=True)
    args = [
        edge,
        f"--app={url}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--disable-component-update",
        "--window-size=1280,920",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )


def wait_for_backend(port: int, server_thread: threading.Thread, splash: Splash, timeout: float = 180.0) -> bool:
    url = f"http://127.0.0.1:{port}/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not server_thread.is_alive():
            return False
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        elapsed = timeout - (deadline - time.time())
        if elapsed > 30:
            splash.update("仍在加载模型，请再稍候…")
        else:
            splash.update()
        time.sleep(0.25)
    return False


def main() -> None:
    _redirect_output_if_needed()
    log("=== BondProvenance Desktop starting ===")
    log(f"frozen={getattr(sys, 'frozen', False)} app_dir={APP_DIR} bundle_dir={BUNDLE_DIR}")
    try:
        _configure_environment()
    except Exception as exc:
        log(traceback.format_exc())
        show_message(f"初始化失败：{exc}\n\n日志：{LOG_PATH}", error=True)
        return

    splash = Splash()
    server = None
    server_thread = None
    try:
        import uvicorn

        import app as webapp  # noqa: E402  (imported after environment variables are set)

        port = find_free_port()
        log(f"backend port: {port}")
        config = uvicorn.Config(
            webapp.app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
            workers=1,
        )
        server = uvicorn.Server(config)

        def run_server() -> None:
            try:
                server.run()
            except BaseException:
                log("Backend server crashed:\n" + traceback.format_exc())

        server_thread = threading.Thread(target=run_server, name="bondprovenance-backend", daemon=True)
        server_thread.start()

        if not wait_for_backend(port, server_thread, splash):
            raise RuntimeError(f"模型加载超时或后端启动失败。\n请查看日志：{LOG_PATH}")

        splash.update("加载完成，正在打开窗口…")
        time.sleep(0.15)
        splash.close()

        url = f"http://127.0.0.1:{port}/"
        proc = launch_app_window(url)
        if proc is None:
            log("Edge not found; falling back to default browser")
            webbrowser.open(url)
            show_message(
                "网站已在默认浏览器中打开。\n\n关闭本提示后程序将退出（服务停止）。\n如需独立窗口，请安装 Microsoft Edge。",
                error=False,
            )
        else:
            log(f"Edge app window launched, pid={proc.pid}")
            proc.wait()
            log("App window closed")
    except Exception as exc:
        log("Startup failed:\n" + traceback.format_exc())
        try:
            splash.close()
        except Exception:
            pass
        show_message(f"启动失败：{exc}\n\n日志文件：{LOG_PATH}", error=True)
    finally:
        try:
            splash.close()
        except Exception:
            pass
        if server is not None:
            try:
                server.should_exit = True
            except Exception:
                pass
        if server_thread is not None and server_thread.is_alive():
            server_thread.join(timeout=8)
        log("=== BondProvenance Desktop stopped ===")


if __name__ == "__main__":
    main()
