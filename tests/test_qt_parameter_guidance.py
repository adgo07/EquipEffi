"""参数说明应按实际选中的标准与设备分支更新，不改动用户资料。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel

from equipeffi.composition import create_settings_runtime, create_standard_runtime
from equipeffi.infrastructure.persistence.app_data_paths import AppDataPaths
from equipeffi.infrastructure.runtime_logging import close_logging
from equipeffi.presentation.qt.shell import MainWindow
from equipeffi.presentation.qt.widgets.supplementary_info import SupplementaryInfo


class ParameterGuidanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = AppDataPaths(Path(directory.name))
        settings, logger = create_settings_runtime(paths=paths)
        self.addCleanup(close_logging, logger)
        self.runtime = create_standard_runtime(paths=paths, motor_candidate=True)
        self.window = MainWindow(settings, runtime=self.runtime)
        self.addCleanup(self.close_window)
        self.window.show()
        self.app.processEvents()

    def close_window(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def test_all_standard_guides_open_without_saving_or_changing_input(self):
        expected = {
            "GB 19762-2025": "最高效率点", "GB 20052-2024": "每对绕组",
            "GB 18613-2020": "N 设计", "GB 30254-2024": "IC611", "GB 30253-2024": "永磁同步",
            "GB 19153-2019": "表压", "GB 24500-2020": "额定蒸发量",
            "GB 19761-2020": "轮毂比", "GB 28381-2026": "保证点",
            "GB 32030-2022": "规定机组效率", "GB/T 36561-2018": "合格工件",
            "GB 19576-2019": "名义制冷量", "GB 37479-2019": "全新风",
            "GB 21454-2021": "EERmin", "GB 29541-2013": "供货清单", "GB 19577-2024": "辅助电加热",
        }
        self.assertEqual(set(expected), {c.display_code for c in self.runtime.capabilities if c.available})
        for index, (code, term) in enumerate(expected.items()):
            with self.subTest(code=code):
                self.window.open_analysis(standard_code=code)
                self.app.processEvents()
                page = self.window.device_analysis_page.pages.currentWidget()
                info, = [w for w in page.findChildren(SupplementaryInfo) if w.isVisible()]
                self.assertEqual(info.toggle_button.text(), "参数怎么填")
                self.assertEqual(info.toggle_button.accessibleName(), "参数怎么填")
                self.assertIn(term, info.content.text())
                self.assertTrue(info.popup.isHidden())
                if page is self.window.analysis_page:
                    page.point_inputs["QBEP"].setText("123.45678901234567890")
                if index % 2:
                    QTest.mouseClick(info.toggle_button, Qt.MouseButton.LeftButton)
                else:
                    QTest.keyClick(info.toggle_button, Qt.Key.Key_Space)
                self.app.processEvents()
                self.assertTrue(info.popup.isVisible())
                self.assertTrue(info.popup.screen().availableGeometry().contains(info.popup.geometry()))
                QTest.keyClick(info.close_button, Qt.Key.Key_Escape)
                self.assertTrue(info.popup.isHidden())
                if page is self.window.analysis_page:
                    self.assertEqual(page.point_inputs["QBEP"].text(), "123.45678901234567890")
                    self.assertEqual(page.point_inputs["HBEP"].text(), "")
        self.assertEqual(self.runtime.records.search_records().total, 0)

    def test_local_pdf_is_explicit_and_never_becomes_calculation_input(self):
        from unittest.mock import patch
        self.window.open_standards()
        page = self.window.standards_page
        page.open_detail(0)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "local.pdf"
            path.touch()
            with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName",
                       side_effect=[("", ""), (str(path), "")]), patch(
                       "PySide6.QtGui.QDesktopServices.openUrl") as opened:
                page.local_pdf_button.click()
                opened.assert_not_called()
                page.local_pdf_button.click()
                self.assertTrue(path.samefile(opened.call_args.args[0].toLocalFile()))
        self.assertEqual(self.runtime.records.search_records().total, 0)

    def test_catalog_explains_all_enabled_standards(self):
        self.window.open_standards()
        page = self.window.standards_page
        self.assertEqual(page.table.rowCount(), 16)
        for row in range(page.table.rowCount()):
            page.open_detail(row)
            self.assertTrue(page.section_labels[2].text().strip(), page.standard_code)
            page.show_list()

    def test_category_values_are_local_to_each_branch(self):
        cases = (("GB 24500-2020", self.window.boiler_analysis_page,
                  "steam_electric", "steam_biomass", "efficiency_pct", "88"),
                 ("GB 19153-2019", self.window.compressor_analysis_page,
                  "oil_injected_rotary", "variable_speed_oil_injected_rotary",
                  "specific_power_kw_per_m3_min", "5.8"))
        for code, page, first, other, key, value in cases:
            with self.subTest(code=code):
                self.window.open_analysis(standard_code=code)
                page.category.setCurrentIndex(page.category.findData(first))
                page.field_inputs[key].setText(value)
                page.category.setCurrentIndex(page.category.findData(other))
                self.assertEqual(page.field_inputs[key].text(), "")
                page.category.setCurrentIndex(page.category.findData(first))
                self.assertEqual(page.field_inputs[key].text(), value)

    def test_boiler_only_requests_applicable_materials(self):
        self.window.open_analysis(standard_code="GB 24500-2020")
        page = self.window.boiler_analysis_page
        for category, expected, excluded in (
                ("steam_layer_coal", "干燥无灰基", "设计热效率"),
                ("steam_biomass", "设计热效率", "干燥无灰基"),
                ("steam_electric", "额定参数", "低位发热量"),
                ("steam_gas_condensing_higher", "高位热效率", "低位发热量"),
                ("steam_gas_condensing_lower", "低位热效率", "高位热效率")):
            with self.subTest(category=category):
                page.category.setCurrentIndex(page.category.findData(category))
                self.app.processEvents()
                text = page.standard_help.content.text() + "".join(
                    w.text() for w in page.fields_group.findChildren(QLabel) if w.isVisible())
                self.assertIn(expected, text)
                self.assertNotIn(excluded, text)

    def test_compressor_hint_matches_selected_metric(self):
        self.window.open_analysis(standard_code="GB 19153-2019")
        page = self.window.compressor_analysis_page
        for category, metric in (("variable_speed_oil_injected_rotary", "有效综合比功率"),
                                 ("oil_injected_rotary", "有效机组比功率")):
            with self.subTest(category=category):
                page.category.setCurrentIndex(page.category.findData(category))
                self.assertIn(metric, page.field_inputs["specific_power_kw_per_m3_min"].placeholderText())

    def test_climate_input_captions_preserve_power_basis(self):
        page = self.window.extended_page
        for code, inputs, key, qualifier in (
                ("GB 37479-2019", dict(category="全新风机组 / 风冷式 / 小焓差",
                                      static_pressure_pa="25", cooling_capacity_w="4500"),
                 "eer_cooling_input_w", "按规定修正"),
                ("GB 21454-2021", dict(category="水冷 / 地下水式", water_cooling_mode="单冷型"),
                 "cooling_input_w", "按规定修正"),
                ("GB 29541-2013", dict(heat_source="空气源", unit_type="普通型",
                                      heating_method="静态加热", heating_capacity_kw="10"),
                 "heating_input_kw", "按规定含水泵"),
                ("GB 19577-2024", dict(category="低环境温度空气源 / 地板采暖型", heating_capacity_kw="30"),
                 "low_temperature_input_kw", "不含辅助电加热")):
            with self.subTest(code=code):
                self.window.open_analysis(standard_code=code)
                for field, value in inputs.items():
                    control = page.widgets[field]
                    if isinstance(control, QComboBox):
                        control.setCurrentIndex(control.findData(value))
                    else:
                        control.setText(value)
                self.app.processEvents()
                self.assertTrue(page.form.isRowVisible(page.field_rows[key]))
                self.assertIn(qualifier, page.form.labelForField(page.field_rows[key]).text())
