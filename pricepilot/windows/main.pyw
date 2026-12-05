import ctypes
import os
from pathlib import Path
from ctypes import wintypes

def main():
    data = Path(os.environ["LOCALAPPDATA"]) / "PricePilot-Agent"
    data.mkdir(parents=True, exist_ok=True)
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(data / "WebView2")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("cn.pricepilot.desktop")
    from webviewpy import Webview
    from native_host import start, stop
    window = Webview(debug=False)
    window.set_title("定价AI")
    window.set_size(1180, 800)
    root = Path(__file__).resolve().parent
    icon = ctypes.windll.user32.LoadImageW
    icon.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    icon.restype = wintypes.HANDLE
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    for which, pixels in [(0,16),(1,32)]:
        handle = icon(None, str(root/"pricepilot.ico"), 1, pixels, pixels, 0x10)
        if handle:
            send(window.get_window(), 0x80, which, handle)
    try:
        url = start(data/"private", (root/"frontend"/"ui-v1.html").read_text("utf-8"))
        window.navigate(url)
        window.run()
    finally:
        stop()
        window.destroy()

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, "请确认已完整安装定价AI，且本机装有 Microsoft Edge WebView2 Runtime。\n"+str(exc), "定价AI", 0x10)
