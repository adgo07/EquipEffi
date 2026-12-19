"""Desktop navigation and immutable history with independently selected standards."""
from copy import deepcopy
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from equipeffi.application.lifecycle import BatchRecordSnapshot, RecordSnapshot
from equipeffi import composition
from equipeffi.composition import create_settings_runtime, create_standard_runtime
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.persistence.sqlite_batch_record_repository import SqliteBatchRecordRepository
from equipeffi.infrastructure.persistence.sqlite_records_repository import SqliteRecordRepository
from equipeffi.infrastructure.runtime_logging import close_logging
from equipeffi.presentation.qt.shell import MainWindow


class QtStandardSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.paths = AppDataPaths(Path(directory.name))
        self.settings, logger = create_settings_runtime(paths=self.paths)
        self.addCleanup(close_logging, logger)

    def window(self, standard, *, batch=None):
        runtime = create_standard_runtime(paths=self.paths, standards=standard)
        window = MainWindow(self.settings, runtime=runtime, batch=batch, data_location=self.paths.root)

        def dispose():
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        self.addCleanup(dispose)
        return window

    def test_full_catalog_opens_test_standards_and_preserves_historical_blower_scope(self):
        window = self.window(None, batch=composition.create_batch_evaluation_service(paths=self.paths))
        catalog = window.standards_page
        trial_codes = {"GB 24500-2020"}
        template_copy = window.batch_page.template_label.text()
        self.assertIn("结果请人工复核", template_copy)
        self.assertTrue(all(code in template_copy for code in trial_codes))
        self.assertEqual(len(catalog._catalog), 16)
        self.assertIn("已接入 16 项标准", window.settings_page.about.text())
        self.assertIn("正式支持 15 项标准，测试支持 1 项标准", window.settings_page.about.text())
        self.assertNotIn("17 类", window.settings_page.about.text())
        titles = {row["standard_code"]: row["name"] for row in catalog._catalog}
        self.assertEqual(titles["GB 19761-2020"], "通风机能效限定值及能效等级")
        self.assertEqual(titles["GB/T 36561-2018"], "清洁节能热处理装备技术要求及评价体系")
        self.assertEqual({item["standard_code"] for item in catalog._catalog if item["support"] == "测试支持"},
                         trial_codes)
        self.assertEqual(sum(item["support"] == "正式支持" for item in catalog._catalog), 15)
        for index, item in enumerate(catalog._catalog):
            with self.subTest(code=item["standard_code"]):
                catalog.open_detail(index)
                facts = catalog.section_labels[0].text()
                if item["standard_code"] in trial_codes:
                    self.assertIn("软件内可用：可用（测试）", facts)
                    self.assertIn("结果请人工复核", facts)
                    self.assertIn("仅换热", catalog.section_labels[2].text())
                else:
                    self.assertIn("软件内可用：可用", facts)
                if item["standard_code"] in {"GB 19576-2019", "GB 37479-2019", "GB 21454-2021",
                                             "GB 29541-2013", "GB 19577-2024"}:
                    self.assertIn("机", catalog.section_labels[1].text())
                    self.assertIn("。", catalog.section_labels[1].text())
                self.assertNotIn("版本：", facts)
                self.assertTrue(catalog.source_button.isHidden())
                self.assertFalse(catalog.local_pdf_button.isHidden())
                self.assertTrue(catalog.start_button.isEnabled())
                catalog.start_button.click()
                self.assertIs(window.pages.currentWidget(), window.device_analysis_page)
                self.assertIs(window.device_analysis_page.pages.currentWidget(),
                              window._analysis_routes[item["standard_code"]])
        self.assertIn("GB 28381-2026", {item["standard_code"] for item in catalog._catalog})
        self.assertNotIn("GB 28381-2012", {item["standard_code"] for item in catalog._catalog})

    def assert_only_standard(self, window, code, device):
        self.assertIsNone(window.analysis_page)
        self.assertNotIn("离心泵", window.windowTitle())
        self.assertEqual([item["standard_code"] for item in window.standards_page._catalog], [code])
        self.assertIn("已接入 1 项标准", window.settings_page.about.text())
        window.open_settings()
        window.settings_page.standards_button.click()
        self.assertIs(window.pages.currentWidget(), window.standards_page)
        self.assertEqual(window.standards_page.table.item(0, 0).text(), code)
        window.open_home()
        self.assertTrue(window.home_page.task_buttons[1].isEnabled())
        self.assertTrue(window.home_page.task_buttons[3].isEnabled())
        window.home_page.task_buttons[0].click()
        window.standards_page.open_detail(0)
        window.standards_page.start_button.click()
        self.assertIs(window.pages.currentWidget(), window.device_analysis_page)
        selector = window.device_analysis_page.device_selector
        self.assertEqual(selector.count(), 1)
        self.assertEqual(selector.currentData(), device)
        window.open_analysis(standard_code="GB19762")
        self.assertIs(window.pages.currentWidget(), window.standards_page)
        self.assertIn("尚未开放", window.standards_page.list_status.text())

    def test_transformer_only_saves_and_reopens_after_switch_to_motor_only(self):
        window = self.window("GB20052")
        self.assert_only_standard(window, "GB 20052-2024", "transformer")
        window.open_analysis(standard_code="GB20052")
        page = window.transformer_analysis_page
        category = page.service.input_contract.categories[0]
        page.category.setCurrentIndex(page.category.findData(category.category_id))
        condition = page.service.input_contract.condition_options(category.category_id)[1]
        page.field_inputs["standard_conditions"].setCurrentIndex(
            page.field_inputs["standard_conditions"].findData(condition.condition_id))
        for key, value in (("capacity_kva", "630"), ("no_load_loss_w", "100"), ("load_loss_w", "200")):
            page.field_inputs[key].setText(value)
        evaluation_day = date(2026, 11, 30)
        with patch("equipeffi.presentation.qt.pages.transformer_analysis.date", wraps=date) as clock:
            clock.today.return_value = evaluation_day
            self.assertIsNotNone(page.evaluate())
        self.assertNotIn("评价日期", page.summary.text())
        self.assertIsNotNone(page.last_saved_record_id)

        motor = self.window("GB18613")
        self.assert_only_standard(motor, "GB 18613-2020", "motor_lv")
        self.assertEqual(motor.home_page.records.item(0, 1).text(), "GB 20052-2024")
        motor.open_records(record_id=page.last_saved_record_id)
        self.assertIn("GB 20052-2024", motor.records_page.detail.text())
        self.assertIn(evaluation_day.isoformat(), motor.records_page.detail.text())
        self.assertIn("额定容量", motor.records_page.inputs_detail.text())

    def test_low_voltage_motor_only_evaluates_and_opens_its_record(self):
        window = self.window("GB18613")
        self.assert_only_standard(window, "GB 18613-2020", "motor_lv")
        window.open_analysis(standard_code="GB18613")
        page = window.motor_analysis_page
        self.assertEqual(page.category.findData("gb30254_cage_induction"), -1)
        page.category.setCurrentIndex(page.category.findData("three_phase_induction"))
        for key, value in dict(rated_voltage_v="380", rated_frequency_hz="50",
                               rated_output_power_kw="0.14", poles="4",
                               rated_efficiency_pct="71.43").items():
            page.field_inputs[key].setText(value)
        self.assertIsNotNone(page.evaluate())
        self.assertIsNotNone(page.last_saved_record_id)
        window.open_records(record_id=page.last_saved_record_id)
        self.assertIn("GB 18613-2020", window.records_page.detail.text())
        self.assertIn("额定效率", window.records_page.detail.text())

    def test_submersible_only_initializes_its_form_and_reopens_saved_result(self):
        window = self.window("GB32030")
        self.assert_only_standard(window, "GB 32030-2022", "GB 32030-2022")
        window.home_page.task_buttons[1].click()
        self.assertIs(window.device_analysis_page.pages.currentWidget(), window.extended_page)
        page = window.extended_page
        page.category.setCurrentIndex(page.category.findData("submersible_small"))
        variant = page.widgets["pump_variant"]
        variant.setCurrentIndex(variant.findData("QXR"))
        for key in ("hydraulic_acceptance_grade1", "hydraulic_acceptance_grade23"):
            self.assertFalse(page.form.isRowVisible(page.field_rows[key]))
        for key, value in {"rated_power": "3", "specified_unit_efficiency": "60",
                           "pump_unit_efficiency": "61.5"}.items():
            page.widgets[key].setText(value)
        page.button.click()
        self.assertTrue(page.result.text().startswith("无法判定"))
        self.assertIn("达到1级效率限值", page.result.text())
        self.assertIsNotNone(page.record_id)
        second_window = self.window("GB18613")
        second_window.open_records(record_id=page.record_id)
        self.assertIn("GB 32030-2022", second_window.records_page.detail.text())
        self.assertIn("无法判定", second_window.records_page.detail.text())
        self.assertIn("61.5", second_window.records_page.inputs_detail.text())

    def test_heat_treatment_keeps_appendix_calculations_available_as_aids(self):
        window = self.window("GB/T 36561-2018")
        window.open_analysis(standard_code="GB/T 36561-2018")
        page = window.extended_page
        self.assertNotEqual(page.category.findData("furnace_idle_loss"), -1)
        self.assertEqual(page.category.findData("furnace_equivalent_mass"), -1)
        page.calculation_aids.click()
        self.assertEqual(page.category.findData("furnace_idle_loss"), -1)
        page.category.setCurrentIndex(page.category.findData("furnace_appendix_energy"))
        for key, value in {"unmetered_atmosphere": "是", "fuel_mode": "按质量计量"}.items():
            widget = page.widgets[key]
            widget.setCurrentIndex(widget.findData(value))
        for key, value in {"electricity": "100", "fuel_heat": "36000", "fuel_quantity": "2"}.items():
            page.widgets[key].setText(value)
        page.button.click()
        self.assertIn("129", page.result.text())
        page.calculation_aids.click()
        self.assertNotEqual(page.category.findData("furnace_idle_loss"), -1)

    def test_heat_treatment_uses_appendix_only_until_reported_weight_is_entered(self):
        window = self.window("GB/T 36561-2018")
        window.open_analysis(standard_code="GB/T 36561-2018")
        page = window.extended_page
        page.category.setCurrentIndex(page.category.findData("furnace_comparable_electric"))
        furnace = page.widgets["furnace"]
        furnace.setCurrentIndex(furnace.findData("罩式炉"))
        self.assertTrue(page.form.isRowVisible(page.field_rows["qualified_mass"]))
        self.assertFalse(page.form.isRowVisible(page.field_rows["workshop"]))
        page.widgets["qualified_mass"].setText("1")
        self.assertTrue(page.form.isRowVisible(page.field_rows["workshop"]))
        for key, item in {"process": "正火、退火、中温淬火", "workshop": "工具、模具专业生产厂或热处理专业厂"}.items():
            widget = page.widgets[key]
            widget.setCurrentIndex(widget.findData(item))
        for key, value in {"electricity": "330", "piece_size": "300", "loaded_volume_m3": "1", "work_zone_volume_m3": "2", "load_mass_kg": "50", "rated_load_mass_kg": "100"}.items():
            page.widgets[key].setText(value)
        page.button.click()
        self.assertTrue(page.result.text().startswith("一等"))
        self.assertIn("附录式(A.9)", page.result.text())
        self.assertIsNotNone(page.record_id)
        page.widgets["equivalent_mass"].setText("0.8")
        self.assertFalse(page.form.isRowVisible(page.field_rows["qualified_mass"]))
        page.button.click()
        self.assertTrue(page.result.text().startswith("三等"))
        self.assertIn("412.5", page.result.text())

    def test_unavailable_standard_keeps_another_standard_open(self):
        def missing(*_):
            raise OSError("internal missing pack path")

        with patch.dict(composition._STANDARD_FACTORIES, {"GB 19762-2025": ("pump", "SUPPORTED", missing)}):
            window = self.window(("GB19762", "GB20052"))
        window.open_analysis(standard_code="GB19762")
        notice = window.standards_page.list_status.text()
        self.assertIn("标准数据当前不可用", notice)
        self.assertNotIn("internal", notice)
        window.open_analysis(standard_code="GB20052")
        self.assertIs(window.device_analysis_page.pages.currentWidget(), window.transformer_analysis_page)

    def test_batch_history_is_accessible_without_import_service(self):
        window = self.window(())
        record = BatchRecordSnapshot(
            batch_record_id="previous-batch", standard_code="GB 20052-2024", device_type="transformer",
            sheet_name="变压器", evaluation_date="2026-11-01", source_workbook="/input/旧工作簿.xlsx",
            source_workbook_sha256="a" * 64, source_file_name="旧工作簿.xlsx",
            result_workbook="/output/旧结果.xlsx", result_workbook_sha256="b" * 64,
            output_file_name="旧结果.xlsx", template_id="test-template", template_version="V6.1",
            template_sha256="c" * 64, total_rows=1, evaluated_count=1, unevaluated_count=0,
            invalid_count=0, data_row_count=1, total_quantity=1, evaluated_quantity=1, summary={},
            app_version="test", canonical_version="test", numeric_profile_id="test",
            schema_version=1, created_at_utc="2026-11-01T10:00:00+00:00",
        )
        SqliteBatchRecordRepository(self.paths.records_db).append_batch_record(record)
        self.assertFalse(window.home_page.task_buttons[1].isEnabled())
        self.assertFalse(window.home_page.task_buttons[2].isEnabled())
        window.open_records()
        page = window.records_page
        self.assertTrue(page.batch_button.isEnabled())
        page.batch_button.click()
        self.assertEqual(page.batch_list.item(0, 0).text(), "旧工作簿.xlsx")
        page.batch_list.cellWidget(0, 5).click()
        self.assertIn("旧结果.xlsx", page.batch_detail.text())

    def test_unknown_device_uses_generic_snapshot_view_and_display_name(self):
        window = self.window("GB18613")
        saved = "2026-11-01T10:00:00+00:00"
        record = RecordSnapshot(
            record_id="previous-device", workspace_id=None, standard_code="GB 00000-2000",
            standard_version="2000", device_type="legacy_device", product_category="旧设备类别",
            rule_profile=None, as_of="2026-11-01", evaluation_status="SUCCESS", grade="1",
            ui_conclusion="1级", input_snapshot={"device_name": "旧型号 A1", "device_private_key": "hidden"},
            result_snapshot={"evaluation_status": "SUCCESS", "grade": "1", "explanation": "旧记录说明"},
            reference_snapshot={}, ruleset_version="test", calculator_version="test", numeric_profile_id="test",
            canonical_version="test", canonical_package_hash="test", result_contract_version="test",
            schema_version=1, created_at_utc=saved, finalized_at_utc=saved,
        )
        SqliteRecordRepository(self.paths.records_db).append_record(record)
        window.home_page.refresh()
        self.assertEqual(window.home_page.records.item(0, 0).text(), "旧型号 A1")
        window.open_records()
        page = window.records_page
        page.search.setText("旧型号")
        self.assertEqual(page.list.rowCount(), 1)
        page.list.cellWidget(0, page.list.columnCount() - 1).click()
        self.assertIn("旧记录说明", page.detail.text())
        self.assertIn("评价日期：2026-11-01", page.detail.text())
        self.assertIn("旧型号 A1", page.inputs_detail.text())
        self.assertNotIn("device_private_key", page.inputs_detail.text())

    def test_historical_standard_spelling_and_missing_attribute_on_all_record_views(self):
        window = self.window(())
        home, page = window.home_page, window.records_page
        missing = object()
        stored = "  原始结论  "
        cases = [
            (missing, stored), (None, stored), ("", stored),
            ("GB 19761—2020", stored), ("GB 19762-2024", stored),
            ("GB/T 19762-2025", stored), ("GB 19762-20250", stored),
            ("GB 19762-2025", "不在范围"), ("GB19762–2025", "不在范围"),
            ("  GB   19762 - 2025 ", "不在范围"), ("GB　19762－2025", "不在范围"),
            ("GB 19762—2025", "不在范围"),
        ]
        for code, expected in cases:
            with self.subTest(code=code):
                record = SimpleNamespace(
                    record_id="historical", product_category="旧设备类别", as_of="2026-11-01",
                    ui_conclusion=stored, evaluation_status="OUT_OF_STANDARD_SCOPE", grade=None,
                    input_snapshot={}, result_snapshot={"evaluation_status": "OUT_OF_STANDARD_SCOPE"},
                    reference_snapshot={}, canonical_version=None, canonical_package_hash=None,
                    finalized_at_utc="2026-11-01T10:00:00+00:00",
                )
                if code is not missing:
                    record.standard_code = code
                else:
                    record.device_type = "centrifugal_pump"
                original = deepcopy(vars(record))
                query_page = SimpleNamespace(total=1, offset=0, records=[record])
                # 旧版本只读查询端口，故意不提供任何保存或重新评价方法。
                history = SimpleNamespace(list_records=lambda limit: [record],
                                          search_records=lambda query: query_page,
                                          open_record=lambda record_id: record)
                with patch.object(home, "service", history), patch.object(page, "service", history):
                    home.refresh()
                    page._reload()
                    page.show_record(record.record_id)
                self.assertEqual(home.records.item(0, 2).text(), expected)
                self.assertEqual(page.list.item(0, 3).text(), expected)
                self.assertIn("评价结论：" + expected, page.detail.text().splitlines())
                self.assertEqual(vars(record), original)

    def test_device_keyword_search_only_enables_a_selected_page(self):
        from PySide6.QtWidgets import QWidget
        from equipeffi.presentation.qt.pages.transformer_analysis import DeviceAnalysisPage

        labels = ("离心泵", "变压器", "空压机", "工业锅炉", "鼓风机", "潜水电泵", "热泵热水机")
        options = [(name, name, QWidget()) for name in labels]
        page = DeviceAnalysisPage(options=options)
        self.addCleanup(page.close)
        selector = page.device_selector
        selector.setEditText("热水")
        self.assertFalse(page.pages.isEnabled())
        selector.completer().setCompletionPrefix("热水")
        self.assertEqual(selector.completer().currentCompletion(), "热泵热水机")
        selector.setCurrentIndex(selector.findText("热泵热水机"))
        self.assertTrue(page.pages.isEnabled())
        self.assertIs(page.pages.currentWidget(), options[-1][2])
