"""Shared single motor page. The Application contract supplies its fields."""
from datetime import date
import logging
from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QHBoxLayout,
    QComboBox, QLineEdit, QPushButton, QScrollArea, QGroupBox)
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.services.batch_summary_formatter import with_conclusion_guidance
from ....application.services.motor_analysis_service import (
    HV_CATEGORY_ID, HV_STANDARD, PMSM_STANDARD, is_pmsm_category, motor_input_revision,
    MotorAnalysisRequest, RATED_ACTIVE_INPUT, STANDARD_CODE as LV_STANDARD,
)
from ....application.services.motor_basis_formatter import format_motor_basis_lines
from ..tokens import TOKENS
from ..widgets.form_fields import evaluating
from ..widgets.page_layout import page_gutter
from ..widgets.choice_combo import ChoiceComboBox
from ..widgets.numeric_input import numeric_field, validate_numeric_fields, rejected_states, restore_rejection
from ..widgets.form_fields import (ANALYSIS_FAILED, CORRECT_NUMBERS, INPUT_CHANGED, RECORD_SAVED, RECORD_SAVE_FAILED, VIEW_RECORD,
                                  CHOOSE_CATEGORY, REANALYZE_TIP,
                                  analysis_standard_row, field_caption, form_hint, standard_title,
                                  EMPTY_ANALYSIS_NOTICE, RECORD_NOTICE, device_identity_fields,
                                  device_identity_values, searchable_categories, selected_category,
                                  field_form, field_row, responsive_forms, primary_action)


_MOTOR_GUIDES = {
    LV_STANDARD: (
        "按铭牌或产品样本查电机类型。N 设计指起动性能类别，连续工作制常标作 S1。"
        "封闭自扇冷式电动机由自身风扇冷却。\n"
        "极数是磁极的个数。若页面要求铭牌标称最高转速，请在铭牌的转速范围中查上限。"
    ),
    HV_STANDARD: (
        "请查高压三相笼型异步电动机的铭牌和产品样本。连续工作制常标作 S1。"
        "冷却方式按 IC 代号选择，例如 IC611。极数填磁极个数，别填每分钟转数。\n"
        "额定电压按 V 填，例如 6 kV 填 6000。"
    ),
    PMSM_STANDARD: (
        "从产品说明书核对永磁同步电动机的起动方式和用途。异步起动型查磁极个数，"
        "变频调速型和电梯用电机查额定转速，不能用现场运行转速代替。\n"
        "高压型请按铭牌查冷却方式的 IC 代号。电压按 V 填，例如 6 kV 填 6000。"
    ),
}


class MotorAnalysisPage(QWidget):
    def __init__(self, service, parent=None, *, navigator=None):
        super().__init__(parent)
        self.service = service
        self.navigator = navigator
        self.last_saved_record_id = None
        self._category_values = {}
        self._category_rejections = {}
        self._editing_category = None
        self._pmsm_standard_selected = False
        self.contract = service.input_contract
        self.field_inputs = {}
        self._last_result = self._last_outcome = None
        self.last_record_status = None
        outer = QVBoxLayout(self)
        page_gutter(outer)
        overview = service.standard_overview()
        overviews = getattr(service, "standard_overviews", lambda: [overview])()
        self._standard_titles = {
            item["standard_code"]: standard_title(
                item["standard_code"], item["name"],
                STANDARD_SUPPORT_LABELS.get(item.get("support_status"), "未开放"),
            )
            for item in overviews
        }
        self._default_standard = overview["standard_code"]
        title = QLabel(self._standard_titles[self._default_standard])
        self.standard_title = title
        standard_row = analysis_standard_row(title, "")
        self.standard_help = standard_row.itemAt(1).widget()
        outer.addLayout(standard_row)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.section_gap)
        identity, self.identity_inputs = device_identity_fields(self._mark_stale)
        layout.addWidget(identity)
        category_group = QGroupBox("类别选择")
        category_layout = QVBoxLayout(category_group)
        self.category = ChoiceComboBox()
        self.category.setAccessibleName("设备类别")
        self.category.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.category.setMinimumContentsLength(12)
        self.category.setObjectName("motorCategory")
        self._populate_categories()
        searchable_categories(self.category)
        if len(self._standard_titles) > 1:
            coverage = QLabel("按设备类别自动匹配标准：" + "、".join(self._standard_titles))
            coverage.setWordWrap(True)
            category_layout.addWidget(coverage)
        category_label = QLabel("设备类别")
        category_label.setBuddy(self.category)
        category_layout.addWidget(category_label)
        category_layout.addWidget(self.category)
        self.scope_hint = QLabel()
        self.scope_hint.setWordWrap(True)
        category_layout.addWidget(self.scope_hint)
        layout.addWidget(category_group)
        self.fields_group = QGroupBox("额定参数")
        self.fields_form = field_form(self.fields_group)
        layout.addWidget(self.fields_group)
        self.evaluate_button = QPushButton("分析")
        self.evaluate_button.setProperty("primary", True)
        self.evaluate_button.clicked.connect(self.evaluate)
        actions = QHBoxLayout()
        actions.addWidget(self.evaluate_button)
        self.view_record_button = QPushButton(VIEW_RECORD)
        self.view_record_button.setProperty("role", "secondary")
        self.view_record_button.clicked.connect(lambda: self.navigator.open_records(record_id=self.last_saved_record_id) if self.navigator and self.last_saved_record_id else None)
        self.view_record_button.hide()
        actions.addWidget(self.view_record_button)
        actions.addStretch()
        self.record_notice = QLabel(RECORD_NOTICE)
        self.record_notice.setWordWrap(True)
        self.result_group = QGroupBox("分析结果")
        self.result_group.hide()
        result_layout = QVBoxLayout(self.result_group)
        self.stale_label = QLabel(INPUT_CHANGED)
        self.stale_label.setWordWrap(True)
        self.stale_label.setProperty("warning", True)
        self.stale_label.hide()
        result_layout.addWidget(self.stale_label)
        self.conclusion = QLabel()
        self.conclusion.setObjectName("motorConclusion")
        self.conclusion.setProperty("coreResult", True)
        self.summary = QLabel()
        self.thresholds_label = QLabel()
        self.explanation = QLabel()
        self.record_label = QLabel()
        for label in (self.conclusion, self.summary, self.thresholds_label, self.explanation, self.record_label):
            label.setWordWrap(True)
            result_layout.addWidget(label)
        layout.addWidget(self.result_group)
        layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.record_notice)
        outer.addLayout(actions)
        self.category.currentIndexChanged.connect(self._on_category_changed)
        self.category.editTextChanged.connect(self._mark_stale)
        self._on_category_changed()

    def _populate_categories(self, selected=None):
        with QSignalBlocker(self.category):
            self.category.clear()
            self.category.addItem("请选择设备类别…", None)
            for item in self.contract.categories:
                if not self._pmsm_standard_selected or is_pmsm_category(item.category_id):
                    label = item.label
                    for code in (HV_STANDARD, PMSM_STANDARD):
                        label = label.removeprefix(code.replace("-", "—") + " ").removeprefix(code + " ")
                    if "电动机—" in label:
                        label = label.replace("电动机—", "电动机（") + "）"
                    self.category.addItem(label, item.category_id)
            self.category.setCurrentIndex(max(0, self.category.findData(selected)) if selected is not None else 0)

    def select_standard(self, standard_code):
        """The PMSM standard starts with an explicit branch choice."""
        current = selected_category(self.category)
        pmsm = standard_code == PMSM_STANDARD
        if pmsm or self._pmsm_standard_selected:
            self._pmsm_standard_selected = pmsm
            self._populate_categories(None if pmsm else current)
            self._on_category_changed()
        if standard_code == HV_STANDARD:
            self.category.setCurrentIndex(self.category.findData(HV_CATEGORY_ID))
        elif standard_code == LV_STANDARD and (current == HV_CATEGORY_ID or is_pmsm_category(current)):
            self.category.setCurrentIndex(0)

    def resizeEvent(self, event):
        if hasattr(self, "fields_form"):
            responsive_forms([self.fields_form], self.width())
        super().resizeEvent(event)

    def _mark_stale(self, *_):
        if self._last_result is not None:
            self.stale_label.show()
            self.view_record_button.hide()
            self.evaluate_button.setText("分析")
            self.evaluate_button.setToolTip("")
            primary_action(self.evaluate_button, True)

    def _on_category_changed(self, *_):
        if self._editing_category:
            self._category_rejections[self._editing_category] = rejected_states(self.field_inputs)
            self._category_values[self._editing_category] = {
                key: control.currentData() if isinstance(control, QComboBox) else control.text()
                for key, control in self.field_inputs.items()}
        for form in (self.fields_form,):
            while form.rowCount():
                form.removeRow(0)
        self.field_inputs.clear()
        category = selected_category(self.category)
        self._editing_category = category
        self._mark_stale()
        pmsm = is_pmsm_category(category)
        standard = (PMSM_STANDARD if pmsm or self._pmsm_standard_selected else
                    HV_STANDARD if category == HV_CATEGORY_ID else
                    LV_STANDARD if category else self._default_standard)
        self.standard_title.setText(self._standard_titles.get(standard, self._standard_titles[self._default_standard]))
        self.standard_help.set_content(
            _MOTOR_GUIDES.get(standard, "") +
            "\n额定输出功率是电机轴上的机械功率。输入功率是电机取用的电功率。"
            "效率栏查额定效率，避免误填功率因数（cos φ）。"
        )
        if not category:
            self.scope_hint.setText("请按铭牌或产品说明书选择设备类别。")
            self.fields_group.hide()
            return
        hint = self.contract.scope_hint(category)
        if category == "OTHER_CATEGORY":
            hint = "已确认设备不属于本标准列出的类型时选择此项，本次不判级。"
        elif category == "UNCERTAIN_CATEGORY":
            hint = "暂时无法确认设备类型时选择此项。请核对铭牌或产品资料后重新分析。"
        self.scope_hint.setText(hint)
        fields = self.contract.visible_fields(category)
        if fields:
            self.fields_form.addRow(form_hint("从铭牌或产品资料查同一额定工况的参数。输出功率填电机轴上的机械功率。"))
        power_row = None
        power_alternative = any(field.field_id == RATED_ACTIVE_INPUT for field in fields)
        for field in fields:
            requirement = "必填" if field.required else "选填"
            if power_alternative and field.field_id == "rated_efficiency_pct":
                requirement = "或填额定有功输入功率"
            elif field.field_id == RATED_ACTIVE_INPUT:
                requirement = "无额定效率时填写"
            label = field_caption(field.label, field.unit, requirement)
            options = self.contract.options(category, field.field_id)
            if options:
                widget = ChoiceComboBox()
                widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                widget.setMinimumContentsLength(12)
                widget.addItem("请选择…" if field.required else "可留空", None)
                for value, text in options:
                    widget.addItem(text, value)
            else:
                widget = QLineEdit()
                if field.field_id != "user_note":
                    mode = {"rated_efficiency_pct": "motor_percent", "poles": "integer" if pmsm else "even",
                            "rated_frequency_hz": "frequency"}.get(field.field_id, "positive")
                    numeric_field(widget, field.label, mode, motor_field=field.field_id, permanent_magnet=pmsm)
                    widget.inputRejected.connect(self._mark_stale)
                widget.setPlaceholderText("请输入" if field.required else "选填")
                if field.field_id == "rated_efficiency_pct":
                    widget.setPlaceholderText("1～100，例如 85% 填 85")
                elif field.field_id == "rated_frequency_hz":
                    widget.setPlaceholderText("如 50，调速范围可填 5～120")
                elif field.field_id == "poles":
                    widget.setPlaceholderText("请输入铭牌极数" if pmsm else "按铭牌填写正偶数，例如 2、4、10")
                elif field.field_id == RATED_ACTIVE_INPUT:
                    widget.setPlaceholderText("按厂商资料填写电机在额定输出时的有功输入")
                    widget.setAccessibleDescription("按同额定点的机械输出和电机端有功输入计算效率。")
                    power_row = self.fields_form.rowCount()
            widget.setObjectName(f"motorField_{field.field_id}")
            field_row(self.fields_form, label, widget)
            previous = self._category_values.get(category, {}).get(field.field_id)
            if previous is not None:
                if isinstance(widget, QComboBox):
                    widget.setCurrentIndex(max(widget.findData(previous), 0))
                else:
                    widget.setText(previous)
            restore_rejection(widget, self._category_rejections.get(category, {}).get(field.field_id, False))
            (widget.currentIndexChanged if isinstance(widget, QComboBox) else widget.textChanged).connect(self._mark_stale)
            self.field_inputs[field.field_id] = widget
        if power_row is not None:
            direct = self.field_inputs["rated_efficiency_pct"]
            power = self.field_inputs[RATED_ACTIVE_INPUT]

            def update_power_row(text):
                available = not text.strip()
                power.setEnabled(available)
                self.fields_form.setRowVisible(power_row, available)

            direct.textChanged.connect(update_power_row)
            update_power_row(direct.text())
        self.fields_group.setVisible(self.fields_form.rowCount() > 0)

    def _collect_values(self):
        category = selected_category(self.category)
        if not category:
            raise ValueError(CHOOSE_CATEGORY)
        values = {}
        for key, widget in self.field_inputs.items():
            if not widget.isEnabled():
                continue
            value = widget.currentData() if isinstance(widget, QComboBox) else widget.text()
            if value is not None and str(value).strip():
                values[key] = value
        identity = device_identity_values(self.identity_inputs)
        if self.field_inputs and not values and not identity:
            raise ValueError(EMPTY_ANALYSIS_NOTICE)
        values.update(identity)
        values.update(category_id=category, input_contract_revision=motor_input_revision(category))
        return values

    def evaluate(self):
        self.result_group.show()
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.conclusion, 0, 12))
        self._last_result = self._last_outcome = None
        self.last_record_status = None
        self.last_saved_record_id = None
        self.view_record_button.hide()
        self.stale_label.hide()
        self.evaluate_button.setText("分析")
        self.evaluate_button.setToolTip("")
        primary_action(self.evaluate_button, True)
        for label in (self.summary, self.thresholds_label, self.explanation, self.record_label):
            label.clear()
        try:
            if not validate_numeric_fields(widget for widget in self.field_inputs.values() if widget.isEnabled()):
                self.conclusion.setText(CORRECT_NUMBERS)
                return None
            values = self._collect_values()
        except ValueError as error:
            self.conclusion.setText(str(error))
            return None
        try:
            with evaluating(self.evaluate_button):
                outcome = self.service.analyze_and_record(MotorAnalysisRequest(values, date.today()))
        except Exception:
            logging.getLogger(__name__).exception("电动机分析执行失败")
            self.conclusion.setText(ANALYSIS_FAILED)
            return None
        result = outcome.result
        self._last_result, self._last_outcome = result, outcome
        self.last_record_status = outcome.record_status
        self.conclusion.setText(result.ui_conclusion)
        self.summary.clear()
        lines = []
        for grade in (1, 2, 3):
            threshold = result.thresholds.get(f"grade_{grade}", {})
            if threshold.get("state") == "AVAILABLE":
                lines.append(f"{grade}级效率限值：{threshold['display_text']}%")
            elif threshold.get("state") == "NO_INDICATOR":
                lines.append(f"{grade}级效率限值：—（标准无指标）")
        self.thresholds_label.setText("\n".join(lines))
        basis = format_motor_basis_lines(result.trace, include_source_rows=False)
        explanation = with_conclusion_guidance(result.explanation, result.ui_conclusion, result.evaluation_status)
        self.explanation.setText("\n".join(filter(None, (explanation, *basis))))
        saved = outcome.record_status
        self.record_label.setText(RECORD_SAVED if saved == "SAVED" else
            RECORD_SAVE_FAILED if saved == "SAVE_FAILED" else
            "本次未形成可保存的正式结论。")
        if saved == "SAVED" and outcome.record:
            self.last_saved_record_id = outcome.record.record_id
            self.view_record_button.setVisible(self.navigator is not None)
            self.evaluate_button.setText("再次分析")
            self.evaluate_button.setToolTip(REANALYZE_TIP)
            primary_action(self.evaluate_button, False)
        return result
