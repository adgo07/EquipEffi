"""Excel 导入（批量输入/输出）页 — Phase 8。

产品流程（Owner Phase 8B / G08；M2 简化）
----------------------------------------
```text
输出空白模板 → 选择 Excel（自动轻检查 + 自动输出路径）→ 批量评价
             → 自动生成新结果文件 → 打开结果 / 打开所在文件夹
```

M2 起**不再要求**用户先点一次独立的「导入检查」：选择文件时自动完成同一个检查，
检查结果直接显示在界面上。检查本身仍然存在，只是自动发生（不新增填写项、
不把提醒变成确认框）。

刻意保持简单：**不**询问"泵多少行？变压器多少行？电机多少行？"，
**不**逐 Sheet 扩容——模板本身承担统一容量机制（Excel Table + 语义式 Reader）。

页面通过 Application 检查所选工作簿，并将已装配标准的评价结果写入新工作簿。
一次批量评价形成一条批次总结记录。
"""
from __future__ import annotations

from contextlib import nullcontext
import csv
from functools import partial
import logging
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import category, normalize
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSortFilterProxyModel, QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHeaderView, QHBoxLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QLayout,
    QWidget, QScrollArea, QGridLayout, QProgressBar, QSizePolicy,
)

from ....application.ports.batch_workbook import (
    BatchWorkbookUserError, CorruptBatchWorkbookError, UnsupportedBatchWorkbookError,
)
from ....application.services.batch_summary_formatter import (
    batch_balance_lines, combine_standard_summaries, conclusion_group_rows, location_comparison_rows,
)
from ....application.services.batch_workbook_service import BatchCancelled, BatchProgress, publish_batch_file
from ..labels import user_facing_issue_kind
from ..tokens import TOKENS
from ..widgets.page_layout import page_gutter
from ..style import heading, icon
from ..widgets.supplementary_info import SupplementaryInfo

SYSTEM_FAILURE_TEXT = "批量评价未能完成，请检查工作簿或联系技术人员。"
TEMPLATE_ERROR_TEXT = "工作簿与本软件的模板不兼容。请导出空白模板，将设备数据填入对应工作表后重新选择。"
CORRUPT_WORKBOOK_TEXT = "无法读取该 Excel 工作簿。请在 Excel 中打开并另存为 .xlsx，或重新取得完整文件后再选择。"
ISSUE_HEADERS = ("工作表", "行号", "类型", "字段", "原因", "数量（台）", "单元格", "当前值", "允许值")
CONCLUSIONS = ("1级", "2级", "3级", "未达3级", "达到限定值", "未达到限定值", "不在范围", "无法判定")


def _open_path(path: Path) -> bool:
    """用系统默认方式打开文件或目录（跨平台，不依赖 Windows-only API）。"""

    try:
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
    except Exception:  # noqa: BLE001 - 打不开不是业务失败
        logging.getLogger("equipeffi.qt.batch").exception("打开路径失败：%s", path)
        return False

def _file_error(error: Exception, fallback: str) -> str:
    if isinstance(error, FileExistsError):
        return "结果文件已存在，请选择新的输出文件名。"
    if isinstance(error, PermissionError):
        return "无法访问文件，请检查文件权限，或关闭占用工作簿的程序后重试。"
    if isinstance(error, FileNotFoundError):
        return "找不到文件，请重新选择工作簿。"
    if isinstance(error, (CorruptBatchWorkbookError, BadZipFile, ParseError)):
        return CORRUPT_WORKBOOK_TEXT
    if isinstance(error, UnsupportedBatchWorkbookError):
        return TEMPLATE_ERROR_TEXT
    if isinstance(error, BatchWorkbookUserError):
        return str(error)
    return fallback


def _issue_values(issue):
    sheet = getattr(issue, "sheet_name", None) or "离心泵"
    return (
        sheet,
        issue.row_number,
        user_facing_issue_kind(issue.kind),
        getattr(issue, "field_label", ""),
        "请重试。如仍失败，请联系技术人员。" if issue.kind == "EXECUTION_ERROR" else issue.reason,
        getattr(issue, "quantity", None),
        "、".join(f"{sheet}!{cell}" for cell in getattr(issue, "cells", ())),
        "、".join(map(str, getattr(issue, "current_values", ()))),
        "、".join(map(str, getattr(issue, "allowed_values", ()))),
    )


def _issue_table_values(issue):
    values = list(_issue_values(issue))
    if not values[6]:
        values[6] = f"{values[0]} · 第{values[1]}行"
    return values


def _csv_value(value):
    if isinstance(value, str):
        for character in value:
            if category(character) in {"Cc", "Cf"} or normalize("NFKC", character) in {"=", "+", "-", "@"}:
                return "'" + value
            if not character.isspace():
                break
    return value


class _DetailsTableModel(QAbstractTableModel):
    def __init__(self, headers, rows, parent=None, *, project_row=None):
        super().__init__(parent)
        self.headers = headers
        self.rows = rows
        self.project_row = project_row

    def value(self, index):
        row = self.rows[index.row()]
        values = self.project_row(row) if self.project_row else row
        return values[index.column()]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            value = self.value(index)
            return str(value) if value not in (None, "") else "—"
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return super().headerData(section, orientation, role)


class _DetailsFilter(QSortFilterProxyModel):
    def lessThan(self, left, right):
        model = self.sourceModel()
        first = model.value(left)
        second = model.value(right)
        if isinstance(first, int) and isinstance(second, int):
            return first < second
        return super().lessThan(left, right)


class _QuantityItem(QTableWidgetItem):
    def __init__(self, value: int):
        super().__init__(str(value))
        self.value = value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        if isinstance(other, _QuantityItem):
            return self.value < other.value
        return super().__lt__(other)


class _BatchWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    progress = Signal(int, int, object, bool)

    def __init__(self, operation, fallback, *, track_progress=False):
        super().__init__()
        self.operation = operation
        self.fallback = fallback
        self.control = BatchProgress(self.progress.emit) if track_progress else None

    def run(self) -> None:
        try:
            result = self.operation(progress=self.control) if self.control is not None else self.operation()
        except BatchCancelled:
            self.cancelled.emit()
            return
        except Exception as error:
            logging.getLogger("equipeffi.qt.batch").exception("工作簿处理失败")
            self.failed.emit(_file_error(error, self.fallback))
            return
        self.finished.emit(result)


class BatchPage(QWidget):
    """Excel 导入 / 批量评价页。"""

    #: 后台线程**真正退出**后发出；主窗口用它完成延迟关闭。
    background_idle = Signal()

    #: 记住上次使用目录的设置键。**复用既有设置键**（`SettingsService.KEYS`
    #: 已包含 `last.directory`），不新增设置 schema、不建最近文件系统。
    LAST_DIR_SETTING = "last.directory"

    def __init__(self, batch, navigator=None,
                 settings=None, external_launch_context=None, testing_standards=(), supported_count=None):
        super().__init__()
        self.batch = batch
        self.navigator = navigator
        #: 可选的设置服务：只用于记住上次选择的目录
        self.settings = settings
        self.testing_standards = testing_standards
        self.supported_count = supported_count
        self._external_launch_context = external_launch_context or nullcontext
        self.last_result = None
        #: 后台执行状态（None 表示空闲）
        self._thread = None
        self._worker = None
        self._close_deferred = False
        self._build()

    # -- 构建 --------------------------------------------------------------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        page_gutter(layout, scroll.viewport())
        layout.setSpacing(TOKENS.section_gap)
        layout.addWidget(heading("设备批量评价"))
        template_box = QGroupBox("1　准备设备清单")
        template_layout = QVBoxLayout(template_box)
        identity = getattr(self.batch, "template_identity", {})
        version = identity.get("template_version", "")
        title_parts = ["空白模板"]
        if version:
            title_parts.append(version)
        if revision := identity.get("download_layout_revision"):
            title_parts.append("填报版")
            generation = revision.rsplit(".v", 1)[-1]
            if generation.isdecimal():
                title_parts.append(generation)
        self.template_title = " ".join(title_parts)
        sheet_count = getattr(self.batch, "template_device_sheet_count", None)
        instructions = "用 WPS 按设备分表填报，电动机按类别选标准。工作表与填法见「模板说明」。"
        description = f"含 {sheet_count} 张设备表。{instructions}" if sheet_count else instructions
        coverage = "" if self.supported_count is None else f"正式支持 {self.supported_count} 项，测试支持 {len(self.testing_standards)} 项　·　"
        self.template_label = QLabel(f"{self.template_title}\n{coverage}{description}")
        self.template_label.setWordWrap(True)
        template_layout.addWidget(self.template_label)
        self.testing_info = SupplementaryInfo("查看测试支持的标准", "\n".join(self.testing_standards))
        self.testing_info.toggle_button.setText(f"查看测试支持的标准（{len(self.testing_standards)} 项）")
        template_layout.addWidget(self.testing_info)
        self.template_button = QPushButton("导出空白模板")
        self.template_button.setIcon(icon("download"))
        self.template_button.clicked.connect(self.export_blank_template)
        template_layout.addWidget(self.template_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.template_status = QLabel()
        self.template_status.setWordWrap(True)
        self.template_status.setTextFormat(Qt.TextFormat.PlainText)
        self.template_status.hide()
        template_layout.addWidget(self.template_status)
        layout.addWidget(template_box)
        picker = QGroupBox("2　选择已填工作簿")
        picker_layout = QVBoxLayout(picker)
        source_label = QLabel("输入工作簿")
        picker_layout.addWidget(source_label)
        self.source_edit = QLineEdit()
        source_label.setBuddy(self.source_edit)
        self.source_edit.setReadOnly(True)
        self.source_edit.setPlaceholderText("未选择文件（.xlsx）")
        self.source_edit.textChanged.connect(self._invalidate_source)
        file_row = QHBoxLayout()
        file_row.addWidget(self.source_edit, 1)
        self.source_button = QPushButton("选择工作簿…")
        self.source_button.clicked.connect(self._pick_source)
        file_row.addWidget(self.source_button)
        picker_layout.addLayout(file_row)
        self.target_toggle = QPushButton("更改输出位置…")
        self.target_toggle.setCheckable(True)
        self.target_toggle.toggled.connect(self._toggle_target_row)
        picker_layout.addWidget(self.target_toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self.target_row_widget = QWidget()
        target_row = QVBoxLayout(self.target_row_widget)
        target_row.setContentsMargins(0, 0, 0, 0)
        target_label = QLabel("结果文件路径")
        target_row.addWidget(target_label)
        self.target_edit = QLineEdit()
        target_label.setBuddy(self.target_edit)
        self.target_edit.setPlaceholderText("留空则自动生成新文件")
        target_row.addWidget(self.target_edit)
        self.target_button = QPushButton("另存为…")
        self.target_button.clicked.connect(self._pick_target)
        target_row.addWidget(self.target_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.target_row_widget.hide()
        picker_layout.addWidget(self.target_row_widget)
        layout.addWidget(picker)
        check = QGroupBox("3　核对行数并评价")
        check_layout = QVBoxLayout(check)
        self.check_label = QLabel()
        self.check_label.setWordWrap(True)
        self.check_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.check_label.setTextFormat(Qt.TextFormat.PlainText)
        self.check_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        check_layout.addWidget(self.check_label)
        self.preflight_hint = QLabel("选择已填工作簿后，请在此核对各设备表的数据行数。")
        check_layout.addWidget(self.preflight_hint)
        self.sheet_counts = QTableWidget()
        self.sheet_counts.setAccessibleName("各设备表行数")
        self.sheet_counts.verticalHeader().hide()
        self.sheet_counts.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sheet_counts.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.sheet_counts.hide()
        check_layout.addWidget(self.sheet_counts)
        self.template_help_button = QPushButton("打开模板说明")
        self.template_help_button.clicked.connect(self._show_template_help)
        self.template_help_button.hide()
        check_layout.addWidget(self.template_help_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.unprocessed_info = SupplementaryInfo("未参与评价的工作表")
        check_layout.addWidget(self.unprocessed_info)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("批量评价进度")
        self.progress.hide()
        check_layout.addWidget(self.progress)
        self.run_button = QPushButton("批量评价")
        self.run_button.setProperty("primary", True)
        self.run_button.clicked.connect(self.start_run)
        self.cancel_button = QPushButton("取消评价")
        self.cancel_button.clicked.connect(self._cancel_run)
        self.cancel_button.hide()
        record_notice = QLabel("完成评价后另存结果工作簿，并新增一条批次记录。")
        record_notice.setWordWrap(True)
        check_layout.addWidget(record_notice)
        run_actions = QHBoxLayout()
        run_actions.addWidget(self.run_button)
        run_actions.addWidget(self.cancel_button)
        run_actions.addStretch()
        check_layout.addLayout(run_actions)
        layout.addWidget(check)
        self.result_box = result_box = QGroupBox("本批评价结果")
        self.result_box.hide()
        result_layout = QVBoxLayout(result_box)
        self.coverage_label = QLabel()
        self.coverage_label.setWordWrap(True)
        self.coverage_label.setStyleSheet("font-size:20px; font-weight:600; color:#18364F;")
        result_layout.addWidget(self.coverage_label)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        result_layout.addWidget(self.summary_label)
        self.sheet_filter = QComboBox()
        self.sheet_filter.setAccessibleName("选择结果统计范围")
        self.sheet_filter.currentIndexChanged.connect(self._show_grouped_results)
        self.sheet_filter.hide()
        result_layout.addWidget(self.sheet_filter, alignment=Qt.AlignmentFlag.AlignLeft)
        self.result_table = QTableWidget()
        self.result_table.setAccessibleName("各工作表评价结果")
        self.result_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.result_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.result_table.verticalHeader().hide()
        self.result_table.verticalHeader().setDefaultSectionSize(32)
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.result_table.setMinimumHeight(210)
        self.result_table.setMaximumHeight(280)
        self.result_table.hide()
        result_layout.addWidget(self.result_table)
        self.issue_label = QLabel()
        self.issue_label.setWordWrap(True)
        self.issue_label.setTextFormat(Qt.TextFormat.PlainText)
        result_layout.addWidget(self.issue_label)
        self.open_source_button = QPushButton("打开输入工作簿")
        self.open_source_button.clicked.connect(self.open_source_for_correction)
        self.open_source_button.hide()
        self.view_issues_button = QPushButton("查看问题清单")
        self.view_issues_button.clicked.connect(self._view_issues)
        self.export_issues_button = QPushButton("导出问题清单")
        self.export_issues_button.clicked.connect(self._export_issues)
        self.locations_button = QPushButton("查看安装位置分布")
        self.locations_button.clicked.connect(self._view_locations)
        self.extra_actions = QWidget()
        issue_actions = QHBoxLayout(self.extra_actions)
        issue_actions.setContentsMargins(0, 0, 0, 0)
        for button in (self.export_issues_button, self.open_source_button, self.locations_button):
            button.hide()
            issue_actions.addWidget(button)
        issue_actions.addStretch()
        self.extra_actions.hide()
        self.extra_toggle = QPushButton("更多操作…")
        self.extra_toggle.setToolTip("导出问题清单、打开输入工作簿、查看安装位置分布")
        self.extra_toggle.setCheckable(True)
        self.extra_toggle.toggled.connect(self.extra_actions.setVisible)
        result_layout.addWidget(self.extra_actions)
        self.issue_export_status = QLabel()
        self.issue_export_status.setWordWrap(True)
        self.issue_export_status.setTextFormat(Qt.TextFormat.PlainText)
        self.issue_export_status.hide()
        result_layout.addWidget(self.issue_export_status)
        actions = QHBoxLayout()
        self.open_result_button = QPushButton("打开结果工作簿")
        self.open_result_button.setProperty("primary", True)
        self.open_result_button.clicked.connect(self.open_result)
        self.open_folder_button = QPushButton("打开所在文件夹")
        self.open_folder_button.clicked.connect(self.open_result_folder)
        self.open_record_button = QPushButton("查看批次记录")
        self.open_record_button.clicked.connect(self.open_batch_record)
        for button in (self.open_result_button, self.open_folder_button, self.open_record_button):
            button.setEnabled(False)
            actions.addWidget(button)
        self.view_issues_button.hide()
        actions.insertWidget(0, self.view_issues_button)
        actions.addStretch()
        result_layout.insertLayout(2, actions)
        self.preparation_boxes = (template_box, picker, check)
        self.retry_button = QPushButton("重新评价本文件")
        self.retry_button.clicked.connect(self._review_again)
        self.choose_another_button = QPushButton("选择其他工作簿…")
        self.choose_another_button.clicked.connect(self._pick_source)
        next_batch = QHBoxLayout()
        next_batch.addWidget(self.retry_button)
        next_batch.addWidget(self.choose_another_button)
        next_batch.addWidget(self.extra_toggle)
        next_batch.addStretch()
        result_layout.addLayout(next_batch)
        layout.addWidget(result_box)
        layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.last_check = None
        self._update_run_enabled()

    def _review_again(self):
        source = self.source_edit.text().strip()
        if not source or self.busy or self._thread is not None:
            return
        previous = self.result_path()
        if previous and self.resolve_target() == previous:
            # 保留用户上次选择的目录，新批次使用不同的结果文件名。
            suggested = previous.parent / self.default_target_name().name
            self.target_edit.setText(str(suggested))
            self.target_toggle.setChecked(True)
        self.set_source(source, background=True)

    def _update_run_enabled(self):
        self.run_button.setEnabled(bool(self.source_edit.text().strip()) and not self.busy and self._thread is None)

    def _invalidate_source(self, *_):
        had_previous = self.last_result is not None or self.last_check is not None
        self.last_result = None
        self.last_check = None
        self.sheet_counts.hide()
        self.unprocessed_info.set_content("")
        self.template_help_button.hide()
        self._reset_quick_actions()
        self._update_run_enabled()
        for box in self.preparation_boxes:
            box.show()
        self.result_box.hide()
        self.summary_label.setText("已更换文件，请重新评价。" if had_previous else "")
        self._clear_result_details()

    def open_batch_record(self):
        if self.navigator and self.last_result and self.last_result.batch_record_saved:
            self.navigator.open_batch_record(self.last_result.batch_record_id)

    # -- 输出空白模板 ------------------------------------------------------

    def export_blank_template(self) -> str | None:
        """一次操作复制 package 内正式 V6 模板；**不**询问任何行数。"""

        default = Path.home() / f"设备能效分析{self.template_title}.xlsx"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "输出空白模板", str(default), "Excel 工作簿 (*.xlsx)",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not chosen:
            return None
        destination = Path(chosen)
        if destination.suffix.lower() != ".xlsx":
            self.template_status.setText("请将空白模板保存为 .xlsx 工作簿。")
            self.template_status.show()
            return None
        try:
            try:
                target = self.batch.export_blank_template(destination)
            except FileExistsError:
                answer = QMessageBox.question(
                    self, "替换工作簿", f"{destination.name} 已存在。用空白模板替换后，原工作簿中的数据将被覆盖。是否替换？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return None
                target = self.batch.export_blank_template(destination, overwrite=True)
        except Exception as error:  # noqa: BLE001 - UI 只提示，真实原因进日志
            import logging

            logging.getLogger("equipeffi.qt.batch").exception("输出空白模板失败")
            self.template_status.setText(_file_error(error, "无法输出模板，请检查保存位置。"))
            self.template_status.show()
            return None
        self.template_status.setText(f"已输出空白模板：{target}")
        self.template_status.show()
        return str(target)

    def _show_template_help(self) -> None:
        QMessageBox.information(
            self, "模板填写说明",
            "在本页导出空白模板，查阅工作簿中的「注意事项」和「模板说明」。"
            "在对应设备工作表填写数据，数量须为正整数。"
            "保留工作表名称与标题行，保存后重新选择工作簿。")

    # -- 选择与检查 --------------------------------------------------------

    def _last_directory(self) -> str:
        """上次使用过的目录（复用既有 settings，不新增最近文件系统）。"""

        if self.settings is None:
            return ""
        try:
            return self.settings.get(self.LAST_DIR_SETTING) or ""
        except Exception:  # noqa: BLE001 - 设置不可用不影响主流程
            return ""

    def _remember_directory(self, path: str | Path) -> None:
        if self.settings is None:
            return
        try:
            self.settings.set(self.LAST_DIR_SETTING, str(Path(path).parent))
        except Exception:  # noqa: BLE001 - 记住偏好失败不阻塞用户操作
            logging.getLogger("equipeffi.qt.batch").exception("记住上次目录失败")

    def _pick_source(self) -> None:
        if self.busy or self._thread is not None:
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self, "选择要批量评价的工作簿", self._last_directory(),
            "Excel 工作簿 (*.xlsx)")
        if chosen:
            self.set_source(chosen, background=True)

    def _pick_target(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, "选择结果工作簿保存位置", str(self.default_target_name()),
            "Excel 工作簿 (*.xlsx)")
        if chosen:
            self.target_edit.setText(chosen)
            self._remember_directory(chosen)

    def _toggle_target_row(self, shown: bool) -> None:
        """展开输出位置输入框；只在为空时填入建议路径（不覆盖用户已选）。"""

        self.target_row_widget.setVisible(bool(shown))
        if shown and not self.target_edit.text().strip():
            self.target_edit.setText(str(self.default_target_name()))

    def set_source(self, path: str | Path, *, background: bool = False) -> None:
        """选中输入工作簿：**自动**轻检查并自动生成默认输出路径。

        M2：不再要求用户先点一次独立的「导入检查」；同一个检查在选中时自动执行，
        结果直接显示。检查只读取文件，不写任何东西、不产生批次记录。
        """

        if self.busy or self._thread is not None:
            return
        self._invalidate_source()
        self.preflight_hint.hide()
        self.source_edit.blockSignals(True)
        self.source_edit.setText(str(path))
        self.source_edit.blockSignals(False)
        self._update_run_enabled()
        self._remember_directory(path)
        # 输出路径**不在选中时预填**：留空即表示"自动生成"，运行时才计算。
        # 这样用户手动设置过的位置永远不会被静默覆盖。
        self._reset_quick_actions()
        if background:
            self._start_worker(
                partial(self.batch.preflight_workbook, Path(path)), self._render_preflight,
                self._preflight_failed, "正在检查工作簿…", "无法读取工作簿，请检查模板和文件格式。",
            )
        else:
            self.check_import()

    def resolve_target(self) -> Path | None:
        """本次实际写入的目标路径：用户指定优先，否则自动生成。

        `None` 表示交给批量服务按默认规则命名（带时间戳，绝不覆盖输入）。
        """

        explicit = self.target_edit.text().strip()
        return Path(explicit) if explicit else None

    def default_target_name(self) -> Path:
        source = self.source_edit.text().strip()
        if not source:
            return Path("结果.xlsx")
        return Path(self.batch.default_destination(Path(source)))

    def check_import(self):
        """轻检查：只读取并报告，不写任何文件、不产生批次记录。

        可以由「选择文件」自动触发，也可以由测试/调用方直接调用。
        """

        self.last_check = None
        self.sheet_counts.hide()
        self.unprocessed_info.set_content("")
        source = self.source_edit.text().strip()
        if not source:
            self.check_label.setText("请先选择要批量评价的工作簿。")
            return None
        if not Path(source).exists():
            self.check_label.setText("找不到该文件，请重新选择。")
            return None
        try:
            workbook = self.batch.preflight_workbook(Path(source))
        except Exception as error:  # noqa: BLE001 - UI 只提示，真实原因进日志
            import logging

            logging.getLogger("equipeffi.qt.batch").exception("导入检查失败")
            self._preflight_failed(_file_error(error, "无法读取工作簿，请检查模板和文件格式。"))
            return None
        self._render_preflight(workbook)
        return workbook

    def _preflight_failed(self, message):
        self.check_label.setText(message)
        self.template_help_button.setVisible(message == TEMPLATE_ERROR_TEXT)

    def _render_preflight(self, workbook):
        self.last_check = workbook
        self.template_help_button.hide()
        sheets = getattr(workbook, "sheets", None)
        if sheets is None:
            row_count = len(workbook.rows)
            sheet_counts = []
        else:
            sheet_counts = [(name, len(sheet.rows)) for name, sheet in sheets.items() if sheet.rows]
            row_count = sum(count for _, count in sheet_counts)
        lines = [f"待评价 {row_count} 行"]
        preflight_counts = getattr(self.batch, "preflight_counts", None)
        detail = preflight_counts(workbook) if preflight_counts else {}
        if detail:
            known = sum(item.known_quantity for item in detail.values())
            invalid = sum(item.invalid_quantity_rows for item in detail.values())
            standards = {code for item in detail.values() for code in item.standards}
            lines[0] = f"已知 {known} 台　·　待评价 {row_count} 行　·　涉及 {len(standards)} 项标准"
            if invalid:
                lines.append(f"{invalid} 行数量缺失或无效，未计入已知台数。请在输入工作簿中修正数量。")
        if sheet_counts:
            if len(sheet_counts) > 1:
                lines[0] += f"　·　{len(sheet_counts)} 张设备表"
            if detail or len(sheet_counts) > 4:
                table = self.sheet_counts
                table.clear()
                headers = ("设备工作表", "数据行", "已知台数", "对应标准") if detail else ("设备工作表", "数据行")
                table.setColumnCount(len(headers))
                table.setHorizontalHeaderLabels(headers)
                table.setRowCount(len(sheet_counts))
                for index, (name, count) in enumerate(sheet_counts):
                    values = [name, str(count)]
                    if detail:
                        item = detail[name]
                        values.extend((str(item.known_quantity), "、".join(item.standards) or "待确定"))
                    for column, value in enumerate(values):
                        table.setItem(index, column, QTableWidgetItem(value))
                header = table.horizontalHeader()
                header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
                header.setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.Stretch)
                table.verticalHeader().setDefaultSectionSize(32)
                table.setFixedHeight(48 + min(6, len(sheet_counts)) * 32 + 4)
                table.show()
            else:
                lines.append("　".join(f"{name} {count} 行" for name, count in sheet_counts))
        unprocessed = getattr(workbook, "unprocessed_sheets", ())
        self.unprocessed_info.set_content(
            "以下工作表原样保留：" + "、".join(unprocessed) if unprocessed else "")
        lines.extend(getattr(workbook, "compatibility_messages", ()))
        self.check_label.setText("\n".join(lines))
        self.check_label.updateGeometry()

    def _view_issues(self) -> None:
        if self.last_result is None:
            return
        self._show_details_table(
            "问题清单", ISSUE_HEADERS, self.last_result.summary.issues,
            "搜索工作表、行号、字段或原因", stretch=4, widths=(90, 52, 82, 95, 0, 74, 160, 98, 126),
            project_row=_issue_table_values)

    def _view_locations(self) -> None:
        if self.last_result is None:
            return
        summary = self.last_result.summary
        whole_batch = {key: getattr(summary, key, None) for key in (
            "location_quantities", "location_unspecified_quantity", "location_standard_summaries",
        )}
        scopes = [("整批", whole_batch)]
        scopes.extend((sheet["sheet_name"], sheet) for sheet in getattr(summary, "sheets", ()))
        groups = [(scope, location, code, counts) for scope, data in scopes
                  for location, code, counts in location_comparison_rows(data)]
        labels = {label for _, _, code, counts in groups if code
                  for label in counts.get("conclusion_quantities", {})}
        conclusions = [label for label in CONCLUSIONS if label in labels]
        conclusions.extend(sorted(labels.difference(CONCLUSIONS)))
        rows = []
        for scope, location, code, counts in groups:
            distribution = counts.get("conclusion_quantities", {}) if code else None
            rows.append((
                scope, location or "（未填写）",
                "未记录" if code is None else (code.replace("-", "—") if code else "标准未确定"),
                counts["total_quantity"], counts.get("input_error_quantity"), counts.get("execution_error_quantity"),
                *(distribution.get(label) if distribution is not None else None for label in conclusions),
            ))
        self._show_details_table(
            "安装位置分布",
            ("统计范围", "安装位置", "标准号", "有效数量（台）", "输入错误（台）", "执行失败（台）", *conclusions),
            rows, "搜索位置、标准或工作表", stretch=None,
            widths=(105, 145, 148, 118, 118, 118, *((65,) * len(conclusions))),
            description="按同一标准比较车间。数量无效的行见问题清单。空白位置计为「未填写」。")

    def _show_details_table(self, title, headers, rows, search_hint, *, stretch, widths,
                            description="", project_row=None) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        if description:
            layout.addWidget(QLabel(description))
        search = QLineEdit()
        search.setPlaceholderText(search_hint)
        search.setAccessibleName(search_hint)
        layout.addWidget(search)
        table = QTableView()
        table.setAccessibleName(title)
        model = _DetailsTableModel(headers, rows, table, project_row=project_row)
        filtered = _DetailsFilter(table)
        filtered.setSourceModel(model)
        filtered.setFilterKeyColumn(-1)
        filtered.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        table.setModel(filtered)
        table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        table.setSortingEnabled(True)
        table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(44)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        if stretch is not None:
            table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate(widths):
            if width:
                table.setColumnWidth(column, width)
        layout.addWidget(table)
        if headers == ISSUE_HEADERS:
            detail = QLabel()
            detail.setTextFormat(Qt.TextFormat.PlainText)
            detail.setWordWrap(True)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            def selected_values():
                index = filtered.mapToSource(table.currentIndex())
                return _issue_values(rows[index.row()]) if index.isValid() else None

            open_input = QPushButton("复制地址并打开输入簿")
            open_input.setToolTip("打开原工作簿后，按 Ctrl+G 粘贴地址定位")
            copy_address = QPushButton("复制单元格地址")
            copy_address.setToolTip("在 WPS 或 Excel 的定位框粘贴此地址")
            copy_address.setEnabled(False)

            def copy_selected_address():
                index = filtered.mapToSource(table.currentIndex())
                if index.isValid():
                    issue = rows[index.row()]
                    sheet = (getattr(issue, "sheet_name", None) or "离心泵").replace("'", "''")
                    cells = getattr(issue, "cells", ())
                    if cells:
                        QApplication.clipboard().setText(f"'{sheet}'!{cells[0]}")

            def open_input_cell():
                copy_selected_address()
                if self.open_source_for_correction():
                    detail.setText("已复制地址。在输入工作簿按 Ctrl+G，粘贴地址并回车定位。")
                else:
                    detail.setText(self.check_label.text())

            open_input.clicked.connect(open_input_cell)
            copy_address.clicked.connect(copy_selected_address)
            allowed = SupplementaryInfo("允许值")
            allowed.toggle_button.setText("查看允许值")
            header = table.horizontalHeader()
            for visual, logical in enumerate((6, 4, 7, 3, 2, 5, 0, 1, 8)):
                header.moveSection(header.visualIndex(logical), visual)
            for column in (0, 1, 2, 8):
                table.setColumnHidden(column, True)

            def show_issue(*_):
                values = selected_values()
                open_input.setEnabled(bool(values and values[6]))
                copy_address.setEnabled(bool(values and values[6]))
                allowed.set_content(str(values[8]) if values and values[8] else "")
                if values:
                    detail.setText("\n".join(f"{headers[i]}：{values[i]}" for i in (4, 7, 6, 2)
                                            if values[i] is not None and values[i] != ""))
                else:
                    detail.clear()

            table.selectionModel().currentRowChanged.connect(show_issue)
            layout.addWidget(detail)
            tools = QHBoxLayout()
            tools.addWidget(open_input)
            tools.addWidget(copy_address)
            tools.addWidget(allowed)
            tools.addStretch()
            layout.addLayout(tools)
            if rows:
                table.selectRow(0)
        count = QLabel(f"共 {len(rows)} 条")
        layout.addWidget(count)

        def apply_filter():
            filtered.setFilterFixedString(search.text().strip())
            count.setText(f"显示 {filtered.rowCount()} 条，共 {len(rows)} 条")

        filter_timer = QTimer(dialog)
        filter_timer.setSingleShot(True)
        filter_timer.timeout.connect(apply_filter)
        search.textChanged.connect(lambda _text: filter_timer.start(150))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        available = self.screen().availableGeometry()
        dialog.resize(min(1160, int(available.width() * .92)), min(680, int(available.height() * .85)))
        dialog.exec()
        dialog.deleteLater()

    def _export_issues(self) -> None:
        if self.last_result is None:
            return
        source = Path(self.last_result.source_workbook)
        chosen, _ = QFileDialog.getSaveFileName(
            self, "导出问题清单", str(source.with_name(f"{source.stem}_问题清单.csv")),
            "CSV 文件 (*.csv)", options=QFileDialog.Option.DontConfirmOverwrite)
        if not chosen:
            return
        path = Path(chosen)
        if path.suffix.lower() != ".csv":
            path = path.with_suffix(".csv")
        try:
            with TemporaryDirectory(dir=path.parent, prefix=".equipeffi-csv-", ignore_cleanup_errors=True) as directory:
                temporary = Path(directory) / "issues.csv"
                with temporary.open("w", encoding="utf-8-sig", newline="") as output:
                    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
                    writer.writerow(ISSUE_HEADERS)
                    for issue in self.last_result.summary.issues:
                        writer.writerow(_csv_value(value) for value in _issue_values(issue))
                publish_batch_file(temporary, path)
        except (OSError, UnicodeError) as error:
            logging.getLogger("equipeffi.qt.batch").exception("导出问题清单失败")
            message = ("该文件已存在，请选择新的文件名。" if isinstance(error, FileExistsError)
                       else "无法导出问题清单，请检查保存位置和访问权限。")
        else:
            message = f"已导出问题清单：{path}"
        self.issue_export_status.setText(message)
        self.issue_export_status.show()

    # -- 完成后快捷操作 ----------------------------------------------------

    def _reset_quick_actions(self) -> None:
        self.open_result_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
        self.open_record_button.setEnabled(False)
        self.open_source_button.hide()

    @staticmethod
    def _completion_message(result) -> str:
        if result.batch_record_saved:
            return "批量评价已完成，结果工作簿和批次总结记录均已保存。"
        return (
            "批量评价已完成，但批次总结记录保存失败；详情见下方提示。"
        )

    def result_path(self) -> Path | None:
        """上次成功生成的结果工作簿路径（没有则 None）。"""

        result = self.last_result
        path = getattr(result, "result_workbook", None) if result is not None else None
        return Path(path) if path else None

    def _try_open_path(self, path: Path) -> bool:
        # 装配层注入打包环境清理；界面不依赖平台实现。
        try:
            with self._external_launch_context():
                return _open_path(path)
        except Exception:
            logging.getLogger("equipeffi.qt.batch").exception("系统打开失败：%s", path)
            return False

    def _action_feedback(self, message):
        self.check_label.setText(message)
        if self.last_result:
            self.issue_export_status.setText(message)
            self.issue_export_status.show()

    def open_source_for_correction(self) -> bool:
        path = Path(self.source_edit.text().strip())
        if path.is_file() and self._try_open_path(path):
            return True
        self._action_feedback("未能打开输入工作簿，请按文件选择栏中的路径手动打开。")
        return False

    def open_result(self) -> bool:
        """用系统默认程序打开结果工作簿。"""

        path = self.result_path()
        if path is None or not path.exists():
            self._action_feedback("还没有可打开的结果文件，请先完成一次批量评价。")
            return False
        if self._try_open_path(path):
            self._action_feedback("已请求系统打开结果工作簿。")
            return True
        self._action_feedback(
            "系统未能打开结果工作簿。请检查文件关联或访问权限，"
            f"并在文件资源管理器中手动打开：{path}"
        )
        return False

    def open_result_folder(self) -> bool:
        """在文件管理器中定位结果工作簿（只打开目录，不做最近文件系统）。"""

        path = self.result_path()
        if path is None or not path.exists():
            self._action_feedback("还没有可打开的结果文件，请先完成一次批量评价。")
            return False
        if self._try_open_path(path.parent):
            self._action_feedback("已请求系统打开结果所在文件夹。")
            return True
        self._action_feedback(
            "系统未能打开结果所在文件夹。请在文件资源管理器地址栏中粘贴此路径，"
            f"并检查访问权限：{path.parent}"
        )
        return False

    # -- 执行 --------------------------------------------------------------

    #: 批量评价进行中（供测试与界面守卫使用）
    busy = False

    def run(self):
        """**同步**执行一次批量评价；返回结果对象（失败返回 None）。

        保留同步内核供测试与非交互场景使用；普通用户点击按钮走
        `start_run()`（后台线程），避免大批量时界面长时间无响应。
        """

        source = self.source_edit.text().strip()
        if not source:
            self._show_error("请先选择要批量评价的输入工作簿。")
            return None
        target = self.resolve_target()
        self.last_result = None
        self._reset_quick_actions()
        try:
            result = self.batch.evaluate_workbook(Path(source), destination=target)
        except Exception as error:  # noqa: BLE001 - UI 只提示，真实原因进日志
            import logging

            logging.getLogger("equipeffi.qt.batch").exception("批量评价失败")
            self._show_error(_file_error(error, SYSTEM_FAILURE_TEXT))
            self.check_label.setText("批量评价失败。请查看下方提示，修正后重试。")
            return None
        self.last_result = result
        self._render(result)
        path = self.result_path()
        available = bool(path is not None and path.exists())
        self.open_result_button.setEnabled(available)
        self.open_folder_button.setEnabled(available)
        self.check_label.setText(self._completion_message(result))
        return result

    def start_run(self):
        """用户点击「批量评价」：在**后台线程**执行，主线程保持可响应。"""

        if self.busy or self._thread is not None:
            return None
        source = self.source_edit.text().strip()
        if not source:
            self._show_error("请先选择要批量评价的输入工作簿。")
            return None
        target = self.resolve_target()
        self.last_result = None
        self._reset_quick_actions()
        self.result_box.hide()
        self.summary_label.clear()
        self._clear_result_details()

        return self._start_worker(
            partial(self.batch.evaluate_workbook, Path(source), destination=target),
            self._on_finished, self._on_failed, "正在读取工作簿…", SYSTEM_FAILURE_TEXT,
            track_progress=True,
        )

    def _start_worker(self, operation, finished, failed, message, fallback, *, track_progress=False):
        self.progress.setRange(0, 0)
        self._set_busy(True, message)
        self.cancel_button.setEnabled(track_progress)
        self.cancel_button.setVisible(track_progress)
        thread = QThread(self)
        worker = _BatchWorker(operation, fallback, track_progress=track_progress)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(finished)
        worker.failed.connect(failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(self._on_cancelled)
        worker.cancelled.connect(thread.quit)
        worker.progress.connect(self._on_progress)
        thread.finished.connect(self._on_thread_finished)
        self._thread, self._worker = thread, worker
        thread.start()
        return thread

    def _cancel_run(self) -> None:
        control = self._worker.control if self._worker is not None else None
        if control is not None and control.request_cancel():
            self.cancel_button.setEnabled(False)
            self.check_label.setText("正在取消批量评价…")

    def _on_progress(self, completed, total, remaining, saving) -> None:
        if not self.cancel_button.isEnabled() and not saving:
            return
        if saving:
            self.cancel_button.setEnabled(False)
            self.progress.setRange(0, 0)
            if not self._close_deferred:
                self.check_label.setText(f"已处理 {completed}/{total} 行，正在保存结果工作簿和批次记录…")
            return
        self.progress.setRange(0, total)
        self.progress.setValue(completed)
        text = f"已处理 {completed}/{total} 行"
        if remaining is not None and completed < total:
            minutes, seconds = divmod(max(1, ceil(remaining)), 60)
            duration = f"{minutes} 分 {seconds} 秒" if minutes else f"{seconds} 秒"
            text += f"，预计还需 {duration} 完成评价"
        if not self._close_deferred:
            self.check_label.setText(text)

    def _on_cancelled(self) -> None:
        self.check_label.setText("已取消批量评价，未生成结果工作簿或批次记录。")

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.busy = busy
        self._update_run_enabled()
        self.run_button.setText("正在评价…" if busy else "批量评价")
        for control in (self.source_button, self.target_button, self.target_edit, self.target_toggle, self.template_button):
            control.setEnabled(not busy)
        self.progress.setVisible(busy)
        if message:
            self.check_label.setText(message)

    def _on_finished(self, result) -> None:
        self.last_result = result
        self._render(result)
        # 完成即提供"打开结果 / 打开所在文件夹"（结果文件确实存在时才可用）
        path = self.result_path()
        available = bool(path is not None and path.exists())
        self.open_result_button.setEnabled(available)
        self.open_folder_button.setEnabled(available)
        self._set_busy(self._thread is not None, self._completion_message(result))

    def _on_failed(self, message: str) -> None:
        self._show_error(message)
        self.template_help_button.setVisible(message == TEMPLATE_ERROR_TEXT)
        self._set_busy(
            self._thread is not None,
            "批量评价失败。请查看下方提示，修正后重试。",
        )

    def _on_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self._close_deferred = False
        self._set_busy(False)
        self.cancel_button.hide()
        self.background_idle.emit()

    def has_active_run(self) -> bool:
        """后台 QThread 是否仍在运行。

        关闭窗口时必须看**线程真实状态**，不能只看 busy：worker 已发 finished
        但 QThread 尚未退出的窄窗口内，销毁页面仍可能触发
        "QThread: Destroyed while thread is still running"。
        """

        thread = self._thread
        return bool(thread is not None and thread.isRunning())

    def notify_close_deferred(self) -> None:
        """告知用户：为保证结果/数据库完整性，任务结束后自动关闭。"""

        if self.has_active_run():
            self._close_deferred = True
            self.check_label.setText(
                "批量评价仍在运行。为避免损坏结果，任务结束后软件将自动退出。")

    def wait_for_run(self, timeout_ms: int = 120000) -> bool:
        """等待后台批量评价结束（测试用；不改变产品行为）。

        必须**边转事件循环边等**：工作线程结束时会 emit 信号给主线程，若主线程
        阻塞在 `thread.wait()` 就无法投递信号，`thread.quit` 也不会被处理，
        从而永远等不到线程结束。
        """

        from PySide6.QtCore import QCoreApplication, QDeadlineTimer

        deadline = QDeadlineTimer(timeout_ms)
        while not deadline.hasExpired():
            thread = self._thread
            if thread is None:
                break
            QCoreApplication.processEvents()
            # 局部引用：processEvents 期间线程可能已完成并把 _thread 置空
            thread.wait(20)
        QCoreApplication.processEvents()
        return self._thread is None

    def _render(self, result) -> None:
        self.result_box.show()
        self.open_record_button.setEnabled(bool(result.batch_record_saved and self.navigator))
        summary = result.summary
        self.open_source_button.setVisible(bool(summary.input_error_rows))
        for box in self.preparation_boxes:
            box.hide()
        fields = ("total_quantity", "evaluated_quantity", "input_error_quantity", "execution_error_quantity",
                  "unevaluated_quantity", "data_row_count", "concluded_rows", "input_error_rows",
                  "unevaluated_rows", "execution_error_rows", "sheets", "lifecycle_warnings")
        data = {key: getattr(summary, key) for key in fields if hasattr(summary, key)}
        data["issues"] = ({"kind": issue.kind, "quantity": getattr(issue, "quantity", None)}
                          for issue in summary.issues)
        lines = batch_balance_lines(data)
        self.coverage_label.setText(f"已形成结论 {summary.evaluated_quantity} / {summary.total_quantity} 台")
        if distribution := getattr(summary, "conclusion_quantities", {}):
            groups = []
            for name, values in conclusion_group_rows(distribution):
                if name == "能效等级":
                    grades = [label for label in values if label in ("1级", "2级", "3级", "4级", "5级")]
                    if grades:
                        groups.append(f"获评能效等级（{'、'.join(grades)}）{sum(values[label] for label in grades)} 台")
                    groups.extend(f"{label} {qty} 台" for label, qty in values.items() if label not in grades)
                else:
                    groups.append(f"{name} {sum(values.values())} 台")
            lines.append("　·　".join(groups))
        lines.extend(data.get("lifecycle_warnings", ()))
        lines.append(f"结果工作簿：{result.result_workbook or '（未输出）'}")
        self._render_result_table(summary)
        unprocessed = getattr(summary, "unprocessed_sheets", ()) or ()
        if unprocessed:
            lines.append("未处理工作表：" + "、".join(str(name) for name in unprocessed))
        lines.extend(getattr(summary, "compatibility_messages", ()))
        if not result.batch_record_saved:
            # 结果文件已生成但历史记录保存失败：必须明确告知，不得静默吞错。
            lines.append(
                "结果文件已生成，但软件历史记录保存失败："
                "请检查历史数据目录的可写权限和磁盘空间。")
        self.summary_label.setText("\n".join(lines))

        correction_required = bool(summary.input_error_rows)
        action = "查看并修正问题" if correction_required else "查看问题清单"
        self.view_issues_button.setText(f"{action}（{len(summary.issues)} 条）")
        for button, primary in ((self.view_issues_button, correction_required),
                                (self.open_result_button, not correction_required)):
            button.setProperty("primary", primary)
            button.style().unpolish(button)
            button.style().polish(button)
        self.view_issues_button.setVisible(bool(summary.issues))
        self.export_issues_button.setVisible(bool(summary.issues))
        self.locations_button.setVisible(bool(getattr(summary, "location_quantities", {})
                                              or getattr(summary, "location_unspecified_quantity", 0)))
        correction = ("。有输入错误时，请按工作表、行号和原因修改原工作簿，再重新评价"
                      if summary.input_error_rows else "")
        if summary.input_error_rows and hasattr(summary, "input_error_quantity"):
            self.coverage_label.setText(self.coverage_label.text() + f"　｜　输入错误待修正 {summary.input_error_quantity} 台")
        self.issue_label.setText(f"需要关注的问题共 {len(summary.issues)} 条{correction}。"
                                 if summary.issues else "")
        self.extra_toggle.setChecked(False)
        self.extra_toggle.setVisible(any(not button.isHidden() for button in
                                        (self.export_issues_button, self.open_source_button, self.locations_button)))
        self.issue_export_status.hide()
        QTimer.singleShot(0, self.scroll, lambda: self.scroll.verticalScrollBar().setValue(0))

    def _render_result_table(self, summary) -> None:
        sheets = getattr(summary, "sheets", None)
        if sheets is None and summary.data_row_count and hasattr(summary, "as_dict"):
            sheets = [summary.as_dict() | {"sheet_name": "离心泵", "standard_code": "GB 19762-2025"}]
        self._result_sheets = [sheet for sheet in sheets or () if sheet.get("data_row_count")]
        self._result_totals = combine_standard_summaries(self._result_sheets) if len(self._result_sheets) > 1 else {}
        self.sheet_filter.blockSignals(True)
        self.sheet_filter.clear()
        if self._result_totals:
            self.sheet_filter.addItem("整批 · 按标准汇总", "batch")
        self.sheet_filter.addItem("全部工作表 · 按标准明细", "")
        for sheet in self._result_sheets:
            name = str(sheet.get("sheet_name") or "设备")
            self.sheet_filter.addItem(name, name)
        self.sheet_filter.blockSignals(False)
        self.sheet_filter.setVisible(len(self._result_sheets) > 1)
        self._show_grouped_results()

    def _show_grouped_results(self, *_):
        selected = self.sheet_filter.currentData()
        groups = []
        if selected == "batch":
            testing = {code for sheet in self._result_sheets for code in sheet.get("testing_standards", ())}
            for code, counts in self._result_totals.items():
                names = [sheet["sheet_name"] for sheet in self._result_sheets
                         if code in sheet.get("standard_summaries", {}) or code == sheet.get("standard_code")]
                groups.append(("、".join(names) or "整批", code, counts, testing))
        else:
            for sheet in self._result_sheets:
                name = str(sheet.get("sheet_name") or "设备")
                if selected and selected != name:
                    continue
                standards = sheet.get("standard_summaries")
                if standards is None:
                    code = sheet.get("standard_code")
                    standards = {code if code and code != "MULTI" else "": sheet}
                for code, counts in standards.items():
                    groups.append((name, code, counts, sheet.get("testing_standards", ())))
        table = self.result_table
        table.setSortingEnabled(False)
        table.clear()
        table.setRowCount(len(groups))
        columns = ("设备工作表", "标准号", "总台数", "形成结论（台）", "输入错误（台）", "标准结论分布（台）")
        table.setColumnCount(len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        for row, (name, code, counts, testing_standards) in enumerate(groups):
            distribution = counts.get("conclusion_quantities", {})
            details = "　".join(f"{label} {value}" for label, value in distribution.items())
            standard = code.replace("-", "—") if code else "标准未确定"
            if code in testing_standards:
                standard += "（测试支持）"
            values = (name, standard, counts.get("total_quantity"), counts.get("evaluated_quantity"),
                      counts.get("input_error_quantity"), details or "未产出结论")
            for column, value in enumerate(values):
                item = (_QuantityItem(value) if isinstance(value, int)
                        else QTableWidgetItem("—" if value is None else value))
                item.setToolTip(item.text())
                table.setItem(row, column, item)
        table.setSortingEnabled(True)
        table.verticalHeader().setDefaultSectionSize(52)
        table.sortItems(1 if selected == "batch" else 0, Qt.SortOrder.AscendingOrder)
        table.setVisible(bool(groups))

    def _clear_result_details(self):
        self._result_sheets = []
        self._result_totals = {}
        self.coverage_label.clear()
        self.issue_label.clear()
        self.sheet_filter.hide()
        self.result_table.hide()
        self.view_issues_button.hide()
        self.export_issues_button.hide()
        self.locations_button.hide()
        self.extra_toggle.hide()
        self.extra_toggle.setChecked(False)
        self.issue_export_status.hide()

    def _show_error(self, message: str) -> None:
        self.result_box.show()
        self.summary_label.setText(message)
        self._clear_result_details()
        QTimer.singleShot(0, self.scroll, lambda: self.scroll.verticalScrollBar().setValue(0))
