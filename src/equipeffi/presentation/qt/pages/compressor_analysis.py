"""空压机薄表单：只经Application计算与保存。"""
from datetime import date
import logging
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QGroupBox, QComboBox
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.batch_summary_formatter import with_conclusion_guidance
from ....application.services.compressor_analysis_service import CompressorAnalysisRequest
from ..widgets.category_inputs import CategoryInputs
from ..widgets.page_layout import page_gutter
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.form_fields import (ANALYSIS_FAILED, CORRECT_NUMBERS, INPUT_CHANGED, RECORD_SAVED, RECORD_SAVE_FAILED, VIEW_RECORD,
                                  REANALYZE_TIP, analysis_standard_row,
                                  field_caption, form_hint, standard_title,
                                  EMPTY_ANALYSIS_NOTICE, RECORD_NOTICE, field_form, field_row,
                                  selected_category, searchable_categories)
from ..widgets.numeric_input import numeric_field, validate_numeric_fields


class CompressorAnalysisPage(QWidget):
    def __init__(self, service, parent=None, *, navigator=None):
        super().__init__(parent)
        self.service, self.navigator = service, navigator
        self.field_inputs = {}
        self.field_errors = {}
        self.last_saved_record_id = None
        self._last_result = None
        self._last_outcome = None
        outer = QVBoxLayout(self)
        page_gutter(outer)
        overview = service.standard_overview()
        state = STANDARD_SUPPORT_LABELS.get(overview.get("support_status"), "未开放")
        title = QLabel(standard_title(overview["standard_code"], overview["name"], state))
        outer.addLayout(analysis_standard_row(
            title,
            "在说明书中核对压缩方式与润滑方式。机组输入功率指设备用电功率，电机输出功率指轴上机械功率。\n"
            "表压指以当地大气压为零点的压力。比功率表示提供单位流量所需的功率。"
            "请查性能表或检测报告中与页面名称相同的指标，不要用铭牌电机功率除以排气量。\n"
            "容积流量可按铭牌或性能表登记，仅供记录。",
        ))
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        self.category_inputs = CategoryInputs()
        self.category = ChoiceComboBox()
        self.category.addItem("请选择设备类别…", None)
        for c in service.input_contract.categories:
            self.category.addItem(c.label, c.category_id)
        searchable_categories(self.category)
        category_label = QLabel("设备类别")
        category_label.setBuddy(self.category)
        layout.addWidget(category_label)
        layout.addWidget(self.category)
        self.fields_group = QGroupBox("设备参数")
        self.form = field_form(self.fields_group)
        layout.addWidget(self.fields_group)
        self.record_notice = QLabel(RECORD_NOTICE)
        self.record_notice.setWordWrap(True)
        self.evaluate_button = QPushButton("分析")
        self.evaluate_button.setProperty("primary", True)
        self.evaluate_button.clicked.connect(self.evaluate)
        self.conclusion = QLabel()
        self.conclusion.setWordWrap(True)
        self.conclusion.setProperty("coreResult", True)
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        self.record_label = QLabel()
        self.record_label.setWordWrap(True)
        self.stale_label = QLabel(INPUT_CHANGED)
        self.stale_label.hide()
        self.view_record_button = QPushButton(VIEW_RECORD)
        self.view_record_button.hide()
        self.view_record_button.clicked.connect(lambda: self.navigator.open_records(
            record_id=self.last_saved_record_id) if self.navigator and self.last_saved_record_id else None)
        self.result_group = QGroupBox("分析结果")
        self.result_group.hide()
        result_layout = QVBoxLayout(self.result_group)
        for widget in (self.stale_label, self.conclusion,
                       self.explanation, self.record_label, self.view_record_button):
            result_layout.addWidget(widget)
        layout.addWidget(self.result_group)
        layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.record_notice)
        outer.addWidget(self.evaluate_button)
        self.category.currentIndexChanged.connect(self._category_changed)
        self._category_changed()

    def _mark_stale(self, *_):
        if self._last_result is not None:
            self.stale_label.show()
            self.view_record_button.hide()
            self.evaluate_button.setText("分析")
            self.evaluate_button.setToolTip("")

    def _category_changed(self, *_):
        self.category_inputs.switch(selected_category(self.category), self.field_inputs)
        retained = {k: w.text() for k, w in self.field_inputs.items() if k in {
            "device_name", "model", "location", "user_note"}}
        while self.form.rowCount():
            self.form.removeRow(0)
        self.field_inputs = {}
        self.field_errors = {}
        category = selected_category(self.category)
        fields = self.service.input_contract.visible_fields(category)
        power = next((f for f in fields if f.field_id == "specific_power_kw_per_m3_min"), None)
        if power:
            self.form.addRow(form_hint(f"请从性能表或检测报告取同一额定排气压力下的{power.label}。"))
        for f in fields:
            options = self.service.input_contract.options(category, f.field_id)
            if options:
                widget = ChoiceComboBox()
                widget.addItem("请选择…", None)
                for value, label in options:
                    widget.addItem(label, value)
                widget.currentIndexChanged.connect(self._mark_stale)
            else:
                widget = QLineEdit()
                widget.setText(retained.get(f.field_id, ""))
                if f.field_id == "specific_power_kw_per_m3_min":
                    widget.setPlaceholderText(f"填报告中的{f.label}")
                elif f.field_id == "volume_flow_m3_min":
                    widget.setPlaceholderText("按铭牌或性能表登记")
                if f.unit:
                    numeric_field(widget, f.label, "positive")
                    widget.inputRejected.connect(self._mark_stale)
                widget.textChanged.connect(self._mark_stale)
            widget.setObjectName("compressorField_" + f.field_id)
            label = field_caption("安装位置" if f.field_id == "location" else f.label,
                                  f.unit, "必填" if f.required else "选填")
            field_row(self.form, label, widget)
            self.field_inputs[f.field_id] = widget
            error = QLabel()
            error.setWordWrap(True)
            error.hide()
            self.form.addRow("", error)
            self.field_errors[f.field_id] = error
        self.category_inputs.restore({k: w for k, w in self.field_inputs.items() if k not in retained})
        self._mark_stale()

    def evaluate(self):
        self.result_group.show()
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.conclusion, 0, 12))
        self.view_record_button.hide()
        self.stale_label.hide()
        self.record_label.clear()
        self.explanation.clear()
        self.evaluate_button.setText("分析")
        self.evaluate_button.setToolTip("")
        self.last_saved_record_id = None
        self._last_result = None
        self._last_outcome = None
        self.conclusion.clear()
        for label in self.field_errors.values():
            label.hide()
        if not validate_numeric_fields(self.field_inputs.values()):
            self.conclusion.setText(CORRECT_NUMBERS)
            return None
        category = selected_category(self.category)
        values = {}
        for key, widget in self.field_inputs.items():
            values[key] = widget.currentData() if isinstance(
                widget, QComboBox) else widget.text()
        if (category and not any(value and str(value).strip() for value in values.values())
                and any(field.required for field in self.service.input_contract.visible_fields(category))):
            self.conclusion.setText(EMPTY_ANALYSIS_NOTICE)
            return None
        values.update(category_id=category, input_contract_revision="compressor-input.v1")
        self.evaluate_button.setEnabled(False)
        self.evaluate_button.setText("分析中…")
        try:
            outcome = self.service.analyze_and_record(
                CompressorAnalysisRequest(values, date.today()))
        except Exception:
            logging.getLogger(__name__).exception("空压机分析执行失败")
            self.conclusion.setText(ANALYSIS_FAILED)
            return None
        finally:
            self.evaluate_button.setEnabled(True)
            self.evaluate_button.setText("分析")
        result = outcome.result
        self._last_result = result
        self._last_outcome = outcome
        self.conclusion.setText(result.ui_conclusion)
        self.explanation.setText(with_conclusion_guidance(
            result.explanation, result.ui_conclusion, result.evaluation_status))
        for key in (*result.missing_fields, *result.invalid_fields):
            if key in self.field_errors:
                self.field_errors[key].setText(
                    "请填写有效的" +
                    next(
                        f.label for f in self.service.input_contract.visible_fields(
                            values["category_id"]) if f.field_id == key))
                self.field_errors[key].show()
        if outcome.record_status == "SAVED":
            self.last_saved_record_id = outcome.record.record_id
            self.view_record_button.setVisible(self.navigator is not None)
            self.record_label.setText(RECORD_SAVED)
            self.evaluate_button.setText("再次分析")
            self.evaluate_button.setToolTip(REANALYZE_TIP)
        elif outcome.record_status == "SAVE_FAILED":
            self.record_label.setText(RECORD_SAVE_FAILED)
        return result
