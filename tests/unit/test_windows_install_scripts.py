import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile


SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@unittest.skipUnless(os.name == "nt", "Windows 安装脚本")
class WindowsInstallScriptTests(unittest.TestCase):
    def run_script(self, name, *args):
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(SCRIPTS / name), *map(str, args)],
            capture_output=True, text=True, errors="replace", timeout=60,
        )

    def test_failed_pip_does_not_report_installation_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "installed"
            scripts = target / ".venv" / "Scripts"
            scripts.mkdir(parents=True)
            # where.exe rejects pip's arguments and returns a nonzero native exit code.
            shutil.copyfile(Path(os.environ["WINDIR"]) / "System32" / "where.exe", scripts / "python.exe")
            wheel = Path(tmp) / "equipeffi-0.2.2-py3-none-any.whl"
            wheel.touch()
            result = self.run_script("install_windows.ps1", "-WheelPath", wheel, "-InstallDir", target)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("wheel", result.stderr)

    def test_reinstall_merges_at_the_original_depth_and_requires_valid_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "installed"
            internal = target / "_internal"
            internal.mkdir(parents=True)
            (internal / "version.txt").write_text("old")
            (internal / "local.txt").write_text("user")
            package = Path(tmp) / "candidate.zip"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("equipeffi/_internal/version.txt", "new")
                # A zero exit code without the requested JSON must fail the probe.
                archive.write(Path(os.environ["WINDIR"]) / "System32" / "hostname.exe", "equipeffi/equipeffi.exe")
            result = self.run_script("install_native_windows.ps1", "-PackagePath", package, "-InstallDir", target)
            self.assertEqual((internal / "version.txt").read_text(), "new", result.stderr)
            self.assertEqual((internal / "local.txt").read_text(), "user")
            self.assertFalse((internal / "_internal").exists())
            self.assertNotEqual(result.returncode, 0)
