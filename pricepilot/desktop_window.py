import ctypes
import os
import subprocess
import threading
from pathlib import Path
from ctypes import wintypes

def main():
    data = Path(os.environ["LOCALAPPDATA"]) / "PricePilot-Agent"
    data.mkdir(parents=True, exist_ok=True)
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(data / "WebView2")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("cn.pricepilot.desktop")
    from webviewpy import Webview
    from native_host import start, stop
    from windows_update import WindowsUpdates
    from backend.windows_branding import refresh_shortcuts, window_icon
    window = Webview(debug=False)
    window.set_title("定价AI")
    window.set_size(1180, 800)
    root = Path(__file__).resolve().parent
    installed = Path(PRICEPILOT_INSTALL)
    launcher = installed / "PricePilot.exe"
    artwork = window_icon(data, installed / "app" / "pricepilot.ico")
    threading.Thread(target=refresh_shortcuts, args=(launcher, artwork), daemon=True).start()
    restart = threading.Event()
    def restart_after_response():
        if not restart.is_set():
            restart.set()
            threading.Timer(0.3, window.terminate).start()
    updates = WindowsUpdates(data, (root / "VERSION").read_text("ascii").strip(), restart_after_response)
    icon = ctypes.windll.user32.LoadImageW
    icon.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    icon.restype = wintypes.HANDLE
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    for which, pixels in [(0,16),(1,32)]:
        handle = icon(None, str(artwork), 1, pixels, pixels, 0x10)
        if handle:
            send(window.get_window(), 0x80, which, handle)
    try:
        url = start(data/"private", (root/"frontend"/"ui-v1.html").read_text("utf-8"), updates)
        window.navigate(url)
        window.run()
    finally:
        stop()
        window.destroy()
    if restart.is_set():
        subprocess.Popen([str(launcher)])

if __name__ == "__main__":
    main()
