"""设置：只显示真实可配置项；**不显示内部机器键名**。

当前真实用户偏好只有日志级别与上次使用的目录（`SettingsService.KEYS`）。
**不制造**无实际价值的设置；普通用户**不得**设置 Numeric precision、rule profile、
calculator、internal ID、canonical version 或任何算法开关——这些不是用户偏好，
而是业务与工程契约，必须由版本化证据固定。

同时提供极简"关于"与运行信息。**不提前**做 installer / update system。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QMessageBox,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....build_identity import software_build_identity
from ..tokens import TOKENS
from ..widgets.page_layout import page_gutter
from ..widgets.collapsible import CollapsibleSection
from ..widgets.supplementary_info import SupplementaryInfo

#: 普通用户**不得**出现的设置项（机械门禁会检查它们不出现在本页）。
FORBIDDEN_SETTING_TOKENS: tuple[str, ...] = (
    "Numeric precision", "numeric_profile", "rule_profile", "calculator",
    "internal_id", "canonical", "EQUIPEFFI_PUMP_DECIMAL50_V2", "算法开关",
)


#: 日志级别内部正式枚举值 → 用户可见中文标签（Owner Phase 8 R1 / UI04）。
#:
#: 覆盖 SettingsService 实际支持的全部级别；若将来新增级别而此处没有映射，
#: 界面会回退显示原值（宁可显示原值，也不隐藏一个真实可选项）。
#: 界面展示顺序：按**严重程度递增**（比字母序更符合用户直觉）。
LOG_LEVEL_ORDER: tuple[str, ...] = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

LOG_LEVEL_LABELS: dict[str, str] = {
    "DEBUG": "调试",
    "INFO": "信息",
    "WARNING": "警告",
    "ERROR": "错误",
    "CRITICAL": "严重错误",
}


def ordered_log_levels(supported) -> list[str]:
    """已知级别按严重程度排序；未知级别追加在后面（不隐藏真实可选项）。"""

    known = [value for value in LOG_LEVEL_ORDER if value in supported]
    extra = sorted(value for value in supported if value not in LOG_LEVEL_ORDER)
    return known + extra


class SettingsPage(QWidget):
    """应用设置 + 关于 + 运行信息。"""

    def __init__(self, settings, service=None, *, app_version: str = "",
                 data_location: Path | None = None, navigator=None,
                 transformer=None, motor=None, compressor=None, boiler=None, extended=None, capabilities=None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.service = service
        self.transformer_service = transformer
        self.motor_service = motor
        self.compressor_service = compressor
        self.boiler_service = boiler
        self.extended_service = extended
        self.capabilities = capabilities
        self.app_version = app_version
        self.data_location = data_location
        self.navigator = navigator

        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("settingsContentScrollArea")
        self.scroll_area.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        page_gutter(layout, self.scroll_area.viewport())
        layout.setSpacing(TOKENS.section_gap)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        heading = QLabel("设置")
        heading.setObjectName("pageHeading")
        self.header_row = QHBoxLayout()
        self.header_row.addWidget(heading, 1)
        layout.addLayout(self.header_row)

        preferences = QGroupBox("数据位置")
        preferences_layout = QVBoxLayout(preferences)

        self.log_level = QComboBox()
        # Owner Phase 8 R1 / UI04：普通界面全部显示中文，不展示英文枚举值。
        # 内部保存值仍是现有正式枚举字符串，**不迁移 settings schema**。
        for value in ordered_log_levels(type(settings).LEVELS):
            self.log_level.addItem(LOG_LEVEL_LABELS.get(value, value), value)
        current = settings.get("log.level", "INFO") or "INFO"
        index = self.log_level.findData(current)
        self.log_level.setCurrentIndex(index if index >= 0 else 0)
        self.log_level.currentIndexChanged.connect(self._save_log_level)


        self.last_directory = QLabel()
        self.last_directory.setWordWrap(True)
        self.last_directory.setTextFormat(Qt.TextFormat.PlainText)
        self.last_directory.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_location_label = QLabel()
        self.data_location_label.setWordWrap(True)
        self.data_location_label.setTextFormat(Qt.TextFormat.PlainText)
        self.data_location_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        preferences_layout.addWidget(self.data_location_label)
        preferences_layout.addWidget(self.last_directory)
        for label, action in (("打开数据目录", lambda: self._open_directory(self.data_location)),
                              ("导出历史备份…", self._backup),
                              ("恢复到空目录…", self._restore)):
            button = QPushButton(label)
            button.setEnabled(self.data_location is not None)
            button.clicked.connect(action)
            preferences_layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        note = QLabel("备份包含单台和批次记录。请另存结果工作簿。恢复只在空目录生成副本，不替换当前数据。")
        note.setWordWrap(True)
        preferences_layout.addWidget(note)

        self.notice = QLabel("")
        self.notice.setWordWrap(True)

        layout.addWidget(preferences)

        about = QGroupBox("应用信息")
        about_layout = QVBoxLayout(about)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setTextFormat(Qt.TextFormat.PlainText)
        self.about.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        about_layout.addWidget(self.about)
        if self.capabilities is not None and self.navigator is not None:
            self.standards_button = QPushButton("查看标准库")
            self.standards_button.clicked.connect(self.navigator.open_standards)
            about_layout.addWidget(self.standards_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.insertWidget(1, about)

        self.runtime_section = CollapsibleSection("高级运行信息")
        runtime = self.runtime_section.content
        runtime_layout = QVBoxLayout(runtime)
        level_label = QLabel("日志级别（自动保存）")
        level_label.setBuddy(self.log_level)
        self.log_level.setAccessibleName("日志级别（自动保存）")
        runtime_layout.addWidget(level_label)
        runtime_layout.addWidget(self.log_level)
        runtime_layout.addWidget(SupplementaryInfo("日志级别说明",
            "调试级别会记录更详细的运行过程，便于排查问题；日志级别不影响能效分析结果。"))
        runtime_layout.addWidget(self.notice)
        self.runtime = QLabel()
        self.runtime.setWordWrap(True)
        self.runtime.setTextFormat(Qt.TextFormat.PlainText)
        self.runtime.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        runtime_layout.addWidget(self.runtime)
        logs = QPushButton("打开日志目录")
        logs.setEnabled(self.data_location is not None)
        logs.clicked.connect(lambda: self._open_directory(self.data_location / "logs"))
        runtime_layout.addWidget(logs, alignment=Qt.AlignmentFlag.AlignLeft)
        self.refresh_button = QPushButton("刷新运行信息")
        self.refresh_button.clicked.connect(self.refresh)
        runtime_layout.addWidget(self.refresh_button)
        layout.addWidget(self.runtime_section)

        layout.addStretch()
        self.scroll_area.setWidget(content)
        page_layout.addWidget(self.scroll_area)
        self._wrapped_labels = (
            self.data_location_label, self.last_directory, self.notice, self.about, self.runtime)
        for label in self._wrapped_labels:
            # 标签按视口宽度换行，避免长路径把内容区撑出水平滚动范围。
            label.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._label_height_timer = QTimer(self)
        self._label_height_timer.setSingleShot(True)
        self._label_height_timer.timeout.connect(self._adjust_wrapped_label_heights)
        self.runtime_section.toggle_button.toggled.connect(lambda _: self._label_height_timer.start(0))
        self.scroll_area.viewport().installEventFilter(self)
        self.refresh()

    def _open_directory(self, directory):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if not directory.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
            QMessageBox.warning(self, "无法打开目录", "请检查目录位置及访问权限。")

    def _backup(self):
        from datetime import datetime
        name = datetime.now().strftime("分析历史_%Y%m%d_%H%M%S.sqlite")
        filename, _ = QFileDialog.getSaveFileName(self, "另存历史备份", name, "历史备份 (*.sqlite)",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            return
        try:
            self.settings.export_history(Path(filename).with_suffix(".sqlite"))
        except Exception:
            QMessageBox.warning(self, "备份失败", "请检查是否已有历史数据库，选择可写位置和未使用的文件名。")
        else:
            QMessageBox.information(self, "备份完成", "已导出历史记录并通过完整性检查。")

    def _restore(self):
        source, _ = QFileDialog.getOpenFileName(self, "选择历史备份", "", "历史备份 (*.sqlite)")
        if not source:
            return
        directory = QFileDialog.getExistingDirectory(self, "选择空目录存放恢复副本")
        if directory:
            try:
                self.settings.restore_history_copy(Path(source), Path(directory))
            except Exception:
                QMessageBox.warning(self, "恢复失败", "请使用有效的历史备份并选择可写空目录。")
            else:
                QMessageBox.information(self, "恢复完成", "已恢复到所选目录。当前使用的数据未变更。")

    def eventFilter(self, watched, event):
        if (watched is self.scroll_area.viewport()
                and event.type() == QEvent.Type.Resize):
            # 等滚动布局分配新宽度后再测量换行高度；定时器随页面一起销毁。
            self._label_height_timer.start(0)
        return super().eventFilter(watched, event)

    def _adjust_wrapped_label_heights(self) -> None:
        for label in self._wrapped_labels:
            if label.width() <= 0 or not label.isVisible():
                continue
            required_height = label.heightForWidth(label.width())
            if required_height >= 0:
                label.setMinimumHeight(required_height)

    # -- 数据 ---------------------------------------------------------------

    def _standard_lines(self) -> list[str]:
        if self.capabilities is not None:
            available = {item.display_code: item for item in self.capabilities if item.available}
            supported = sum(item.support_status == "SUPPORTED" for item in available.values())
            tested = sum(item.support_status == "IMPLEMENTED" for item in available.values())
            return [f"已接入 {len(available)} 项标准（正式支持 {supported} 项标准，测试支持 {tested} 项标准）"]
        overview = self.service.standard_overview() if self.service is not None else None
        lines = []
        if overview is not None and self.transformer_service is None:
            # 兼容未装配变压器服务的既有调用方。
            lines.extend((
                f"当前正式标准：{overview['standard_code']}《{overview['standard_name']}》",
                "适用产品：离心泵（清水泵与石油化工泵使用同一分析流程）",
            ))
        elif overview is not None:
            transformer = self.transformer_service.standard_overview()
            transformer_name = transformer.get(
                "name", "电力变压器能效限定值及能效等级")
            lines.extend((
                "当前接入标准与设备：",
                f"离心泵：{overview['standard_code']}《{overview['standard_name']}》",
                f"电力变压器：{transformer['standard_code']}《{transformer_name}》",
            ))
            status_text = STANDARD_SUPPORT_LABELS.get(transformer.get("support_status"), "未开放")
            lines.append(f"电力变压器软件状态：{status_text}")
        if self.motor_service is not None:
            overviews = getattr(self.motor_service, "standard_overviews",
                                lambda: [self.motor_service.standard_overview()])()
            standards = [f"{entry['standard_code']}（{STANDARD_SUPPORT_LABELS[entry['support_status']]}）"
                         for entry in overviews if entry.get("support_status") in STANDARD_SUPPORT_LABELS]
            if standards:
                lines.append("电动机：" + "；".join(standards))
        if self.boiler_service is not None:
            overview = self.boiler_service.standard_overview()
            state = STANDARD_SUPPORT_LABELS.get(overview.get("support_status"), "未开放")
            lines.append(f"锅炉：{overview['standard_code']}（{state}）")
        if self.compressor_service is not None:
            overview = self.compressor_service.standard_overview()
            state = STANDARD_SUPPORT_LABELS.get(overview.get("support_status"), "未开放")
            lines.append(f"空压机：{overview['standard_code']}（{state}）")
        if self.extended_service is not None:
            for item in self.extended_service.standard_overviews():
                state = STANDARD_SUPPORT_LABELS.get(item.get("support_status"), "未开放")
                lines.append(f"{item['name']}：{item['standard_code']}（{state}）")
        return lines

    def refresh(self) -> None:
        candidate = software_build_identity().get("candidate_build_id")
        standard_lines = [line.replace("—", "-") for line in self._standard_lines()]
        self.about.setText("\n".join([f"应用版本：{self.app_version or '—'}", *standard_lines]))

        # 普通用户不得看到内部机器键名（last.directory / window.geometry /
        # window.state / log.level 等）。只展示业务中文名称与真实路径。
        location = str(self.data_location) if self.data_location else "（未能确定，请检查安装）"
        self.data_location_label.setText(f"数据存储位置：{location}")
        runtime_lines = [f"运行日志位置：{self.data_location / 'logs'}"
                         if self.data_location else "运行日志位置：未能确定，请检查安装。"]
        if candidate:
            runtime_lines.append(f"候选构建：{candidate}")
        self.runtime.setText("\n".join(runtime_lines))

        last = self.settings.get("last.directory", "")
        self.last_directory.setText(
            f"上次选择文件的目录：{last or '暂无'}")
        self._adjust_wrapped_label_heights()

    # -- 动作 ---------------------------------------------------------------

    def _save_log_level(self, _index: int) -> None:
        # 保存的是 **data（内部正式枚举值）**，因此重启后仍能正确恢复；
        # 界面上看到的始终是中文标签。
        value = self.log_level.currentData()
        if value is None:
            return
        try:
            self.settings.set("log.level", value)
        except Exception:
            import logging
            logging.getLogger("equipeffi.qt.settings").exception("设置保存失败")
            self.notice.setText("设置未保存，请检查数据目录是否可写，然后重试。")
            return
        self.notice.setText("已保存。")
