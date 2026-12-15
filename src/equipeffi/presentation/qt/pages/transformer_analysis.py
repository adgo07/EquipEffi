"""变压器单台分析表单与按设备切换的薄页面。"""
from __future__ import annotations

import logging
from datetime import date

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.batch_summary_formatter import with_conclusion_guidance
from ....application.services.transformer_analysis_service import (
    TransformerAnalysisRequest,
    format_transformer_basis_lines,
)
from ..labels import format_metric, user_grade_text
from ..tokens import TOKENS
from ..widgets.form_fields import evaluating
from ..widgets.page_layout import page_gutter
from ..style import heading
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.numeric_input import numeric_field, validate_numeric_fields, rejected_states, restore_rejection
from ..widgets.form_fields import (ANALYSIS_FAILED, CORRECT_NUMBERS, INPUT_CHANGED, RECORD_SAVED, RECORD_SAVE_FAILED, VIEW_RECORD,
                                  CHOOSE_CATEGORY, REANALYZE_TIP,
                                  analysis_standard_row, field_caption, standard_title,
                                  EMPTY_ANALYSIS_NOTICE, RECORD_NOTICE, device_identity_fields,
                                  device_identity_values, searchable_categories, selected_category,
                                  field_form, field_row, responsive_forms, primary_action)

_LOGGER = logging.getLogger("equipeffi.qt.transformer")

_THRESHOLD_LABELS = (
    ("no_load_loss_1", "空载损耗限值（1级）"),
    ("load_loss_1", "负载损耗限值（1级）"),
    ("no_load_loss_2", "空载损耗限值（2级）"),
    ("load_loss_2", "负载损耗限值（2级）"),
    ("no_load_loss_3", "空载损耗限值（3级）"),
    ("load_loss_3", "负载损耗限值（3级）"),
)


class TransformerAnalysisPage(QWidget):
    """按 Application 注入的输入契约生成表单，保留数值原始文本。"""

    def __init__(self, service, *, navigator=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self.navigator = navigator
        self._category_values = {}
        self._category_rejections = {}
        self._editing_category = None
        self.last_saved_record_id = None
        self.contract = service.input_contract
        self.category_options = tuple(self.contract.categories)
        self._category_by_id = {item.category_id: item for item in self.category_options}
        self._category_by_label = {item.label: item for item in self.category_options}
        self.field_inputs: dict[str, QWidget] = {}
        self._last_result = None
        self._last_outcome = None
        self.last_record_status: str | None = None
        self._build()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        page_gutter(outer)
        outer.setSpacing(TOKENS.section_gap)

        self.heading = QLabel("新建分析")
        self.heading.setObjectName("pageHeading")
        outer.addWidget(self.heading)
        standard = self.service.standard_overview()
        standard_label = QLabel(standard_title(
            standard["standard_code"], standard["name"],
            STANDARD_SUPPORT_LABELS.get(standard.get("support_status"), "未开放"),
        ))
        outer.addLayout(analysis_standard_row(
            standard_label,
            "铭牌上查额定容量和各侧电压。容量用 kVA，1 MVA 等于 1000 kVA。\n"
            "在同一台变压器的试验报告中分开查空载损耗和负载损耗。负载损耗须核对参考温度。"
            "损耗按 W 填，报告写 1.5 kW 时填 1500。\n"
            "额定阻抗查铭牌或试验报告。单列额定阻抗时，请留意 630 kVA 的必填提示。"
            "如页面分列高、中、低压绕组，请按每对绕组分别取值。",
        ))

        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.section_gap)

        basic, self.identity_inputs = device_identity_fields(self._mark_stale)
        self.project_name = self.identity_inputs["project_name"]
        self.equipment_no = self.identity_inputs["equipment_no"]
        layout.addWidget(basic)

        category_box = QGroupBox("类别选择")
        category_layout = QVBoxLayout(category_box)
        voltage_label = QLabel("按电压等级筛选（选填）")
        self.voltage_filter = ChoiceComboBox()
        voltage_label.setBuddy(self.voltage_filter)
        category_layout.addWidget(voltage_label)
        category_layout.addWidget(self.voltage_filter)
        self.voltage_filter.addItem("全部电压等级", None)
        voltages = {option.route_facts.get("voltage_class_kv") for option in self.category_options}
        for voltage in sorted(voltages - {None}):
            self.voltage_filter.addItem(f"{voltage} kV", voltage)
        voltage_label.setVisible(self.voltage_filter.count() > 1)
        self.voltage_filter.setVisible(self.voltage_filter.count() > 1)
        self.category = ChoiceComboBox()
        self.category.setAccessibleName("设备类别")
        self.category.setObjectName("transformerCategory")
        searchable_categories(self.category)
        self._populate_categories()
        category_label = QLabel("设备类别")
        category_label.setBuddy(self.category)
        category_layout.addWidget(category_label)
        category_layout.addWidget(self.category)
        search_hint = QLabel("也可按资料中的型式搜索，例如油浸式、干式或新能源。")
        search_hint.setWordWrap(True)
        category_layout.addWidget(search_hint)
        self.category_help = QLabel()
        self.category_help.setWordWrap(True)
        category_layout.addWidget(self.category_help)
        layout.addWidget(category_box)

        self.fields_group = QGroupBox("额定参数")
        self.fields_form = field_form(self.fields_group)
        self.conditions_group = QGroupBox("标准条件")
        self.conditions_form = field_form(self.conditions_group)
        layout.addWidget(self.conditions_group)
        layout.addWidget(self.fields_group)
        self.loss_group = QGroupBox("损耗数据")
        self.loss_form = field_form(self.loss_group)
        layout.addWidget(self.loss_group)
        self._forms = [basic.layout(), self.conditions_form, self.fields_form, self.loss_form]

        self.evaluate_button = QPushButton("分析")
        self.evaluate_button.setProperty("primary", True)
        self.evaluate_button.clicked.connect(self.evaluate)
        action_row = QHBoxLayout()
        action_row.addWidget(self.evaluate_button)
        self.view_record_button = QPushButton(VIEW_RECORD)
        self.view_record_button.setProperty("role", "secondary")
        self.view_record_button.clicked.connect(lambda: self.navigator.open_records(record_id=self.last_saved_record_id) if self.navigator and self.last_saved_record_id else None)
        self.view_record_button.hide()
        action_row.addWidget(self.view_record_button)
        action_row.addStretch()
        self.record_notice = QLabel(RECORD_NOTICE)
        self.record_notice.setWordWrap(True)

        self.result_group = QGroupBox("分析结果")
        self.result_group.hide()
        result_layout = QVBoxLayout(self.result_group)
        self.conclusion = QLabel()
        self.conclusion.setObjectName("transformerConclusion")
        self.conclusion.setProperty("coreResult", True)
        self.conclusion.setWordWrap(True)
        font = self.conclusion.font()
        font.setBold(True)
        self.conclusion.setFont(font)
        result_layout.addWidget(self.conclusion)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        result_layout.addWidget(self.summary)
        self.thresholds_label = QLabel("")
        self.thresholds_label.setWordWrap(True)
        result_layout.addWidget(self.thresholds_label)
        self.explanation = QLabel("")
        self.explanation.setWordWrap(True)
        result_layout.addWidget(self.explanation)
        self.record_label = QLabel("")
        self.record_label.setWordWrap(True)
        result_layout.addWidget(self.record_label)
        self.stale_label = QLabel(INPUT_CHANGED)
        self.stale_label.setWordWrap(True)
        self.stale_label.setProperty("warning", True)
        self.stale_label.hide()
        result_layout.insertWidget(0, self.stale_label)
        layout.addWidget(self.result_group)
        layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.record_notice)
        outer.addLayout(action_row)

        self.category.currentIndexChanged.connect(self._on_category_changed)
        self.voltage_filter.currentIndexChanged.connect(self._filter_categories)
        self.category.editTextChanged.connect(self._mark_stale)
        self._on_category_changed()

    def _populate_categories(self):
        selection = selected_category(self.category)
        voltage = self.voltage_filter.currentData()
        with QSignalBlocker(self.category):
            self.category.clear()
            self.category.addItem("请选择设备类别…", None)
            for option in self.category_options:
                category_voltage = option.route_facts.get("voltage_class_kv")
                if voltage is None or category_voltage in (None, voltage):
                    self.category.addItem(option.label, option.category_id)
            self.category.setCurrentIndex(max(0, self.category.findData(selection)))

    def _filter_categories(self):
        self._populate_categories()
        self._on_category_changed()

    def resizeEvent(self, event):
        if hasattr(self, "_forms"):
            responsive_forms(self._forms, self.width())
        super().resizeEvent(event)

    def _mark_stale(self, *_):
        if self._last_result is not None:
            self.stale_label.show()
            self.view_record_button.hide()
            self.evaluate_button.setText("分析")
            self.evaluate_button.setToolTip("")
            primary_action(self.evaluate_button, True)

    def _on_category_changed(self, *_args) -> None:
        if self._editing_category:
            self._category_rejections[self._editing_category] = rejected_states(self.field_inputs)
            self._category_values[self._editing_category] = {
                key: control.currentData() if isinstance(control, QComboBox) else control.text()
                for key, control in self.field_inputs.items()}
        for form in (self.fields_form, self.conditions_form, self.loss_form):
            while form.rowCount():
                form.removeRow(0)
        self.field_inputs.clear()
        category_id = selected_category(self.category)
        self._editing_category = category_id
        self._mark_stale()
        self.category_help.setText(
            "本标准适用于额定频率 50 Hz。确认超出适用范围时，选「其他类别」；"
            "无法确认设备型式时，选「不确定类别」。"
        )
        if not category_id:
            for group in (self.conditions_group, self.fields_group, self.loss_group):
                group.hide()
            return

        options = tuple(self.contract.condition_options(category_id))
        fields = tuple(self.contract.visible_fields(category_id))
        for field in fields:
            requirement = ("额定容量为 630 kVA 时必填" if field.required_when else
                           "必填" if field.required else "选填")
            name = "标准条件" if field.field_id == "standard_conditions" else field.label
            label = field_caption(name, field.unit, requirement)
            if field.field_id == "standard_conditions":
                control = ChoiceComboBox()
                control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                control.setMinimumContentsLength(10)
                control.setObjectName("transformerStandardConditions")
                control.addItem("请选择…", None)
                for option in options:
                    control.addItem(option.label, option.condition_id)
            else:
                control = QLineEdit()
                numeric_field(control, field.label,
                              "nonnegative" if field.field_id in {"no_load_loss_w", "load_loss_w"} else "positive")
                control.inputRejected.connect(self._mark_stale)
                control.setObjectName(f"transformerField_{field.field_id}")
                if field.field_id in {"no_load_loss_w", "load_loss_w"}:
                    control.setPlaceholderText("按 W 填，1 kW = 1000 W")
                elif field.required:
                    control.setPlaceholderText("请输入")
                elif field.required_when:
                    control.setPlaceholderText("按铭牌或试验报告填写")
                else:
                    control.setPlaceholderText("选填")
            self.field_inputs[field.field_id] = control
            form = (self.conditions_form if field.field_id == "standard_conditions" else
                    self.loss_form if field.field_id in {"no_load_loss_w", "load_loss_w"} else self.fields_form)
            field_row(form, label, control)
            previous = self._category_values.get(category_id, {}).get(field.field_id)
            if previous is not None:
                if isinstance(control, QComboBox):
                    control.setCurrentIndex(max(control.findData(previous), 0))
                else:
                    control.setText(previous)
            restore_rejection(control, self._category_rejections.get(category_id, {}).get(field.field_id, False))
            (control.currentIndexChanged if isinstance(control, QComboBox) else control.textChanged).connect(self._mark_stale)
        if not fields:
            self.category_help.setText("所选类别无需填写额定参数，本次不判级。")
        for group, form in ((self.conditions_group, self.conditions_form), (self.fields_group, self.fields_form), (self.loss_group, self.loss_form)):
            group.setVisible(form.rowCount() > 0)

    def _collect_values(self) -> dict:
        category_id = selected_category(self.category)
        if not category_id:
            raise ValueError(CHOOSE_CATEGORY)
        category = self._category_by_id[category_id]
        values = {}
        for field_id, control in self.field_inputs.items():
            if isinstance(control, QComboBox):
                value = control.currentData()
            else:
                raw_text = control.text()
                value = raw_text if raw_text.strip() else None
            if value not in (None, ""):
                values[field_id] = value
        identity = device_identity_values(self.identity_inputs)
        if self.field_inputs and not values and not identity:
            raise ValueError(EMPTY_ANALYSIS_NOTICE)
        values.update(category_id=category_id, category=category.label, project_name=None, equipment_no=None)
        values.update(identity)
        return values

    def evaluate(self):
        self.result_group.show()
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.conclusion, 0, 12))
        self._last_result = None
        self._last_outcome = None
        self.last_record_status = None
        self.last_saved_record_id = None
        self.view_record_button.hide()
        self.stale_label.hide()
        self.evaluate_button.setText("分析")
        self.evaluate_button.setToolTip("")
        primary_action(self.evaluate_button, True)
        self.record_label.setText("")
        self.thresholds_label.setText("")
        self.explanation.setText("")
        try:
            if not validate_numeric_fields(self.field_inputs.values()):
                self._show_error(CORRECT_NUMBERS)
                return None
            values = self._collect_values()
        except ValueError as error:
            self._show_error(str(error))
            return None

        request = TransformerAnalysisRequest(values=values, as_of=date.today())
        try:
            with evaluating(self.evaluate_button):
                outcome = self.service.analyze_and_record(request)
        except Exception:  # noqa: BLE001 - 执行异常不能伪装为业务结论
            _LOGGER.exception("变压器分析执行失败（系统异常）")
            self.last_record_status = "SAVE_FAILED"
            self._show_error(ANALYSIS_FAILED)
            return None

        self._last_outcome = outcome
        self._last_result = outcome.result
        self.last_record_status = outcome.record_status
        self._render(outcome.result)
        self._render_record_status(outcome)
        if outcome.record_status == "SAVED" and outcome.record:
            self.last_saved_record_id = outcome.record.record_id
            self.view_record_button.setVisible(self.navigator is not None)
            self.evaluate_button.setText("再次分析")
            self.evaluate_button.setToolTip(REANALYZE_TIP)
            primary_action(self.evaluate_button, False)
        return outcome.result

    def _show_error(self, message: str) -> None:
        self.conclusion.setText(message)
        self.summary.setText("")
        self.thresholds_label.setText("")
        self.explanation.setText("")
        self.record_label.setText("")

    def _render(self, result) -> None:
        self.conclusion.setText(str(result.ui_conclusion or "—"))
        category = (self._category_by_id.get(result.product_category)
                    or self._category_by_label.get(result.product_category))
        category_label = category.label if category else str(result.product_category or "—")
        lines = [f"设备类别：{category_label}"]
        grade = user_grade_text(result.grade)
        if grade:
            lines.append(f"能效等级：{grade}")
        missing = self._missing_field_labels(result)
        if missing:
            lines.append("缺失信息：" + "、".join(missing))
        self.summary.setText("\n".join(lines))

        threshold_lines = []
        for key, label in _THRESHOLD_LABELS:
            value = (result.thresholds or {}).get(key)
            if value is not None:
                threshold_lines.append(f"{label}：{format_metric(value, name=key)} W")
        self.thresholds_label.setText("\n".join(threshold_lines))
        explanation = str(result.explanation or "").strip()
        explanation_lines = [f"判定说明：{explanation}"] if explanation else []
        explanation_lines.extend(format_transformer_basis_lines(
            getattr(result, "trace", None), include_source_rows=False,
        ))
        self.explanation.setText(with_conclusion_guidance(
            "\n".join(explanation_lines), result.ui_conclusion, result.evaluation_status))

    def _missing_field_labels(self, result) -> list[str]:
        category = (self._category_by_id.get(result.product_category)
                    or self._category_by_label.get(result.product_category))
        if category is None:
            return []
        labels = {field.field_id: field.label
                  for field in self.contract.visible_fields(category.category_id)}
        return [labels[field_id] for field_id in result.missing_fields if field_id in labels]

    def _render_record_status(self, outcome) -> None:
        status = outcome.record_status
        if status == "SAVED":
            text = RECORD_SAVED
            color = "#168268"
        elif status == "SAVE_FAILED":
            text = RECORD_SAVE_FAILED
            color = "#B9484A"
        else:
            text = "本次未形成可保存的正式结论。"
            color = "#956420"
        self.record_label.setText(text)
        self.record_label.setStyleSheet(f"color: {color};")


class DeviceAnalysisPage(QWidget):
    """切换已装配的设备分析页面。"""

    def __init__(self, pump_page=None, transformer_page=None, parent: QWidget | None = None, *,
                 motor_page=None, compressor_page=None, boiler_page=None, extended_page=None,
                 options=None, standard_routes=None):
        super().__init__(parent)
        if options is None:
            options = [("centrifugal_pump", "离心泵", pump_page),
                       ("transformer", "变压器", transformer_page),
                       ("motor_lv", "电动机" if motor_page else "电动机（尚未开放）", motor_page)]
            if compressor_page is not None:
                options.append(("compressor", "空压机", compressor_page))
            if boiler_page is not None:
                options.append(("boiler", "工业锅炉", boiler_page))
            if extended_page is not None:
                options.extend((item["standard_code"], item["name"], extended_page)
                               for item in extended_page.service.standard_overviews())
            standard_routes = {"GB 19762-2025": "centrifugal_pump", "GB 20052-2024": "transformer"}
            for selector_id, _, page in options:
                service = getattr(page, "service", None)
                if service is not None:
                    all_overviews = getattr(service, "standard_overviews", None)
                    overviews = all_overviews() if all_overviews else (service.standard_overview(),)
                    standard_routes.update(
                        (item["standard_code"], selector_id) for item in overviews
                        if (page is not extended_page or item["standard_code"] == selector_id))
        self._standard_routes = standard_routes or {}
        self._extended_page = extended_page
        self._device_pages = {}
        layout = QVBoxLayout(self)
        page_gutter(layout)
        layout.addWidget(heading("新建分析"))
        selector_row = QHBoxLayout()
        selector_row.setSpacing(12)
        device_label = QLabel("分析设备")
        selector_row.addWidget(device_label)
        self.device_selector = ChoiceComboBox()
        device_label.setBuddy(self.device_selector)
        self.device_selector.setObjectName("analysisDeviceSelector")
        self.device_selector.setMaximumWidth(420)
        selector_row.addWidget(self.device_selector, 1)
        layout.addLayout(selector_row)
        self.pages = QStackedWidget()
        for selector_id, label, page in options:
            self.device_selector.addItem(label, selector_id)
            if page is None:
                self.device_selector.model().item(self.device_selector.count() - 1).setEnabled(False)
                continue
            self._device_pages[selector_id] = page
            if getattr(page, "heading", None) is not None:
                page.layout().removeWidget(page.heading)
                page.heading.hide()
                page.heading.deleteLater()
                page.heading = None
            if hasattr(page, "_page_gutter"):
                page.layout().setContentsMargins(0, 0, 0, 0)
                page.removeEventFilter(page._page_gutter)
            if self.pages.indexOf(page) == -1:
                self.pages.addWidget(page)
        layout.addWidget(self.pages, 1)
        if self.device_selector.count() >= 7:
            searchable_categories(self.device_selector)
            self.device_selector.currentIndexChanged.connect(
                lambda: self.device_selector.lineEdit().setCursorPosition(0))
            self.device_selector.setToolTip("输入设备名称中的关键词，再选择匹配项。")
            self.device_selector.currentTextChanged.connect(self._check_device_choice)
        self.device_selector.currentIndexChanged.connect(self._select_device_page)
        self.device_selector.setCurrentIndex(0)
        self._select_device_page()

    def _check_device_choice(self, *_):
        self.pages.setEnabled(selected_category(self.device_selector) in self._device_pages)

    def _select_device_page(self, *_):
        selector_id = self.device_selector.currentData()
        widget = self._device_pages.get(selector_id)
        self._check_device_choice()
        if widget is not None:
            if widget is self._extended_page:
                widget.select_standard(selector_id)
            self.pages.setCurrentWidget(widget)

    def select_standard(self, standard_code: str | None) -> bool:
        if standard_code is None:
            pages = dict.fromkeys(self._device_pages.values())
        else:
            selector_id = self._standard_routes.get(standard_code)
            if selector_id not in self._device_pages:
                return False
            self.device_selector.setCurrentIndex(self.device_selector.findData(selector_id))
            pages = (self._device_pages[selector_id],)
        for page in pages:
            select_standard = getattr(page, "select_standard", None)
            if select_standard is not None and page is not self._extended_page:
                select_standard(standard_code)
        return True
