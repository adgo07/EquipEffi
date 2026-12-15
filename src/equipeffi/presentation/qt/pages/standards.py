"""标准目录及标准详情。"""
from datetime import date
import logging
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QEvent, QSignalBlocker, QTimer
from PySide6.QtGui import QDesktopServices, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QLineEdit, QComboBox, QPushButton, QTableWidgetItem, QFileDialog,
    QAbstractItemView, QStackedWidget, QScrollArea, QGroupBox)
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS, standard_search_key
from ..labels import TESTING_SUPPORT_NOTICE
from .standard_guides import GUIDES
from ..style import heading, icon
from ..widgets.page_layout import page_gutter
from ..widgets.compact_table import CompactTable

LIFECYCLE_STATE_LABELS = {
    "EFFECTIVE": "已实施", "NOT_YET_EFFECTIVE": "尚未实施", "UNKNOWN": "状态未提供"}
AVAILABILITY_LABELS = {"正式支持": "可用", "测试支持": "可用（测试）", "未开放": "未开放"}

class StandardsPage(QWidget):
    def __init__(self, service, navigator=None, parent=None, *, transformer=None, motor=None,
                 compressor=None, boiler=None, extended=None, capabilities=None, standard_workbooks=None):
        super().__init__(parent)
        self.service, self.navigator = service, navigator
        self.services = [s for s in (service, transformer, motor, compressor, boiler, extended) if s is not None]
        self.motor_service = motor
        self.standard_workbooks = standard_workbooks or {}
        self.capabilities = capabilities
        self.standard_code = None
        self._catalog = []
        self._visible = []
        self._load_error = False
        outer = QVBoxLayout(self)
        page_gutter(outer)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        listing = QWidget()
        layout = QVBoxLayout(listing)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        layout.addWidget(heading("标准库"))
        filters = QGridLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索标准编号、名称、适用对象或工作表")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("标准关键词")
        self.status_filter = QComboBox()
        self.status_filter.setAccessibleName("标准状态")
        self.status_filter.addItem("全部标准状态", "")
        for state, label in LIFECYCLE_STATE_LABELS.items():
            if state == "UNKNOWN":
                continue
            self.status_filter.addItem(label, state)
        self.support_filter = QComboBox()
        self.support_filter.setAccessibleName("软件内可用状态")
        self.support_filter.addItem("全部可用状态", "")
        for support, label in AVAILABILITY_LABELS.items():
            self.support_filter.addItem(label, support)
        filters.addWidget(self.support_filter, 1, 1)
        filters.addWidget(self.search, 0, 0, 1, 2)
        filters.addWidget(self.status_filter, 1, 0)
        filters.setColumnStretch(0, 1)
        layout.addLayout(filters)
        self.table = CompactTable(["标准编号", "标准名称", "标准状态", "实施日期", "软件内可用", "设备工作表"],
                                  [155, 300, 105, 110, 100, 132], [110, 122, 66, 88, 78, 78])
        self.table.setAccessibleName("标准列表")
        self._column_timer = QTimer(self)
        self._column_timer.setSingleShot(True)
        self._column_timer.timeout.connect(self._resize_columns)
        self.table.viewport().installEventFilter(self)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(48)
        self.table.cellClicked.connect(lambda row, column: self.open_detail(row) if column in (0, 1) else None)
        self.table.cellActivated.connect(lambda row, column: self.open_detail(row))
        layout.addWidget(self.table, 1)
        self.list_status = QLabel()
        self.list_status.setWordWrap(True)
        layout.addWidget(self.list_status)
        self.retry_button = QPushButton("重试")
        self.retry_button.clicked.connect(self.refresh)
        self.retry_button.hide()
        layout.addWidget(self.retry_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.clear_filters_button = QPushButton("清除筛选")
        self.clear_filters_button.clicked.connect(self.clear_filters)
        self.clear_filters_button.hide()
        layout.addWidget(self.clear_filters_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.stack.addWidget(listing)
        detail = QWidget()
        layout = QVBoxLayout(detail)
        layout.setContentsMargins(0, 0, 0, 0)
        self.back_button = QPushButton("返回标准库")
        self.back_button.setIcon(icon("back"))
        self.back_button.clicked.connect(self.show_list)
        self.detail_heading = heading("")
        detail_header = QHBoxLayout()
        detail_header.addWidget(self.detail_heading, 1)
        detail_header.addWidget(self.back_button)
        layout.addLayout(detail_header)
        actions = QHBoxLayout()
        self.source_button = QPushButton("查看标准原文")
        self.source_button.setIcon(icon("book"))
        self.source_button.clicked.connect(self._open_source)
        self.source_button.hide()
        self.local_pdf_button = QPushButton("选择本机标准 PDF")
        self.local_pdf_button.clicked.connect(self._open_source)
        self.local_pdf_button.hide()
        self.start_button = QPushButton("按此标准分析")
        self.start_button.setProperty("primary", True)
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self._start_analysis)
        actions.addWidget(self.source_button)
        actions.addWidget(self.local_pdf_button)
        actions.addWidget(self.start_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        scroll = QScrollArea()
        self.detail_scroll = scroll
        scroll.setWidgetResizable(True)
        body = QWidget()
        sections = QVBoxLayout(body)
        sections.setContentsMargins(0, 0, 0, 0)
        self.section_labels = []
        for title in ("基本信息", "适用范围与边界", "评价依据", "主要引用标准"):
            box = QGroupBox(title)
            content = QVBoxLayout(box)
            label = QLabel()
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            content.addWidget(label)
            sections.addWidget(box)
            self.section_labels.append(label)
        sections.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.stack.addWidget(detail)
        self.search.textChanged.connect(self._filter)
        self.status_filter.currentIndexChanged.connect(self._filter)
        self.support_filter.currentIndexChanged.connect(self._filter)
        self.refresh()

    def refresh(self):
        try:
            catalog = self._read_catalog()
        except Exception:  # 展示读取失败，不能把旧目录或部分目录伪装成本次成功。
            logging.getLogger("equipeffi.qt.standards").exception("标准目录读取失败")
            self._catalog = []
            self._load_error = True
            self.show_list()
        else:
            self._catalog = catalog
            self._load_error = False
        unknown_index = self.status_filter.findData("UNKNOWN")
        has_unknown = any(row["lifecycle_state"] == "UNKNOWN" for row in self._catalog)
        with QSignalBlocker(self.status_filter):
            if has_unknown and unknown_index < 0:
                self.status_filter.addItem(LIFECYCLE_STATE_LABELS["UNKNOWN"], "UNKNOWN")
            elif not has_unknown and unknown_index >= 0:
                if self.status_filter.currentIndex() == unknown_index:
                    self.status_filter.setCurrentIndex(0)
                self.status_filter.removeItem(unknown_index)
        self.retry_button.setVisible(self._load_error)
        self._filter()

    @property
    def supported_count(self):
        return sum(row["support"] == "正式支持" and row.get("analysis_enabled", True) for row in self._catalog)

    @property
    def testing_standards(self):
        return tuple(
            f"{item['standard_code']} {item['name']}" for item in self._catalog
            if item.get("support_status") == "IMPLEMENTED" and item.get("analysis_enabled", True)
        )

    def _read_catalog(self):
        if self.capabilities is not None:
            return [
                self._catalog_row(dict(cap.overview, analysis_enabled=cap.enabled))
                for cap in self.capabilities if cap.available and cap.overview
            ]
        catalog = []
        for service in self.services:
            overviews = getattr(service, "standard_overviews", lambda: [service.standard_overview()])()
            for overview in overviews:
                catalog.append(self._catalog_row(overview))
        return catalog

    def _catalog_row(self, overview):
        row = dict(overview)
        row["name"] = overview.get("standard_name") or overview.get("name") or "未提供"
        row["display_code"] = row["standard_code"].replace("—", "-")
        row["scope"] = (overview.get("scope_text")
                        or "、".join(overview.get("supported_categories", ())))
        special = overview.get("special_categories", ())
        if special:
            row["scope"] += "\n其他可选项（不表示正式支持类别）：" + "、".join(special)
        state = overview.get("lifecycle_state")
        if not state:
            effective = overview.get("effective_date")
            try:
                state = "EFFECTIVE" if date.today() >= date.fromisoformat(effective) else "NOT_YET_EFFECTIVE"
            except (ValueError, TypeError):
                state = "UNKNOWN"
        row["lifecycle_state"] = state
        if not overview.get("analysis_enabled", True):
            row["support"] = "未开放"
        elif overview.get("support_status") in STANDARD_SUPPORT_LABELS:
            row["support"] = STANDARD_SUPPORT_LABELS[overview["support_status"]]
        else:
            statuses = [s.get("support_status") for s in overview.get("scopes", ())]
            row["support"] = "正式支持" if statuses and all(s == "SUPPORTED" for s in statuses) else "未开放"
        return row


    def _filter(self, *_):
        # 不重建输入控件，中文预编辑、焦点和光标保持 Qt 原生行为。
        if self._load_error:
            self._visible = []
            self.table.setRowCount(0)
            self.clear_filters_button.hide()
            self.list_status.setText("暂时无法读取标准目录。")
            return
        self.clear_filters_button.hide()
        keyword = standard_search_key(self.search.text())
        state = self.status_filter.currentData()
        support = self.support_filter.currentData()
        selected = self.table.currentRow()
        selected_item = self.table.item(selected, 0)
        code = selected_item.text() if selected_item is not None else None
        scroll = self.table.verticalScrollBar().value()
        self._visible = [row for row in self._catalog if
            (not state or row["lifecycle_state"] == state) and (not support or row["support"] == support) and
            (not keyword or any(keyword in standard_search_key(value) for value in (
                row["display_code"], row["name"], row["scope"],
                *self.standard_workbooks.get(row["display_code"], ()))))]
        self.table.setRowCount(len(self._visible))
        for index, row in enumerate(self._visible):
            values = (row["display_code"], row["name"], LIFECYCLE_STATE_LABELS.get(row["lifecycle_state"], "未提供"),
                      row.get("effective_date") or "未提供", AVAILABILITY_LABELS[row["support"]],
                      "、".join(self.standard_workbooks.get(row["display_code"], ())) or "—")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (0, 1):
                    item.setForeground(QColor("#197CC2"))
                    font = item.font()
                    font.setUnderline(True)
                    item.setFont(font)
                self.table.setItem(index, column, item)
            if row["display_code"] == code:
                self.table.selectRow(index)
        self.table.resizeRowsToContents()
        self.table.verticalScrollBar().setValue(scroll)
        if self._visible:
            status = f"共 {len(self._visible)} 项标准"
        elif not self._catalog:
            status = "当前没有可用的设备能效标准。"
        else:
            status = "没有匹配的标准。"
        self.list_status.setText(status)

        self.clear_filters_button.setVisible(not self._visible and bool(keyword or state or support))

    def clear_filters(self):
        self.search.clear()
        self.status_filter.setCurrentIndex(0)
        self.support_filter.setCurrentIndex(0)

    def eventFilter(self, watched, event):
        if watched is self.table.viewport() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            # The viewport already has its new geometry. Fit before painting,
            # then retain the deferred pass for scrollbar/layout follow-ups.
            self._resize_columns()
            self._column_timer.start(0)
        return super().eventFilter(watched, event)

    def _resize_columns(self):
        if not self.table.isVisible() or getattr(self, "_fitting_columns", False):
            return
        self._fitting_columns = True
        try:
            self.table.fit_columns()
        finally:
            self._fitting_columns = False

    def show_list(self, message=None):
        self.standard_code = None
        self._selected = None
        self.start_button.setEnabled(False)
        self.stack.setCurrentIndex(0)
        if message:
            self.list_status.setText(message)

    def open_detail(self, row):
        if not 0 <= row < len(self._visible):
            return
        item = self._visible[row]
        self.standard_code = item["standard_code"]
        self._selected = item
        self.detail_heading.setText(item["name"])
        self.feedback.clear()
        state = item["lifecycle_state"]
        availability = AVAILABILITY_LABELS[item["support"]]
        facts = [
            f"标准编号：{item['display_code']}",
            f"标准状态：{LIFECYCLE_STATE_LABELS.get(state, '未提供')}",
            f"实施日期：{item.get('effective_date') or '未提供'}",
            f"软件内可用：{availability}",
        ]
        if item["support"] == "正式支持":
            facts.append("正式支持仅覆盖下列已接入的适用范围。")
        if item["support"] == "测试支持":
            facts.append(TESTING_SUPPORT_NOTICE)
        if state == "NOT_YET_EFFECTIVE" and item.get("analysis_enabled", True):
            facts.append("实施前可按所选版本评价，结果供参考。")
        self.section_labels[0].setText("\n".join(facts))
        scope = item["scope"].strip()
        guide = GUIDES.get(item["display_code"])
        if guide:
            scope = "\n".join(filter(None, (guide.scope, guide.boundary, "软件接入范围：" + scope if scope else "")))
        self.section_labels[1].setText(scope)
        self.section_labels[1].parentWidget().setVisible(bool(scope))
        basis = item.get("requirements_text") or (guide.basis if guide else "")
        references = guide.references if guide else ""
        for label, text in zip(self.section_labels[2:], (basis, references)):
            label.setText(text.strip())
            label.parentWidget().setVisible(bool(text.strip()))
        self.stack.setCurrentIndex(1)
        location = item.get("document_url") or item.get("document_path")
        has_source = bool(location and (str(location).startswith(("https://", "http://")) or Path(location).is_file()))
        self.source_button.setVisible(has_source)
        self.local_pdf_button.setVisible(not has_source)
        self.start_button.setEnabled(item.get("analysis_enabled", True))
        if not self.start_button.isEnabled():
            self.feedback.setText("该标准尚未开放分析。")
        self.detail_scroll.verticalScrollBar().setValue(0)

    def _open_source(self):
        item = getattr(self, "_selected", None) or {}
        # source_file 是来源证据，不等于可打开文件；不猜本机路径或打包原件。
        location = item.get("document_url") or item.get("document_path")
        if not location or not (str(location).startswith(("https://", "http://")) or Path(location).is_file()):
            location, _ = QFileDialog.getOpenFileName(
                self, f"选择 {self.standard_code} 原文，请核对标准编号和年份", "", "PDF 文件 (*.pdf)")
            if not location:
                return
            if Path(location).suffix.lower() != ".pdf":
                self.feedback.setText("请选择 PDF 文件。")
                return
        url = QUrl(location) if str(location).startswith(("https://", "http://")) else QUrl.fromLocalFile(str(Path(location).resolve()))
        if not url.isLocalFile() or Path(url.toLocalFile()).is_file():
            if QDesktopServices.openUrl(url):
                self.feedback.clear()
                return
        self.feedback.setText("标准原文未能打开，请检查文件位置或链接是否可用。")

    def _start_analysis(self):
        if self.navigator and self.standard_code:
            self.navigator.open_analysis(standard_code=self.standard_code)
