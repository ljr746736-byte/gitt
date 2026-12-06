"""Install the desktop artwork shipped by the active Windows release."""
import base64
import ctypes
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path


def window_icon(data, installed_icon):
    try:
        from .windows_icon_asset import ICON_BASE64
    except ImportError:
        # A full installation already ships the ICO beside the launcher script.
        return installed_icon
    icon = base64.b64decode(ICON_BASE64, validate=True)
    directory = data / "icons"
    path = directory / ("pricepilot-" + hashlib.sha256(icon).hexdigest()[:16] + ".ico")
    temporary = None
    try:
        directory.mkdir(exist_ok=True)
        if path.is_file() and path.read_bytes() == icon:
            return path
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
            temporary = Path(out.name)
            out.write(icon)
        os.replace(temporary, path)
        return path
    except OSError:
        return installed_icon
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


_REFRESH_SHORTCUTS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$shell = New-Object -ComObject WScript.Shell
$icon = $env:PRICEPILOT_LINK_ICON + ',0'
$folders = @(
    [Environment]::GetFolderPath('DesktopDirectory')
    [Environment]::GetFolderPath('Programs')
    (Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar')
)
foreach ($folder in $folders) {
    if (!$folder -or !(Test-Path -LiteralPath $folder -PathType Container)) { continue }
    foreach ($file in Get-ChildItem -LiteralPath $folder -Filter '*.lnk' -File) {
        try {
            $link = $shell.CreateShortcut($file.FullName)
            $target = [Environment]::ExpandEnvironmentVariables($link.TargetPath)
            if ($target -ine $env:PRICEPILOT_LINK_TARGET) { continue }
            if (($link.IconLocation -replace ',\s*0$', ',0') -ieq $icon) { continue }
            $link.IconLocation = $icon
            $link.Save()
            [Console]::WriteLine($file.FullName)
        } catch { continue }
    }
}
"""


def refresh_shortcuts(launcher, icon):
    """Refresh matching links in the current user's shell without blocking startup."""
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", _REFRESH_SHORTCUTS],
            env={**os.environ, "PRICEPILOT_LINK_TARGET": str(launcher.resolve()), "PRICEPILOT_LINK_ICON": str(icon.resolve())},
            capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        notify = ctypes.windll.shell32.SHChangeNotify
        notify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_void_p]
        notify.restype = None
        for path in result.stdout.decode("utf-8-sig", errors="replace").splitlines():
            notify(0x00002000, 0x0005, path, None)  # SHCNE_UPDATEITEM, SHCNF_PATHW
    except (OSError, subprocess.TimeoutExpired):
        return
