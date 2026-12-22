"""专业表单的展示辅助，不选择业务类别或修改输入值。"""
from contextlib import contextmanager

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QCompleter, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)
from .choice_combo import ChoiceComboBox
from .numeric_input import numeric_container
from .supplementary_info import SupplementaryInfo


RECORD_NOTICE = "可保存的分析结论会自动新增为历史记录。输入无效或系统执行失败时不保存。"
RECORD_SAVED = "已自动保存为历史记录。"
RECORD_SAVE_FAILED = "计算已完成，但历史记录保存失败。请检查设置中的数据存储位置后重试。"
ANALYSIS_FAILED = "分析未能完成，本次未形成记录。请重试；如果仍然失败，请按设置中的运行日志位置查找日志。"
CORRECT_NUMBERS = "请修正标出的数值输入。本次未形成分析记录。"
CHOOSE_CATEGORY = "请先选择设备类别。"
INPUT_CHANGED = "输入已变更，请重新分析。"
VIEW_RECORD = "查看本次记录"
REANALYZE_TIP = "再次分析形成可保存的结论时，会新增一条记录。"


def analysis_standard_row(label, help_text):
    row = QHBoxLayout()
    label.setWordWrap(True)
    row.addWidget(label, 1)
    info = SupplementaryInfo("参数怎么填", help_text)
    info.toggle_button.setText("参数怎么填")
    info.content.setMinimumWidth(320)
    row.addWidget(info, alignment=Qt.AlignmentFlag.AlignTop)
    return row


def standard_title(code, name, support):
    return f"适用标准：{code}《{name}》（{support}）"


def field_caption(label, unit="", requirement=""):
    qualifiers = "，".join(part for part in (unit, requirement) if part)
    return f"{label}（{qualifiers}）" if qualifiers else label


def form_hint(text):
    hint = QLabel(text)
    hint.setWordWrap(True)
    return hint
EMPTY_ANALYSIS_NOTICE = "请先填写设备资料。此次未形成分析记录。"


def searchable_categories(combo):
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    combo.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    combo.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)


def setup_analysis_form(page, outer, categories, placeholder):
    page.scroll = QScrollArea()
    page.scroll.setWidgetResizable(True)
    body = QWidget()
    layout = QVBoxLayout(body)
    page.category = ChoiceComboBox()
    page.category.addItem(placeholder, None)
    for category in categories:
        page.category.addItem(category.label, category.category_id)
    searchable_categories(page.category)
    category_label = QLabel("设备类别")
    category_label.setBuddy(page.category)
    layout.addWidget(category_label)
    layout.addWidget(page.category)
    page.fields_group = QGroupBox("设备参数")
    page.form = field_form(page.fields_group)
    layout.addWidget(page.fields_group)
    page.record_notice = QLabel(RECORD_NOTICE)
    page.record_notice.setWordWrap(True)
    page.evaluate_button = QPushButton("分析")
    page.evaluate_button.setProperty("primary", True)
    page.evaluate_button.clicked.connect(page.evaluate)
    page.conclusion = QLabel()
    page.conclusion.setWordWrap(True)
    page.conclusion.setProperty("coreResult", True)
    page.explanation = QLabel()
    page.explanation.setWordWrap(True)
    page.record_label = QLabel()
    page.record_label.setWordWrap(True)
    page.stale_label = QLabel(INPUT_CHANGED)
    page.stale_label.hide()
    page.view_record_button = QPushButton(VIEW_RECORD)
    page.view_record_button.hide()
    page.view_record_button.clicked.connect(lambda: page.navigator.open_records(
        record_id=page.last_saved_record_id) if page.navigator and page.last_saved_record_id else None)
    page.result_group = QGroupBox("分析结果")
    page.result_group.hide()
    result_layout = QVBoxLayout(page.result_group)
    for widget in (page.stale_label, page.conclusion,
                   page.explanation, page.record_label, page.view_record_button):
        result_layout.addWidget(widget)
    layout.addWidget(page.result_group)
    layout.addStretch()
    page.scroll.setWidget(body)
    outer.addWidget(page.scroll, 1)
    outer.addWidget(page.record_notice)
    outer.addWidget(page.evaluate_button)


def selected_category(combo):
    return combo.currentData() if combo.currentText() == combo.itemText(combo.currentIndex()) else None


def device_identity_fields(on_change):
    group = QGroupBox("基本信息（选填）")
    form = field_form(group)
    edits = {}
    for key, label in (("project_name", "企业/项目名称"), ("equipment_no", "设备编号"),
                       ("location", "安装位置")):
        edit = QLineEdit()
        edit.setObjectName(key)
        edit.textChanged.connect(on_change)
        field_row(form, label, edit)
        edits[key] = edit
    return group, edits


def device_identity_values(edits):
    return {key: edit.text().strip() for key, edit in edits.items() if edit.text().strip()}


def field_form(group):
    form = QFormLayout(group)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setSpacing(12)
    return form


def short_choice_control(combo, label):
    """Expose short lists directly. Clicking the active option clears the field."""
    if not 2 <= combo.count() <= 4 or combo.itemData(0) not in (None, ""):
        return combo
    panel = QWidget()
    combo.setParent(panel)
    combo.hide()
    labels = [combo.itemText(i) for i in range(1, combo.count())]
    layout = QVBoxLayout(panel) if sum(map(len, labels)) > 18 else QHBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    for index, text in enumerate(labels, 1):
        button = QPushButton(text)
        button.setAccessibleName(f"{label}，{text}")
        button.setCheckable(True)
        button.setChecked(combo.currentIndex() == index)
        button.clicked.connect(lambda checked, i=index: combo.setCurrentIndex(i if checked else 0))
        combo.currentIndexChanged.connect(lambda current, b=button, i=index: b.setChecked(current == i))
        layout.addWidget(button)
        if index == 1:
            panel.setFocusProxy(button)
    layout.addStretch()
    return panel


def field_row(form, text, control):
    label = QLabel(text)
    label.setBuddy(control)
    control.setAccessibleName(text)
    label.setWordWrap(True)
    label.setMinimumWidth(190)
    target = control
    if isinstance(control, QComboBox):
        control = short_choice_control(control, text)
        target = control
    elif hasattr(control, "numeric_error"):
        control = numeric_container(control)
    label.setBuddy(target)
    target.setAccessibleName(text)
    form.addRow(label, control)


def responsive_forms(forms, width):
    for form in forms:
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows if width < 680
                              else QFormLayout.RowWrapPolicy.WrapLongRows)


def primary_action(button, enabled):
    button.setProperty("primary", enabled)
    button.style().unpolish(button)
    button.style().polish(button)


@contextmanager
def evaluating(button):
    """仅在提交期间禁用操作，完成后允许下一次独立分析。"""
    enabled, text = button.isEnabled(), button.text()
    button.setEnabled(False)
    button.setText("分析中…")
    button.repaint()
    try:
        yield
    finally:
        button.setText(text)
        button.setEnabled(enabled)
