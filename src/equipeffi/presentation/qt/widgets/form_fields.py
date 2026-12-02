"""专业表单的展示辅助，不选择业务类别或修改输入值。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QCompleter, QFormLayout, QGroupBox, QLabel, QLineEdit, QHBoxLayout, QVBoxLayout, QPushButton, QWidget
from .numeric_input import numeric_container


RECORD_NOTICE = "每次完成分析，自动新增一条记录。"
EMPTY_ANALYSIS_NOTICE = "请先填写设备资料。此次未形成分析记录。"


def searchable_categories(combo):
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    combo.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    combo.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)


def selected_category(combo):
    return combo.currentData() if combo.currentText() == combo.itemText(combo.currentIndex()) else None


def device_identity_fields(on_change):
    group = QGroupBox("基本信息")
    form = field_form(group)
    edits = {}
    for key, label in (("project_name", "企业/项目名称"), ("equipment_no", "设备编号"),
                       ("location", "安装位置")):
        edit = QLineEdit()
        edit.setObjectName(key)
        edit.textChanged.connect(on_change)
        field_row(form, f"{label}（可选）", edit)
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
