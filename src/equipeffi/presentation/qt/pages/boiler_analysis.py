"""锅炉薄表单：只经Application计算与保存。"""
from datetime import date
import logging
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QGroupBox, QComboBox
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.batch_summary_formatter import with_conclusion_guidance
from ....application.services.boiler_analysis_service import (
    BoilerAnalysisRequest, boiler_requires_design_limit, boiler_result_headline,
)
from ..widgets.category_inputs import CategoryInputs
from ..widgets.page_layout import page_gutter
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.form_fields import (ANALYSIS_FAILED, CORRECT_NUMBERS, INPUT_CHANGED, RECORD_SAVED, RECORD_SAVE_FAILED, VIEW_RECORD,
                                  REANALYZE_TIP, analysis_standard_row,
                                  field_caption, form_hint, standard_title,
                                  EMPTY_ANALYSIS_NOTICE, RECORD_NOTICE, field_form, field_row,
                                  selected_category, searchable_categories, responsive_forms)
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
        standard_row = analysis_standard_row(title, "")
        self.standard_help = standard_row.itemAt(1).widget()
        outer.addLayout(standard_row)
        if overview.get("support_status") == "IMPLEMENTED":
            notice = QLabel("工业锅炉为测试支持，评价结果请人工复核。")
            notice.setWordWrap(True)
            outer.addWidget(notice)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        self.category_inputs = CategoryInputs()
        self.category = ChoiceComboBox()
        self.category.addItem("请选择或搜索类别，例如仅换热、余热回收", None)
        for c in service.input_contract.selectable_categories:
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

    def resizeEvent(self, event):
        if hasattr(self, "form"):
            responsive_forms([self.form], self.width())
        super().resizeEvent(event)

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
        c = next((c for c in self.service.input_contract.categories if c.category_id == category), None)
        fields = self.service.input_contract.visible_fields(category, include_conditional=True)
        self._design_row = None
        self.evaluate_button.setEnabled(c is not None)
        field_ids = {field.field_id for field in fields}
        organic = c is not None and c.form == "organic"
        if organic:
            # 仅换热没有等级，切换路径后不继续展示上一类型的等级。
            self.result_group.hide()
            guide = "从系统图或设计说明核对是否另有余热回收。铭牌或数据表中查额定介质出口压力（MPa）。"
            if "rated_capacity" in field_ids:
                guide += "额定热功率按 MW 填。"
        else:
            guide = "从铭牌查额定压力，蒸汽锅炉查额定蒸发量（t/h），热水锅炉查额定热功率（MW）。按设计资料核对燃料和燃烧方式。"
            if not c:
                guide += "\n有机热载体锅炉请查系统图，确认仅向有机热载体换热，还是另有余热回收。"
        if "qnet_kj_kg" in field_ids:
            guide += "\n收到基指燃料收到时的状态。发热量请查化验单，按 kJ/kg 填。"
        if "vdaf_pct" in field_ids:
            guide += "干燥无灰基指扣除水分和灰分后的基准。"
        if "design_limit_pct" in field_ids:
            guide += "需要设计热效率时，请查对应燃料的设计资料。"
        self.standard_help.set_content(guide)
        if c and c.heat == "design_only":
            self.form.addRow(form_hint("仅换热时只核对热效率是否达到设计热效率，不判能效等级。请核对两项效率的热值基准。"))
        elif "qnet_kj_kg" in field_ids:
            self.form.addRow(form_hint("从检测报告查热效率，从对应燃料的化验单查发热量等指标。"))
        elif c and c.heat in {"gas_condensing_lower", "gas_condensing_higher"}:
            basis = "高位" if c.basis == "HIGHER" else "低位"
            self.form.addRow(form_hint(f"请核对检测报告的发热量基准，本类别填{basis}热效率。"))
        elif "efficiency_pct" in field_ids:
            self.form.addRow(form_hint("从铭牌查额定参数，从对应工况的产品资料或检测报告查热效率。"))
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
                if f.field_id == "qnet_kj_kg":
                    widget.setPlaceholderText("查化验单 Qnet,v,ar，按 kJ/kg 填")
                elif f.field_id == "vdaf_pct":
                    widget.setPlaceholderText("查煤质化验单 Vdaf")
                elif f.field_id == "design_limit_pct":
                    widget.setPlaceholderText("查对应燃料的设计热效率")
                if f.unit:
                    numeric_field(widget, f.label, "positive" if f.field_id == "design_limit_pct" else "nonnegative")
                    widget.inputRejected.connect(self._mark_stale)
                widget.textChanged.connect(self._mark_stale)
            widget.setObjectName("boilerField_" + f.field_id)
            label = field_caption("安装位置" if f.field_id == "location" else f.label,
                                  f.unit, "必填" if f.required else "选填")
            if f.field_id == "design_limit_pct":
                if organic:
                    widget.setToolTip("按设计资料填写与热效率采用相同热值基准的设计值。")
                else:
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
        self.category_inputs.restore({k: w for k, w in self.field_inputs.items() if k not in retained})
        self._sync_design_field()
        self._mark_stale()

    def _sync_design_field(self, *_):
        if self._design_row is not None:
            qnet = self.field_inputs.get("qnet_kj_kg")
            required = boiler_requires_design_limit(selected_category(self.category), qnet.text() if qnet else "")
            self.form.setRowVisible(self._design_row, required)
            self.form.setRowVisible(self._design_row + 1, required)
            design = self.field_inputs["design_limit_pct"]
            if not required:
                design.clear()
            design.setEnabled(required)

    def _show_result(self):
        # 交叉条件既有等级又有限定值，能放下时把说明一起滚入视口。
        target = (self.result_group if self.result_group.height() + 24 <= self.scroll.viewport().height()
                  else self.conclusion)
        self.scroll.ensureWidgetVisible(target, 0, 12)

    def evaluate(self):
        self.result_group.show()
        QTimer.singleShot(0, self, self._show_result)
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
        values.update(category_id=category, input_contract_revision=self.service.input_contract.revision_for(category))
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
        self.conclusion.setText(boiler_result_headline(result.ui_conclusion, result.grade, result.minimum_limit))
        limits = "；".join(
            f"三级判定采用值 {value['display_text']}%" if value.get("source_kind") == "COMBINED_LIMIT"
            else f"{key[-1]}级限值 {value['display_text']}%"
            for key, value in result.thresholds.items()
        )
        explanation = "\n".join(text for text in (limits, result.explanation) if text)
        self.explanation.setText(with_conclusion_guidance(
            explanation, result.ui_conclusion, result.evaluation_status))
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
