"""按当前设备类别显示字段。"""
from datetime import date
import logging
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QFormLayout, QComboBox, QLineEdit,
                               QLabel, QPushButton, QScrollArea)
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.extended_analysis import ExtendedRecordSaveError, ExtendedRequest
from ..widgets.form_fields import RECORD_NOTICE
from ..widgets.numeric_input import numeric_container, numeric_field, validate_numeric_fields
from ..widgets.form_fields import searchable_categories, selected_category, short_choice_control


class ExtendedAnalysisPage(QWidget):
    def __init__(self, service, navigator):
        super().__init__()
        self.service = service
        self.navigator = navigator
        layout = QVBoxLayout(self)
        self.widgets = {}
        self.field_rows = {}
        self.category = QComboBox()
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
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self.form = QFormLayout(body)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        self.result = QLabel()
        self.result.hide()
        self.result.setWordWrap(True)
        self.record_notice = QLabel(RECORD_NOTICE)
        self.record_notice.setWordWrap(True)
        layout.addWidget(self.record_notice)
        self.button = QPushButton("分析")
        self.button.setProperty("primary", True)
        self.button.clicked.connect(self.evaluate)
        layout.addWidget(self.button)
        layout.addWidget(self.result)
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
        self.category.clear()
        for key, spec in self.service.profiles.items():
            if spec["standard"] == self.standard_code and bool(spec.get("calculation_aid")) == show_aids:
                self.category.addItem(spec["label"], key)
        several = self.category.count() > 1
        self.category.setVisible(several)
        self.category_label.setVisible(several)
        self.category_label.setText("计算项目" if show_aids else "设备类别")

    def clear_result(self, *_):
        self.record_id = None
        self.result.clear()
        self.result.hide()
        self.record.hide()

    def rebuild(self, *_):
        self.clear_result()
        while self.form.rowCount():
            self.form.removeRow(0)
        self.widgets = {}
        self.field_rows = {}
        spec = self.service.profiles.get(self.category.currentData())
        if spec:
            for key, label, unit, choices in spec["fields"]:
                if choices:
                    widget = QComboBox()
                    widget.addItem("请选择", "")
                    for value in choices:
                        widget.addItem(value, value)
                    if len(choices) >= 7:
                        searchable_categories(widget)
                        widget.lineEdit().setPlaceholderText("输入关键词筛选")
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
                caption.setBuddy(widget)
                widget.setAccessibleName(caption.text())
                self.form.addRow(caption, control)
                if choices and control is not widget:
                    caption.setBuddy(control.focusProxy())
                self.field_rows[key] = control
                self.widgets[key] = widget
        self.refresh_fields()

    def refresh_fields(self, *_):
        self.clear_result()
        profile = self.service.profiles.get(self.category.currentData(), {})
        visible = profile.get("visible_fields")
        if visible:
            values = self.input_values()
            if field_labels := profile.get("field_labels"):
                for key, label in field_labels(values).items():
                    widget = self.widgets[key]
                    caption = self.form.labelForField(self.field_rows[key])
                    if caption.text() != label:
                        if isinstance(widget, QLineEdit):
                            with QSignalBlocker(widget):
                                widget.clear()
                                values[key] = ""
                        caption.setText(label)
                        widget.setAccessibleName(label)
            keys = set(visible(values))
            for key, row in self.field_rows.items():
                self.form.setRowVisible(row, key in keys)

    def input_values(self):
        return {key: (selected_category(w) or "") if isinstance(w, QComboBox) else w.text()
                for key, w in self.widgets.items()}

    def evaluate(self):
        self.clear_result()
        self.result.show()
        visible = {key for key, row in self.field_rows.items() if self.form.isRowVisible(row)}
        if not validate_numeric_fields(widget for key, widget in self.widgets.items() if key in visible):
            self.result.setText("请修正标出的数值输入。此次未形成分析记录。")
            return
        inputs = {key: value for key, value in self.input_values().items() if key in visible}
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
