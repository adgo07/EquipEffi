"""锅炉薄表单：只经Application计算与保存。"""
from datetime import date
import logging
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QGroupBox, QComboBox
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.boiler_analysis_service import BoilerAnalysisRequest
from ..widgets.page_layout import page_gutter
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.form_fields import (ANALYSIS_FAILED, CORRECT_NUMBERS, INPUT_CHANGED, RECORD_SAVED, RECORD_SAVE_FAILED, VIEW_RECORD,
                                  REANALYZE_TIP, analysis_standard_row,
                                  field_caption, form_hint, standard_title,
                                  EMPTY_ANALYSIS_NOTICE, RECORD_NOTICE, field_form, field_row,
                                  selected_category, searchable_categories)
from ..widgets.numeric_input import numeric_field, validate_numeric_fields


class BoilerAnalysisPage(QWidget):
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
            "请按设计资料确认锅炉形式、燃料和燃烧方式，从检测报告读取热效率。\n"
            "收到基低位发热量以收到状态的燃料为基准。设计热效率请查对应燃料的锅炉设计资料。",
        ))
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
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
        self.category.currentTextChanged.connect(self._mark_stale)
        self._category_changed()

    def _mark_stale(self, *_):
        if self._last_result is not None:
            self.stale_label.show()
            self.view_record_button.hide()
            self.evaluate_button.setText("分析")
            self.evaluate_button.setToolTip("")

    def _category_changed(self, *_):
        retained = {k: w.text() for k, w in self.field_inputs.items() if k in {
            "device_name", "model", "location", "user_note"}}
        while self.form.rowCount():
            self.form.removeRow(0)
        self.field_inputs = {}
        self.field_errors = {}
        category = selected_category(self.category)
        c = next((c for c in self.service.input_contract.categories if c.category_id == category), None)
        fields = self.service.input_contract.visible_fields(category, {"qnet_kj_kg": "8000"})
        self._design_row = None
        self.evaluate_button.setEnabled(c is not None and c.category_id != "ORGANIC_HEAT_CARRIER")
        unsupported = c is not None and c.category_id == "ORGANIC_HEAT_CARRIER"
        self.record_notice.setVisible(not unsupported)
        if unsupported:
            self.form.addRow(form_hint("有机热载体锅炉尚未开放评价。当前仅可评价适用的水介质蒸汽锅炉和热水锅炉。"))
        elif fields:
            self.form.addRow(form_hint("请取同一燃料和试验工况的热效率与低位发热量。"))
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
                if f.unit:
                    numeric_field(widget, f.label, "positive" if f.field_id == "design_limit_pct" else "nonnegative")
                    widget.inputRejected.connect(self._mark_stale)
                widget.textChanged.connect(self._mark_stale)
            widget.setObjectName("boilerField_" + f.field_id)
            label = field_caption("安装位置" if f.field_id == "location" else f.label,
                                  f.unit, "必填" if f.required else "选填")
            if f.field_id == "design_limit_pct":
                label = field_caption("设计热效率下限", f.unit, "必填")
                widget.setToolTip("生物质锅炉的收到基低位发热量低于 8374 kJ/kg 时，采用对应燃料的设计热效率。")
            row_index = self.form.rowCount()
            field_row(self.form, label, widget)
            if f.field_id == "design_limit_pct":
                self._design_row = row_index
            if f.field_id == "qnet_kj_kg":
                widget.textChanged.connect(self._sync_design_field)
            self.field_inputs[f.field_id] = widget
            error = QLabel()
            error.setWordWrap(True)
            error.hide()
            self.form.addRow("", error)
            self.field_errors[f.field_id] = error
        self._sync_design_field()
        self._mark_stale()

    def _sync_design_field(self, *_):
        from ....application.services.boiler_analysis_service import boiler_requires_design_limit
        qnet = self.field_inputs.get("qnet_kj_kg")
        low = boiler_requires_design_limit(selected_category(self.category), qnet.text() if qnet else "")
        if self._design_row is not None:
            self.form.setRowVisible(self._design_row, low)
            self.form.setRowVisible(self._design_row + 1, low)
            design = self.field_inputs["design_limit_pct"]
            if not low:
                design.clear()
            design.setEnabled(low)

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
        if not validate_numeric_fields(w for w in self.field_inputs.values() if w.isEnabled()):
            self.conclusion.setText(CORRECT_NUMBERS)
            return None
        category = selected_category(self.category)
        values = {}
        for key, widget in self.field_inputs.items():
            if not widget.isEnabled():
                continue
            values[key] = widget.currentData() if isinstance(
                widget, QComboBox) else widget.text()
        if (category and not any(value and str(value).strip() for value in values.values())
                and any(field.required for field in self.service.input_contract.visible_fields(category, values))):
            self.conclusion.setText(EMPTY_ANALYSIS_NOTICE)
            return None
        values.update(category_id=category, input_contract_revision="boiler-input.v1")
        self.evaluate_button.setEnabled(False)
        self.evaluate_button.setText("分析中…")
        try:
            outcome = self.service.analyze_and_record(
                BoilerAnalysisRequest(values, date.today()))
        except Exception:
            logging.getLogger(__name__).exception("锅炉分析执行失败")
            self.conclusion.setText(ANALYSIS_FAILED)
            return None
        finally:
            self.evaluate_button.setEnabled(True)
            self.evaluate_button.setText("分析")
        result = outcome.result
        self._last_result = result
        self._last_outcome = outcome
        headline = result.ui_conclusion
        if (result.grade and result.minimum_limit.get("source_kind") == "OWNER_DESIGN_LIMIT"
                and result.minimum_limit.get("met") is False):
            headline += "，未达到设计限定值"
        self.conclusion.setText(headline)
        limits = "；".join(f"{key[-1]}级限值 {value['display_text']}%" for key, value in result.thresholds.items())
        self.explanation.setText("\n".join(text for text in (limits, result.explanation) if text))
        for key in (*result.missing_fields, *result.invalid_fields):
            if key in self.field_errors:
                self.field_errors[key].setText(
                    "请填写有效的" +
                    next(
                        f.label for f in self.service.input_contract.visible_fields(
                            values["category_id"], values) if f.field_id == key))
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
