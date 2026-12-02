"""按当前设备类别显示字段。"""
from datetime import date
import logging
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QComboBox, QLineEdit, QLabel,
                               QPushButton, QScrollArea)
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.extended_analysis import ExtendedRecordSaveError, ExtendedRequest
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.collapsible import CollapsibleSection
from ..widgets.form_fields import (EMPTY_ANALYSIS_NOTICE, RECORD_NOTICE, device_identity_fields,
                                  device_identity_values, field_form, searchable_categories,
                                  selected_category, short_choice_control)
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
        self.category = ChoiceComboBox()
        self.standard_code = None
        self.calculation_aids = QPushButton("资料辅助计算")
        self.calculation_aids.setCheckable(True)
        self.calculation_aids.toggled.connect(self.populate_categories)
        self.lifecycle = QLabel()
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
        identity, self.identity_inputs = device_identity_fields(self.clear_result)
        body_layout.addWidget(identity)
        parameters = QWidget()
        self.form = field_form(parameters)
        body_layout.addWidget(parameters)
        self.fan_report = CollapsibleSection("试验报告与辅助计算参数")
        report = QWidget()
        self.fan_report_form = field_form(report)
        self.fan_report.set_content(report)
        body_layout.addWidget(self.fan_report)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.result = QLabel()
        self.result.hide()
        self.result.setWordWrap(True)
        body_layout.addWidget(self.result)
        body_layout.addStretch()
        self.record_notice = QLabel(RECORD_NOTICE)
        self.record_notice.setWordWrap(True)
        layout.addWidget(self.record_notice)
        self.button = QPushButton("分析")
        self.button.setProperty("primary", True)
        self.button.clicked.connect(self.evaluate)
        layout.addWidget(self.button)
        self.record_id = None
        self.record = QPushButton("查看本次记录")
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
        self.lifecycle.setText(code + " · " + support + (" · 该标准尚未实施" if date.today().isoformat() < overview["effective_date"] else ""))

    def populate_categories(self, *_):
        show_aids = self.calculation_aids.isChecked()
        self.calculation_aids.setText("返回分项评价" if show_aids else "资料辅助计算")
        with QSignalBlocker(self.category):
            self.category.clear()
            for key, spec in self.service.profiles.items():
                if spec["standard"] == self.standard_code and bool(spec.get("calculation_aid")) == show_aids:
                    self.category.addItem(spec["label"], key)
        self.rebuild()
        several = self.category.count() > 1
        self.category.setVisible(several)
        self.category_label.setVisible(several)
        self.category_label.setText("计算项目" if show_aids else
                                    "评价项目" if self.standard_code == "GB/T 36561-2018" else "设备类别")

    def clear_result(self, *_):
        self.record_id = None
        self.result.clear()
        self.result.hide()
        self.record.hide()

    def rebuild(self, *_):
        self.clear_result()
        for form in (self.form, self.fan_report_form):
            while form.rowCount():
                form.removeRow(0)
        self.widgets = {}
        self.field_rows = {}
        self.field_forms = {}
        self.fan_report.set_expanded(False)
        spec = self.service.profiles.get(self.category.currentData())
        is_fan = self.standard_code == "GB 19761-2020"
        if is_fan and spec and any(key == "fan_total_pressure_pa" for key, *_ in spec["fields"]):
            hint = QLabel("有风机压力可直接填写，也可在下方填写同基准的进、出口滞止压力，由软件计算。")
            hint.setWordWrap(True)
            self.form.addRow(hint)
        if spec:
            for key, label, unit, choices in spec["fields"]:
                if choices:
                    widget = ChoiceComboBox()
                    widget.addItem("请选择", "")
                    for value in choices:
                        widget.addItem(value, value)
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
                caption = QLabel(label + (f"（{unit}）" if unit else ""))
                caption.setWordWrap(True)
                caption.setBuddy(widget)
                widget.setAccessibleName(caption.text())
                form = self.fan_report_form if is_fan and key in _FAN_REPORT_FIELDS else self.form
                form.addRow(caption, control)
                if choices and control is not widget:
                    caption.setBuddy(control.focusProxy())
                self.field_rows[key] = control
                self.field_forms[key] = form
                self.widgets[key] = widget
        self.fan_report.setVisible(self.fan_report_form.rowCount() > 0)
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

    def refresh_fields(self, *_):
        self.clear_result()
        profile = self.service.profiles.get(self.category.currentData(), {})
        visible = profile.get("visible_fields")
        if visible:
            values = self.input_values()
            if field_labels := profile.get("field_labels"):
                for key, label in field_labels(values).items():
                    widget = self.widgets[key]
                    caption = self.field_forms[key].labelForField(self.field_rows[key])
                    if caption.text() != label:
                        if isinstance(widget, QLineEdit):
                            with QSignalBlocker(widget):
                                widget.clear()
                                values[key] = ""
                        caption.setText(label)
                        widget.setAccessibleName(label)
            keys = set(visible(values))
            for key, row in self.field_rows.items():
                self.field_forms[key].setRowVisible(row, key in keys)
            self.fan_report.setVisible(any(key in keys and form is self.fan_report_form
                                           for key, form in self.field_forms.items()))

    def input_values(self):
        return {key: (selected_category(w) or "") if isinstance(w, QComboBox) else w.text()
                for key, w in self.widgets.items()}

    def evaluate(self):
        self.clear_result()
        self.result.show()
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.result, 0, 12))
        visible = {key for key, row in self.field_rows.items() if self.field_forms[key].isRowVisible(row)}
        if not validate_numeric_fields(widget for key, widget in self.widgets.items() if key in visible):
            self.result.setText("请修正标出的数值输入。此次未形成分析记录。")
            return
        inputs = {key: value for key, value in self.input_values().items() if key in visible}
        identity = device_identity_values(self.identity_inputs)
        if visible and not identity and not any(value.strip() for value in inputs.values()):
            self.result.setText(EMPTY_ANALYSIS_NOTICE)
            return
        inputs.update(identity)
        inputs["category_id"] = self.category.currentData()
        try:
            result, self.record_id = self.service.analyze_and_record(ExtendedRequest(inputs, date.today()))
        except ExtendedRecordSaveError as error:
            logging.getLogger(__name__).exception("历史记录保存失败")
            result = error.result
            self.result.setText(f"{result.ui_conclusion}\n{result.explanation}\n计算已完成，但历史记录保存失败，请重试。")
            return
        except Exception:
            logging.getLogger(__name__).exception("评价失败")
            self.result.setText("评价失败，请重试或查看日志。")
            return
        self.result.setText(result.ui_conclusion + "\n" + result.explanation)
        self.record.setVisible(bool(self.record_id))
