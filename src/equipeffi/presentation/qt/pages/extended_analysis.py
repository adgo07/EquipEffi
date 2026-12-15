"""按当前设备类别显示字段。"""
from datetime import date
import logging
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QComboBox, QLineEdit, QLabel,
                               QPushButton, QScrollArea, QGroupBox)
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.batch_summary_formatter import display_explanation, with_conclusion_guidance
from ....application.services.extended_analysis import ExtendedRecordSaveError, ExtendedRequest
from ..widgets.form_fields import evaluating
from ..widgets.category_inputs import CategoryInputs
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.collapsible import CollapsibleSection
from ..widgets.form_fields import (
    ANALYSIS_FAILED, CHOOSE_CATEGORY, CORRECT_NUMBERS, EMPTY_ANALYSIS_NOTICE, INPUT_CHANGED,
    REANALYZE_TIP, RECORD_NOTICE, RECORD_SAVED, RECORD_SAVE_FAILED, VIEW_RECORD,
    analysis_standard_row, device_identity_fields, device_identity_values, field_form, form_hint,
    searchable_categories, selected_category, short_choice_control, standard_title,
)
from .extended_analysis_text import (
    BLOWER, CHOICE_LABELS, FAN, FIELD_HELP, FURNACE, PUMP, TAKE_DATA, format_caption, term_help,
)
from ..widgets.numeric_input import numeric_container, numeric_field, validate_numeric_fields


_FAN_REPORT_FIELDS = {
    "fan_inlet_stagnation_pressure_pa", "fan_outlet_stagnation_pressure_pa",
    "fan_peak_absolute_pa", "fan_stagnation_kelvin", "fan_gas_constant",
    "fan_peak_kappa", "fan_rotor_kw",
}


def _chiller_type_group(label):
    if label.startswith("饱和蒸汽压力"):
        return "蒸汽型机组"
    return label.split("/", 1)[0].strip()


class ExtendedAnalysisPage(QWidget):
    def __init__(self, service, navigator):
        super().__init__()
        self.service = service
        self.navigator = navigator
        layout = QVBoxLayout(self)
        self.widgets = {}
        self.field_rows = {}
        self.field_forms = {}
        self.field_definitions = {}
        self.category_inputs = CategoryInputs()
        self.category = ChoiceComboBox()
        self.standard_code = None
        self.calculation_aids = QPushButton("资料辅助计算")
        self.calculation_aids.setCheckable(True)
        self.calculation_aids.toggled.connect(self.populate_categories)
        self.standard_title = QLabel()
        self.standard_row = analysis_standard_row(self.standard_title, "")
        self.standard_help = self.standard_row.itemAt(1).widget()
        layout.addLayout(self.standard_row)
        self.lifecycle = form_hint("")
        self.lifecycle.hide()
        layout.addWidget(self.lifecycle)
        self.category_label = QLabel("设备类别")
        self.category_label.setBuddy(self.category)
        layout.addWidget(self.category_label)
        layout.addWidget(self.category)
        layout.addWidget(self.calculation_aids)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        identity, self.identity_inputs = device_identity_fields(self._mark_stale)
        body_layout.addWidget(identity)
        self.parameters = QGroupBox("设备参数")
        self.form = field_form(self.parameters)
        body_layout.addWidget(self.parameters)
        self.fan_report = CollapsibleSection("试验报告与辅助计算参数")
        report = QWidget()
        self.fan_report_form = field_form(report)
        self.fan_report.set_content(report)
        body_layout.addWidget(self.fan_report)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.result_group = QGroupBox("分析结果")
        result_layout = QVBoxLayout(self.result_group)
        self.stale = form_hint(INPUT_CHANGED)
        self.stale.setProperty("warning", True)
        self.stale.hide()
        result_layout.addWidget(self.stale)
        self.result = form_hint("")
        result_layout.addWidget(self.result)
        self.result_group.hide()
        body_layout.addWidget(self.result_group)
        body_layout.addStretch()
        self.record_notice = QLabel(RECORD_NOTICE)
        self.record_notice.setWordWrap(True)
        layout.addWidget(self.record_notice)
        self.button = QPushButton("分析")
        self.button.setProperty("primary", True)
        self.button.clicked.connect(self.evaluate)
        layout.addWidget(self.button)
        self.record_id = None
        self.record = QPushButton(VIEW_RECORD)
        self.record.hide()
        self.record.clicked.connect(lambda: navigator.open_records(record_id=self.record_id))
        layout.addWidget(self.record)
        self.category.currentIndexChanged.connect(self.rebuild)

    def select_standard(self, code):
        self.standard_code = code
        with QSignalBlocker(self.calculation_aids):
            self.calculation_aids.setChecked(False)
        self.calculation_aids.setVisible(any(
            spec["standard"] == code and spec.get("calculation_aid")
            for spec in self.service.profiles.values()
        ))
        self.populate_categories()
        overview = next(row for row in self.service.standard_overviews() if row["standard_code"] == code)
        support = STANDARD_SUPPORT_LABELS.get(overview["support_status"], "未开放")
        self.standard_title.setText(standard_title(code, overview["standard_name"], support))
        self.standard_help.set_content(term_help(code))
        self.lifecycle.setText("该标准尚未实施，可按所选版本评价。")
        self.lifecycle.setVisible(date.today().isoformat() < overview["effective_date"])

    def populate_categories(self, *_):
        show_aids = self.calculation_aids.isChecked()
        self.calculation_aids.setText("返回评价" if show_aids else "资料辅助计算")
        self.calculation_aids.setToolTip("计算折合重量或统计期耗能量，供填报资料使用。")
        profiles = [(key, spec) for key, spec in self.service.profiles.items()
                    if spec["standard"] == self.standard_code and bool(spec.get("calculation_aid")) == show_aids]
        several = len(profiles) > 1
        project = "计算项目" if show_aids else "评价项目" if self.standard_code == FURNACE else "设备类别"
        with QSignalBlocker(self.category):
            self.category.clear()
            if several:
                self.category.addItem(f"请选择{project}…", None)
            for key, spec in profiles:
                self.category.addItem(spec["label"].replace("（表1、2）", "").replace("（附录A）", ""), key)
        self.category.setVisible(several)
        self.category_label.setVisible(several)
        self.category_label.setText(project)
        self.rebuild()

    def clear_result(self, *_):
        self.record_id = None
        self.result.clear()
        self.result_group.hide()
        self.stale.hide()
        self.reset_actions()

    def reset_actions(self):
        self.record_id = None
        self.record.hide()
        self.button.setText("分析")
        self.button.setToolTip("")

    def rebuild(self, *_):
        self.category_inputs.switch(self.category.currentData(), self.widgets)
        self.clear_result()
        for form in (self.form, self.fan_report_form):
            while form.rowCount():
                form.removeRow(0)
        self.widgets = {}
        self.field_rows = {}
        self.field_forms = {}
        self.field_definitions = {}
        self.fan_report.set_expanded(False)
        category = self.category.currentData()
        spec = self.service.profiles.get(category)
        code = self.standard_code
        self.parameters.setVisible(spec is not None)
        is_fan = code == FAN
        if spec:
            hint = TAKE_DATA.get(code, "按铭牌或检测报告选择型式，按页面单位录入同一工况的数据。")
            if is_fan and category != "axial_fan":
                hint += " 无风机压力报告值时，可在「试验报告与辅助计算参数」填写同基准的进、出口滞止压力。"
            if code == BLOWER and category in {"blower_mechanical", "blower_axial", "blower_suspended"}:
                hint += " 适用范围核对需提供排气表压、整机压比或成对的进、排气绝对全压力。"
            if code == PUMP:
                hint += " 按所选基准效率来源补资料；原始报告有基准效率时可直接填写。"
            if spec.get("calculation_aid"):
                hint = "根据现场台账计算填报所需的资料。"
            self.form.addRow(form_hint(hint))
            for key, label, unit, choices in spec["fields"]:
                if choices:
                    widget = ChoiceComboBox()
                    widget.addItem("请选择", "")
                    for value in choices:
                        widget.addItem(CHOICE_LABELS.get(value, value), value)
                    if len(choices) >= 7:
                        searchable_categories(widget)
                        widget.lineEdit().setPlaceholderText("输入关键词搜索并选择")
                        if self.standard_code == "GB 19577-2024" and key == "category":
                            self._add_chiller_filter(widget, choices)
                        widget.currentTextChanged.connect(self.refresh_fields)
                    else:
                        widget.currentIndexChanged.connect(self.refresh_fields)
                else:
                    widget = QLineEdit()
                    widget.textChanged.connect(self.refresh_fields)
                widget.setObjectName(f"extendedField_{key}")
                control = short_choice_control(widget, label) if choices else widget
                if key == "rated_power" and isinstance(widget, QLineEdit):
                    control = numeric_container(numeric_field(widget, label))
                    widget.inputRejected.connect(self._mark_stale)
                if hint := FIELD_HELP.get(key):
                    widget.setToolTip(hint)
                    widget.setAccessibleDescription(hint)
                caption = QLabel()
                caption.setToolTip(widget.toolTip())
                caption.setWordWrap(True)
                caption.setBuddy(widget)
                form = self.fan_report_form if is_fan and key in _FAN_REPORT_FIELDS else self.form
                form.addRow(caption, control)
                if choices and control is not widget:
                    caption.setBuddy(control.focusProxy())
                self.field_definitions[key] = (label, unit)
                self.field_rows[key] = control
                self.field_forms[key] = form
                self.widgets[key] = widget
        self.fan_report.setVisible(self.fan_report_form.rowCount() > 0)
        self.category_inputs.restore(self.widgets)
        self.semantic_labels = dict(spec["field_labels"](self.input_values())) if spec and "field_labels" in spec else {}
        self.refresh_fields()

    def _add_chiller_filter(self, category, choices):
        families = ChoiceComboBox()
        families.setObjectName("chillerTypeFilter")
        families.addItem("全部产品型式", None)
        for family in dict.fromkeys(map(_chiller_type_group, choices)):
            families.addItem(family, family)
        filter_label = QLabel("按设备型式筛选")
        filter_label.setBuddy(families)
        self.form.addRow(filter_label, families)

        def filter_choices():
            selected = selected_category(category)
            family = families.currentData()
            with QSignalBlocker(category):
                category.clear()
                category.addItem("请选择", "")
                for value in choices:
                    if family is None or _chiller_type_group(value) == family or value == selected:
                        category.addItem(value, value)
                category.setCurrentIndex(max(0, category.findData(selected)))
            self.refresh_fields()

        families.currentIndexChanged.connect(filter_choices)

    def _mark_stale(self, *_):
        if self.result_group.isVisible():
            self.stale.show()
        self.reset_actions()

    def refresh_fields(self, *_):
        self._mark_stale()
        profile_id = self.category.currentData()
        if profile_id is None:
            return
        profile = self.service.profiles[profile_id]
        values = self.input_values()
        labels = profile["field_labels"](values) if "field_labels" in profile else {}
        for key, label in labels.items():
            widget = self.widgets[key]
            previous = self.semantic_labels.get(key)
            if label != previous and isinstance(widget, QLineEdit):
                with QSignalBlocker(widget):
                    widget.clear()
                    values[key] = ""
        self.semantic_labels.update(labels)
        keys = set(profile["visible_fields"](values)) if "visible_fields" in profile else values.keys()
        alternatives = profile["point_input_alternatives"](values) if "point_input_alternatives" in profile else {}
        for key, row in self.field_rows.items():
            form = self.field_forms[key]
            form.setRowVisible(row, key in keys)
            name, unit = self.field_definitions[key]
            if key in labels:
                name = labels[key]
                if self.standard_code == FAN and "（" in name:
                    name, unit = name.rstrip("）").split("（", 1)
            text = format_caption(profile_id, key, name, unit, values, alternatives)
            caption = form.labelForField(row)
            caption.setText(text)
            self.widgets[key].setAccessibleName(text)
        self.fan_report.setVisible(any(key in keys and form is self.fan_report_form
                                       for key, form in self.field_forms.items()))

    def input_values(self):
        return {key: (selected_category(w) or "") if isinstance(w, QComboBox) else w.text()
                for key, w in self.widgets.items()}

    def evaluate(self):
        self.clear_result()
        self.result_group.show()
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.result_group, 0, 12))
        if self.category.currentData() is None:
            name = self.category_label.text()
            self.result.setText(CHOOSE_CATEGORY if name == "设备类别" else f"请先选择{name}。")
            return
        visible = {key for key, row in self.field_rows.items() if self.field_forms[key].isRowVisible(row)}
        if not validate_numeric_fields(widget for key, widget in self.widgets.items() if key in visible):
            self.result.setText(CORRECT_NUMBERS)
            return
        inputs = {key: value for key, value in self.input_values().items() if key in visible}
        identity = device_identity_values(self.identity_inputs)
        if visible and not identity and not any(value.strip() for value in inputs.values()):
            self.result.setText(EMPTY_ANALYSIS_NOTICE)
            return
        inputs.update(identity)
        inputs["category_id"] = self.category.currentData()
        try:
            with evaluating(self.button):
                result, self.record_id = self.service.analyze_and_record(ExtendedRequest(inputs, date.today()))
        except ExtendedRecordSaveError as error:
            logging.getLogger(__name__).exception("历史记录保存失败")
            result = error.result
            self.show_result(result, RECORD_SAVE_FAILED)
            return
        except Exception:
            logging.getLogger(__name__).exception("评价失败")
            self.result.setText(ANALYSIS_FAILED)
            return
        self.show_result(result, RECORD_SAVED if self.record_id else "本次未形成可保存的正式结论。")
        if self.record_id:
            self.record.show()
            self.button.setText("再次分析")
            self.button.setToolTip(REANALYZE_TIP)

    def show_result(self, result, record_status):
        explanation = display_explanation(result.explanation)
        explanation = with_conclusion_guidance(explanation, result.ui_conclusion, result.evaluation_status)
        self.result.setText("\n".join((result.ui_conclusion, explanation, record_status)))
