import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from backend.windows_branding import refresh_shortcuts, window_icon
from windows_update import install


SOURCE = Path(__file__).resolve().parents[1]
FEED = SOURCE.parent / "updates"
ARTWORK = SOURCE / "windows" / "pricepilot.ico"


class BrandingTests(unittest.TestCase):
    def test_full_install_reads_packaged_icon(self):
        self.assertEqual(window_icon(SOURCE, ARTWORK), ARTWORK)

    def test_installed_update_delivers_original_artwork_and_repairs_corrupt_cache(self):
        manifest = json.loads((FEED / "windows.json").read_text("utf-8"))
        version = manifest["version"]
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            installed = data / "original.ico"
            installed.write_bytes(b"previous artwork")
            install(data / "versions", manifest, (FEED / f"pricepilot-{version}.zip").read_bytes())
            read_icon = [
                sys.executable, "-c",
                "import sys; from pathlib import Path; from backend.windows_branding import window_icon; "
                "print(window_icon(Path(sys.argv[1]), Path(sys.argv[2])))",
                str(data), str(installed),
            ]
            release = data / "versions" / version
            cached = Path(subprocess.check_output(read_icon, cwd=release, text=True).strip())
            self.assertNotEqual(cached, installed)
            self.assertEqual(cached.read_bytes(), ARTWORK.read_bytes())
            cached.write_bytes(b"damaged")
            subprocess.run(read_icon, cwd=release, stdout=subprocess.DEVNULL, check=True)
            self.assertEqual(cached.read_bytes(), ARTWORK.read_bytes())

    @unittest.skipUnless(os.name == "nt", "requires Windows Explorer shell links")
    def test_native_shortcuts_keep_target_arguments_and_unrelated_icons(self):
        import uuid

        script = r"""
            $ErrorActionPreference = 'Stop'
            $shell = New-Object -ComObject WScript.Shell
            $desktop = [Environment]::GetFolderPath('DesktopDirectory')
            $folder = $env:PP_TEST_DIR
            $paths = @(
                (Join-Path $desktop ($env:PP_TEST_NAME + '.lnk'))
                (Join-Path $desktop ($env:PP_TEST_NAME + '-other.lnk'))
            )
            if ($env:PP_TEST_STEP -eq 'delete') {
                $paths | ForEach-Object { Remove-Item -LiteralPath $_ -ErrorAction SilentlyContinue }
                exit
            }
            $result = foreach ($path in $paths) {
                $link = $shell.CreateShortcut($path)
                if ($env:PP_TEST_STEP -eq 'create') {
                    $exe = if ($path -eq $paths[0]) { 'PricePilot.exe' } else { 'other.exe' }
                    $link.TargetPath = Join-Path $folder $exe
                    $link.Arguments = '--existing-argument'
                    $link.IconLocation = (Join-Path $folder 'previous.ico') + ',0'
                    $link.Save()
                }
                [PSCustomObject]@{target=$link.TargetPath; arguments=$link.Arguments; icon=$link.IconLocation}
            }
            [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
            $result | ConvertTo-Json -Compress
        """
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            launcher = folder / "PricePilot.exe"
            launcher.touch()
            (folder / "other.exe").touch()
            icon = folder / "chosen.ico"
            old = folder / "previous.ico"
            icon.write_bytes(ARTWORK.read_bytes())
            old.write_bytes(ARTWORK.read_bytes())
            env = {**os.environ, "PP_TEST_DIR": directory, "PP_TEST_NAME": "pp-icon-" + uuid.uuid4().hex}

            def links(step):
                return subprocess.check_output(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                    env={**env, "PP_TEST_STEP": step}, encoding="utf-8-sig",
                )

            try:
                links("create")
                refresh_shortcuts(launcher, icon)
                actual, other = json.loads(links("read"))
                self.assertTrue(Path(actual["target"]).samefile(launcher))
                self.assertEqual(actual["arguments"], "--existing-argument")
                self.assertTrue(Path(actual["icon"].rsplit(",", 1)[0]).samefile(icon))
                self.assertTrue(Path(other["icon"].rsplit(",", 1)[0]).samefile(old))
            finally:
                links("delete")
