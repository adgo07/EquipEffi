from __future__ import annotations

from contextlib import closing, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest
from unittest.mock import patch

from equipeffi.entrypoint import main
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.migrations import migrate_user_database
from equipeffi.infrastructure.persistence.records_migrations import (
    RECORDS_HISTORY_TABLE, RECORDS_MIGRATIONS, migrate_records_database,
)


class EntrypointTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("EQUIPEFFI_ENABLE_MOTOR_CANDIDATE", None)
        os.environ.pop("EQUIPEFFI_STATUS_DATA_DIR", None)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.paths = AppDataPaths(Path(directory.name) / "EquipEffi")
        self.enterContext(patch.object(AppDataPaths, "default", return_value=self.paths))

    def _status(self):
        output = StringIO()
        with redirect_stdout(output):
            result = main(["--status"])
        return result, json.loads(output.getvalue())

    def test_explicit_motor_disable_still_reports_v610_and_other_devices_available(self):
        with patch.dict(os.environ, {"EQUIPEFFI_ENABLE_MOTOR_CANDIDATE": "0"}):
            result, status = self._status()
        self.assertEqual(result, 0)
        self.assertTrue(status["ready"])
        self.assertFalse(status["motor"]["enabled"])
        self.assertEqual(status["template"]["template_version"], "V6.10")
        self.assertTrue(status["template"]["available"])
        self.assertTrue(status["transformer"]["available"])
        self.assertTrue(all(p["available"] for p in status["pump_profiles"].values()))

    def test_missing_drive_stops_at_root_without_retrying_forever(self):
        from equipeffi.infrastructure.persistence.storage_diagnostics import check_desktop_storage

        root = self.paths.root.absolute()
        # Only one probe per ancestor. A repeated root probe would exhaust the mock.
        with patch("equipeffi.infrastructure.persistence.storage_diagnostics._stat",
                   side_effect=[None] * (len(root.parents) + 1)) as probe:
            status = check_desktop_storage(self.paths)
        self.assertFalse(status["available"])
        self.assertEqual("unavailable", status["data_directory"]["state"])
        self.assertEqual(root.parents[-1], probe.call_args.args[0])
        self.assertFalse(self.paths.root.exists())

    def test_status_does_not_initialize_fresh_storage(self):
        result, status = self._status()
        self.assertEqual(result, 0)
        self.assertTrue(status["resources_ready"])
        self.assertTrue(status["storage"]["available"])
        self.assertEqual(status["storage"]["data_directory"]["state"], "create_on_startup")
        for database in status["storage"]["databases"].values():
            self.assertEqual(database["state"], "create_on_startup")
        self.assertFalse(self.paths.root.exists())

    def test_native_status_returns_a_failed_report_for_runtime_exceptions(self):
        destination = self.paths.root.parent / "status.json"
        with patch("equipeffi.entrypoint._runtime_status", side_effect=RuntimeError("资源读取异常")), redirect_stdout(StringIO()):
            self.assertEqual(main(["--status", "--status-file", str(destination)]), 1)
        status = json.loads(destination.read_text(encoding="utf-8"))
        self.assertFalse(status["ready"])
        self.assertEqual(status["stage"], "runtime_error")
        self.assertIn("资源读取异常", status["error"])
        self.assertIn("RuntimeError", status["traceback"])

    def test_status_can_probe_separate_application_data_without_changing_windows_profile(self):
        self.paths.root.write_bytes(b"original data location blocked")
        isolated = self.paths.root.parent / "isolated"
        with patch.dict(os.environ, {"EQUIPEFFI_STATUS_DATA_DIR": str(isolated)}):
            result, status = self._status()
            self.assertEqual(result, 0)
            self.assertTrue(status["storage"]["available"])
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main(["--status", "--status-file", str(isolated / "records.sqlite")])
        self.assertFalse(isolated.exists())
        self.assertEqual(self.paths.root.read_bytes(), b"original data location blocked")

    def test_status_and_startup_report_directory_occupied_by_file(self):
        self.paths.root.write_bytes(b"keep me")
        result, status = self._status()
        self.assertEqual(result, 1)
        self.assertTrue(status["resources_ready"])
        self.assertFalse(status["storage"]["available"])
        self.assertIn("已被文件占用", status["storage"]["data_directory"]["message"])
        with patch("equipeffi.presentation.qt.app.show_startup_error") as show_error, redirect_stderr(StringIO()) as stderr:
            self.assertEqual(main(["--qt"]), 1)
        message, = show_error.call_args.args
        self.assertIn("读取软件设置失败", message)
        self.assertIn(str(self.paths.root), message)
        self.assertIn("已被文件占用", message)
        self.assertNotIn("FileExistsError", message)
        self.assertIn("FileExistsError", stderr.getvalue())
        self.assertEqual(self.paths.root.read_bytes(), b"keep me")

    def test_status_reports_read_only_records_file(self):
        migrate_user_database(self.paths.user_db, app_version="test")
        migrate_records_database(self.paths.records_db, app_version="test")
        database = self.paths.records_db
        before = database.read_bytes()
        database.chmod(stat.S_IREAD)
        self.addCleanup(database.chmod, stat.S_IREAD | stat.S_IWRITE)
        try:
            with open(database, "r+b"):
                pass
        except PermissionError:
            pass
        else:
            self.skipTest("当前账号可写入只读文件")
        result, status = self._status()
        self.assertEqual(result, 1)
        history = status["storage"]["databases"]["history"]
        self.assertFalse(history["available"])
        self.assertIn("写入权限", history["message"])
        self.assertEqual(database.read_bytes(), before)

    def test_status_reports_upgrade_without_migrating_records(self):
        migrate_records_database(self.paths.records_db, app_version="test", migrations=RECORDS_MIGRATIONS[:1])
        before = self.paths.records_db.read_bytes()
        result, status = self._status()
        self.assertEqual(result, 0)
        history = status["storage"]["databases"]["history"]
        self.assertEqual(history["state"], "upgrade_on_startup")
        self.assertEqual(history["schema_version"], 1)
        self.assertEqual(self.paths.records_db.read_bytes(), before)
        self.assertFalse(self.paths.user_db.exists())

    def test_status_and_startup_report_future_records_version_without_changing_data(self):
        migrate_user_database(self.paths.user_db, app_version="test")
        migrate_records_database(self.paths.records_db, app_version="test")
        future_version = len(RECORDS_MIGRATIONS) + 1
        with closing(sqlite3.connect(self.paths.records_db)) as connection, connection:
            connection.execute(f"INSERT INTO {RECORDS_HISTORY_TABLE} VALUES (?, ?, ?, ?, ?)",
                               (future_version, "future", "future", "now", "future"))
        before = self.paths.records_db.read_bytes()
        result, status = self._status()
        self.assertEqual(result, 1)
        self.assertTrue(status["storage"]["databases"]["settings"]["available"])
        history = status["storage"]["databases"]["history"]
        self.assertFalse(history["available"])
        self.assertEqual(history["schema_version"], future_version)
        with patch("equipeffi.presentation.qt.app.show_startup_error") as show_error, redirect_stderr(StringIO()) as stderr:
            self.assertEqual(main([]), 1)
        message, = show_error.call_args.args
        self.assertIn("打开分析记录失败", message)
        self.assertIn("请使用支持此数据库版本的软件", message)
        self.assertNotIn("RecordsMigrationError", message)
        self.assertIn("RecordsMigrationError", stderr.getvalue())
        self.assertEqual(self.paths.records_db.read_bytes(), before)

    def test_no_arguments_launch_qt(self):
        with patch("equipeffi.composition.launch_qt", return_value=0) as launch:
            self.assertEqual(main([]), 0)
        launch.assert_called_once_with()

    def test_gui_and_qt_are_aliases_for_the_same_shell(self):
        with patch("equipeffi.composition.launch_qt", return_value=0) as launch:
            self.assertEqual(main(["--gui"]), 0)
            self.assertEqual(main(["--qt"]), 0)
        self.assertEqual(launch.call_count, 2)

    def test_none_argv_uses_console_arguments(self):
        output = StringIO()
        with patch("sys.argv", ["equipeffi", "--status"]), \
                patch("equipeffi.entrypoint._runtime_status", return_value={"ready": True}) as status, \
                redirect_stdout(output):
            self.assertEqual(main(), 0)
        status.assert_called_once_with()
        self.assertTrue(json.loads(output.getvalue())["ready"])

    def test_status_reports_real_formal_capabilities_without_a_window(self):
        output = StringIO()
        with redirect_stdout(output):
            result = main(["--status"])
        status = json.loads(output.getvalue())
        self.assertEqual(result, 0 if status["ready"] else 1)
        self.assertEqual(status["desktop"]["surface"], "PySide6 Qt")
        self.assertIn("available", status["desktop"])
        self.assertTrue(status["template"]["template_id"])
        self.assertTrue(status["template"]["template_version"])
        self.assertTrue(status["template"]["available"], status["template"]["issues"])
        self.assertEqual(status["template"]["template_version"], "V6.10")
        self.assertTrue(status["transformer"]["available"])
        self.assertEqual(status["transformer"]["support_status"], "SUPPORTED")
        self.assertTrue(status["motor"]["enabled"])
        self.assertTrue(status["motor"]["available"])
        self.assertEqual(status["motor"]["support_status"], "SUPPORTED")
        for name in ("pump_water", "pump_chemical"):
            with self.subTest(profile=name):
                profile = status["pump_profiles"][name]
                self.assertTrue(profile["available"])
                self.assertEqual(profile["support_status"], "SUPPORTED")
                self.assertTrue(profile["pack_id"])

    def test_status_preserves_unicode_with_redirected_windows_ansi_stdout(self):
        content = {"ready": True, "message": "离心泵就绪，等级①，资料𠀀"}
        status_path = self.paths.root.parent / "status.json"
        raw = BytesIO()
        with TextIOWrapper(raw, encoding="cp1252", errors="replace") as output:
            with patch("equipeffi.entrypoint._runtime_status", return_value=content), redirect_stdout(output):
                self.assertEqual(main(["--status", "--status-file", str(status_path)]), 0)
            output.flush()
            self.assertEqual(json.loads(raw.getvalue().decode("cp1252")), content)
        self.assertEqual(json.loads(status_path.read_text(encoding="utf-8")), content)

    def test_status_file_works_without_stdout(self):
        payload = {"ready": True, "desktop": {"surface": "PySide6 Qt"}}
        with tempfile.TemporaryDirectory() as tmp:
            status_file = Path(tmp) / "nested" / "status.json"
            with patch("equipeffi.entrypoint._runtime_status", return_value=payload), \
                    patch("sys.stdout", None):
                self.assertEqual(
                    main(["--status", "--status-file", str(status_file)]), 0
                )
            self.assertEqual(
                json.loads(status_file.read_text(encoding="utf-8")), payload
            )

    def test_unwritable_status_destination_stops_before_runtime_check(self):
        directory = self.paths.root.parent
        with patch("equipeffi.entrypoint._runtime_status") as check, redirect_stderr(StringIO()) as error:
            self.assertEqual(main(["--status", "--status-file", str(directory)]), 1)
        check.assert_not_called()
        self.assertIn("无法写入诊断报告", error.getvalue())

    def test_status_does_not_truncate_unrelated_files(self):
        for name, payload in (("输入.xlsx", b"PK\x03\x04"), ("backup.sqlite", b"SQLite format 3\0"),
                              ("project.json", b'{"ready": true, "name": "example"}')):
            destination = self.paths.root.parent / name
            destination.write_bytes(payload)
            with self.subTest(name=name), patch("equipeffi.entrypoint._runtime_status") as check, \
                    redirect_stderr(StringIO()):
                self.assertEqual(main(["--status", "--status-file", str(destination)]), 1)
                check.assert_not_called()
                self.assertEqual(destination.read_bytes(), payload)

    def test_status_accepts_previous_report_but_preserves_mid_check_edits(self):
        destination = self.paths.root.parent / "status.json"
        args = ["--status", "--status-file", str(destination)]
        payload = {"ready": True, "pump_profiles": {}}
        with patch("equipeffi.entrypoint._runtime_status", return_value=payload), redirect_stdout(StringIO()):
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(destination.read_bytes()), payload)

        def edit_file():
            destination.write_bytes(b"other contents")
            return payload

        with patch("equipeffi.entrypoint._runtime_status", side_effect=edit_file), redirect_stderr(StringIO()):
            self.assertEqual(main(args), 1)
        self.assertEqual(destination.read_bytes(), b"other contents")

    def test_status_final_write_failure_exits_without_console(self):
        destination = self.paths.root.parent / "status.json"
        def status():
            destination.unlink()
            destination.mkdir()
            return {"ready": True}

        with patch("equipeffi.entrypoint._runtime_status", side_effect=status), \
                patch("sys.stderr", None), patch("sys.stdout", None):
            self.assertEqual(main(["--status", "--status-file", str(destination)]), 1)

    def test_status_file_requires_status_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                main(["--status-file", str(Path(tmp) / "status.json")])

    def test_status_file_cannot_overwrite_history_database(self):
        migrate_records_database(self.paths.records_db, app_version="test")
        original = self.paths.records_db.read_bytes()
        with redirect_stderr(StringIO()) as output, self.assertRaises(SystemExit):
            main(["--status", "--status-file", str(self.paths.records_db)])
        self.assertIn("诊断报告不能写入应用数据库文件", output.getvalue())
        self.assertEqual(self.paths.records_db.read_bytes(), original)

    def test_qt_and_status_cannot_be_combined(self):
        for argv in (["--qt", "--status"], ["--gui", "--status"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                main(argv)

    def test_legacy_compatibility_switches_are_rejected(self):
        for option in (
            "--json", "--list-device-types", "--jsonl", "--web",
            "--schema", "--v4-sheet", "--batch-json", "--audit-template",
        ):
            with self.subTest(option=option), self.assertRaises(SystemExit):
                main([option])

    def test_help_only_exposes_formal_desktop_and_diagnostic_options(self):
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as result:
            main(["--help"])
        self.assertEqual(result.exception.code, 0)
        help_text = output.getvalue()
        for option in ("--qt", "--gui", "--status"):
            self.assertIn(option, help_text)
        for option in ("--json", "--jsonl", "--web", "--v4-sheet"):
            self.assertNotIn(option, help_text)


if __name__ == "__main__":
    unittest.main()
