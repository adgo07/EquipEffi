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

import logging
from pathlib import Path
from contextlib import nullcontext
from functools import partial

from PySide6.QtCore import QObject, QThread, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget, QScrollArea, QGridLayout, QProgressBar, QSizePolicy,
)

from ..labels import user_facing_issue_kind
from ..tokens import TOKENS
from ..widgets.page_layout import page_gutter
from ..style import heading, icon
from ..widgets.supplementary_info import SupplementaryInfo

SYSTEM_FAILURE_TEXT = "批量评价未能完成，请检查工作簿或联系技术人员。"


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
    if isinstance(error, ValueError) and str(error):
        return str(error)
    return fallback


class _BatchWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, operation, fallback):
        super().__init__()
        self.operation = operation
        self.fallback = fallback

    def run(self) -> None:
        try:
            result = self.operation()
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
                 settings=None, external_launch_context=None, testing_standards=()):
        super().__init__()
        self.batch = batch
        self.navigator = navigator
        #: 可选的设置服务：只用于记住上次选择的目录
        self.settings = settings
        self.testing_standards = testing_standards
        self._external_launch_context = external_launch_context or nullcontext
        self.last_result = None
        #: 后台执行状态（None 表示空闲）
        self._thread = None
        self._worker = None
        self._build()

    # -- 构建 --------------------------------------------------------------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        page_gutter(layout, scroll.viewport())
        layout.setSpacing(TOKENS.section_gap)
        layout.addWidget(heading("表格导入"))
        template_box = QGroupBox("空白模板")
        template_layout = QVBoxLayout(template_box)
        version = getattr(self.batch, "template_identity", {}).get("template_version") or "当前构建模板"
        self.template_label = QLabel(version)
        self.template_label.setWordWrap(True)
        template_layout.addWidget(self.template_label)
        self.testing_info = SupplementaryInfo("查看测试支持的标准", "\n".join(self.testing_standards))
        self.testing_info.toggle_button.setText("测试标准")
        template_layout.addWidget(self.testing_info)
        self.template_button = QPushButton("导出空白模板")
        self.template_button.setIcon(icon("download"))
        self.template_button.clicked.connect(self.export_blank_template)
        template_layout.addWidget(self.template_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(template_box)
        picker = QGroupBox("工作簿")
        picker_layout = QVBoxLayout(picker)
        source_label = QLabel("输入工作簿")
        picker_layout.addWidget(source_label)
        self.source_edit = QLineEdit()
        source_label.setBuddy(self.source_edit)
        self.source_edit.setReadOnly(True)
        self.source_edit.setPlaceholderText("未选择文件（.xlsx）")
        self.source_edit.textChanged.connect(self._invalidate_source)
        picker_layout.addWidget(self.source_edit)
        self.source_button = QPushButton("选择工作簿…")
        self.source_button.clicked.connect(self._pick_source)
        picker_layout.addWidget(self.source_button, alignment=Qt.AlignmentFlag.AlignLeft)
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
        check = QGroupBox("数据预览与检查")
        check_layout = QVBoxLayout(check)
        self.check_label = QLabel()
        self.check_label.setWordWrap(True)
        self.check_label.setTextFormat(Qt.TextFormat.PlainText)
        self.check_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        check_layout.addWidget(self.check_label)
        self.unprocessed_info = SupplementaryInfo("未参与评价的工作表")
        check_layout.addWidget(self.unprocessed_info)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        check_layout.addWidget(self.progress)
        self.run_button = QPushButton("批量评价")
        self.run_button.setProperty("primary", True)
        self.run_button.clicked.connect(self.start_run)
        record_notice = QLabel("完成评价后另存结果工作簿，并新增一条批次记录。")
        record_notice.setWordWrap(True)
        check_layout.addWidget(record_notice)
        check_layout.addWidget(self.run_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(check)
        self.result_box = result_box = QGroupBox("处理结果")
        self.result_box.hide()
        result_layout = QVBoxLayout(result_box)
        self.summary_label = QLabel()
        self.conclusion_label = QLabel("")
        self.issue_label = QLabel("")
        for label in (self.summary_label, self.conclusion_label, self.issue_label):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            result_layout.addWidget(label)
        self.open_source_button = QPushButton("打开输入工作簿")
        self.open_source_button.clicked.connect(self.open_source_for_correction)
        self.open_source_button.hide()
        result_layout.addWidget(self.open_source_button, alignment=Qt.AlignmentFlag.AlignLeft)
        actions = QGridLayout()
        self.open_result_button = QPushButton("打开结果")
        self.open_result_button.clicked.connect(self.open_result)
        self.open_folder_button = QPushButton("打开所在文件夹")
        self.open_folder_button.clicked.connect(self.open_result_folder)
        self.open_record_button = QPushButton("查看批次记录")
        self.open_record_button.clicked.connect(self.open_batch_record)
        for row, button in enumerate((self.open_result_button, self.open_folder_button, self.open_record_button)):
            button.setEnabled(False)
            actions.addWidget(button, row, 0, alignment=Qt.AlignmentFlag.AlignLeft)
        result_layout.addLayout(actions)
        layout.addWidget(result_box)
        layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.last_check = None
        self._update_run_enabled()

    def _update_run_enabled(self):
        self.run_button.setEnabled(bool(self.source_edit.text().strip()) and not self.busy and self._thread is None)

    def _invalidate_source(self, *_):
        had_previous = self.last_result is not None or self.last_check is not None
        self.last_result = None
        self.last_check = None
        self.unprocessed_info.set_content("")
        self._reset_quick_actions()
        self._update_run_enabled()
        self.result_box.setVisible(had_previous)
        self.summary_label.setText("已更换文件，请重新评价。" if had_previous else "")
        self.conclusion_label.clear()
        self.issue_label.clear()

    def open_batch_record(self):
        if self.navigator and self.last_result and self.last_result.batch_record_saved:
            self.navigator.open_batch_record(self.last_result.batch_record_id)

    # -- 输出空白模板 ------------------------------------------------------

    def export_blank_template(self) -> str | None:
        """一次操作复制 package 内正式 V6 模板；**不**询问任何行数。"""

        default = Path.home() / "设备能效分析空白模板.xlsx"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "输出空白模板", str(default), "Excel 工作簿 (*.xlsx)",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not chosen:
            return None
        destination = Path(chosen)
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
            self.template_label.setText(_file_error(error, "无法输出模板，请检查保存位置。"))
            return None
        self.template_label.setText(f"已输出空白模板：{target}")
        return str(target)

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

    def _render_preflight(self, workbook):
        self.last_check = workbook
        sheets = getattr(workbook, "sheets", None)
        if sheets is None:
            row_count = len(workbook.rows)
            sheet_counts = []
        else:
            sheet_counts = [(name, len(sheet.rows)) for name, sheet in sheets.items() if sheet.rows]
            row_count = sum(count for _, count in sheet_counts)
        lines = [f"待评价 {row_count} 行"]
        if sheet_counts:
            lines.append("、".join(f"{name} {count} 行" for name, count in sheet_counts))
        unprocessed = getattr(workbook, "unprocessed_sheets", ())
        self.unprocessed_info.set_content(
            "以下工作表原样保留：" + "、".join(unprocessed) if unprocessed else "")
        lines.extend(getattr(workbook, "compatibility_messages", ()))
        self.check_label.setText("\n".join(lines))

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

    def open_source_for_correction(self) -> bool:
        path = Path(self.source_edit.text().strip())
        if path.is_file() and self._try_open_path(path):
            return True
        self.check_label.setText("未能打开输入工作簿，请按文件选择栏中的路径手动打开。")
        return False

    def open_result(self) -> bool:
        """用系统默认程序打开结果工作簿。"""

        path = self.result_path()
        if path is None or not path.exists():
            self.check_label.setText("还没有可打开的结果文件，请先完成一次批量评价。")
            return False
        if self._try_open_path(path):
            self.check_label.setText("已请求系统打开结果工作簿。")
            return True
        self.check_label.setText(
            "系统未能打开结果工作簿。请检查文件关联或访问权限，"
            f"并在文件资源管理器中手动打开：{path}"
        )
        return False

    def open_result_folder(self) -> bool:
        """在文件管理器中定位结果工作簿（只打开目录，不做最近文件系统）。"""

        path = self.result_path()
        if path is None or not path.exists():
            self.check_label.setText("还没有可打开的结果文件，请先完成一次批量评价。")
            return False
        if self._try_open_path(path.parent):
            self.check_label.setText("已请求系统打开结果所在文件夹。")
            return True
        self.check_label.setText(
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
        self.conclusion_label.clear()
        self.issue_label.clear()

        return self._start_worker(
            partial(self.batch.evaluate_workbook, Path(source), destination=target),
            self._on_finished, self._on_failed, "正在批量评价，请稍候…", SYSTEM_FAILURE_TEXT,
        )

    def _start_worker(self, operation, finished, failed, message, fallback):
        self._set_busy(True, message)
        self.run_button.setText(message)
        thread = QThread(self)
        worker = _BatchWorker(operation, fallback)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(finished)
        worker.failed.connect(failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(self._on_thread_finished)
        self._thread, self._worker = thread, worker
        thread.start()
        return thread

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
        self._set_busy(
            self._thread is not None,
            "批量评价失败。请查看下方提示，修正后重试。",
        )

    def _on_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self._set_busy(False)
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
        lines = [
            f"设备数量总计 {summary.total_quantity} 台；"
            f"完成正式评价 {summary.evaluated_quantity} 台"
            f"（数据行数 {summary.data_row_count} 行）。",
            f"输入错误 {summary.input_error_rows} 行；"
            f"执行失败 {summary.execution_error_rows} 行；"
            f"未形成正式结论 {summary.unevaluated_rows} 行。",
            f"结果工作簿：{result.result_workbook or '（未输出）'}",
        ]
        from ....application.services.batch_summary_formatter import format_device_summary_lines
        lines.extend(format_device_summary_lines(getattr(summary, "sheets", ())))
        unprocessed = getattr(summary, "unprocessed_sheets", ()) or ()
        if unprocessed:
            lines.append("未处理工作表：" + "、".join(str(name) for name in unprocessed))
        lines.extend(getattr(summary, "compatibility_messages", ()))
        if result.batch_record_saved:
            lines.append(f"已保存批次总结记录：{result.batch_record_id}")
        else:
            # 结果文件已生成但历史记录保存失败：必须明确告知，不得静默吞错。
            lines.append(
                "结果文件已生成，但软件历史记录保存失败："
                "请检查历史数据目录的可写权限和磁盘空间。")
        self.summary_label.setText("\n".join(lines))

        quantities = summary.conclusion_quantities
        self.conclusion_label.setText(
            "按数量统计：" + ("；".join(f"{name} {count} 台"
                                     for name, count in quantities.items())
                          if quantities else "无"))
        if summary.issues:
            # 界面只出现中文类别；内部 kind（INPUT_ERROR 等）不展示给普通用户。
            lines = []
            for issue in summary.issues[:10]:
                sheet_name = getattr(issue, "sheet_name", None)
                location = f"{sheet_name} · " if sheet_name else ""
                lines.append(
                    f"{location}第 {issue.row_number} 行 · "
                    f"{user_facing_issue_kind(issue.kind)}：{issue.reason}")
            more = "" if len(summary.issues) <= 10 else (
                f"\n…共 {len(summary.issues)} 行需要关注。")
            correction = (
                "\n在原输入工作簿中找到对应工作表和行，按提示修改该字段，"
                "保存并关闭后再点击「批量评价」。"
                if summary.input_error_rows else ""
            )
            self.issue_label.setText("需要关注的行：\n" + "\n".join(lines) + more + correction)
        else:
            self.issue_label.setText("")

    def _show_error(self, message: str) -> None:
        self.result_box.show()
        self.summary_label.setText(message)
        self.conclusion_label.setText("")
        self.issue_label.setText("")
