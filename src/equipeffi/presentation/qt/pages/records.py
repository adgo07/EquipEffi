"""分析记录（History / Reopen）页。

清水泵与石油化工泵记录出现在**同一个列表**；打开记录只读原快照，
不重新计算、不追溯改写当时的支持状态。

Phase 6 补齐搜索与筛选。筛选只作用于**快照里已有的字段**，
不新增 schema、不重算、不修改历史记录。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from html import escape

from ....application.lifecycle.display_time import format_saved_time
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout,
    QWidget, QStackedWidget, QScrollArea, QTableWidgetItem,
    QCalendarWidget, QMenu, QWidgetAction, QFileDialog, QMessageBox, QAbstractItemView, QGridLayout, QButtonGroup, QSizePolicy, QLayout,
)

from ..widgets.page_layout import page_gutter
from ..widgets.compact_table import CompactTable
from ..style import heading, icon
from ..widgets.readable_detail import ReadableDetail
from ..labels import saved_record_conclusion, saved_standard_code


from ....application.services.batch_summary_formatter import (
    batch_balance_lines, batch_issue_label, batch_issue_reason, batch_quantity_balance, combine_standard_summaries,
    format_device_summary_lines, format_location_summary_lines, uncertain_pump_quantity_line,
    with_conclusion_guidance,
)
from ....application.services.centrifugal_pump_analysis_service import (
    PUMP_ANALYSIS_DETAIL_METRIC_IDS,
    PUMP_LEVEL_LIMIT_METRIC_IDS,
    PUMP_METRIC_IDS,
    PUMP_PUBLIC_DEVICE_TYPE,
    THRESHOLD_DISPLAY_NAMES,
)
from ....application.standard_runtime import STANDARD_SUPPORT_LABELS
from ....application.lifecycle import RecordQuery
from ....application.services.transformer_analysis_service import (
    format_transformer_basis_lines,
    get_transformer_input_contract,
)
from ....application.services.motor_analysis_service import is_product_motor_record
from ..labels import format_metric, support_status_text, user_grade_text

#: 结论筛选项 → 匹配的 `evaluation_status` 集合（"全部" 不筛选）。
#:
#: 界面只出现**中文业务说法**；机器状态只在内部用于构造 SQL 条件（M2 第五条）。
CONCLUSION_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("全部结论", ()),
    ("已得出结论", ("SUCCESS",)),
    ("不在范围", ("OUT_OF_STANDARD_SCOPE",)),
    ("资料不足 / 输入有误", ("INSUFFICIENT_DATA", "INVALID_INPUT")),
)

#: 每页条数（保持简单，不做复杂分页框架）。
PAGE_SIZE = 100
BATCH_RECORD_PAGE_SIZE = 50
_LEGACY_STANDARD_DEVICE_TYPES = {"GB 19762-2025": PUMP_PUBLIC_DEVICE_TYPE}
_MISSING_SNAPSHOT_VALUE = "该记录未保存此信息"


def _identity_lines(inputs, *, show_missing_project=False):
    lines = []
    for key, label in (("project_name", "企业/项目名称"), ("equipment_no", "设备编号"), ("location", "安装位置")):
        value = inputs.get(key)
        if value not in (None, ""):
            lines.append(f"{label}：{value}")
        elif show_missing_project and key != "location":
            lines.append(f"{label}：{_MISSING_SNAPSHOT_VALUE}")
    return lines


def _conclusion_line(snapshot, result, label):
    status = result.get("evaluation_status", getattr(snapshot, "evaluation_status", None))
    return with_conclusion_guidance(f"评价结论：{label}", label, status)


def _batch_standard_label(standard_code: str | None, summary) -> str:
    """把混合批次内部标记投影成可读标准号。"""

    if standard_code != "MULTI":
        return standard_code or "未记录"
    sheets = summary.get("sheets", ()) if isinstance(summary, dict) else ()
    codes = []
    for item in sheets:
        candidates = (item.get("requested_standard_codes") or [ref.get("standard_code") for ref in item.get("evaluation_provenance", ())]
                      if item.get("standard_code") == "MULTI" else [item.get("standard_code")])
        for code in candidates:
            if code and code != "MULTI" and code not in codes:
                codes.append(str(code))
    return "、".join(codes) if codes else "多个标准"


def _batch_sheet_label(sheet_name: str | None, sheets) -> str:
    if sheet_name != "MULTI":
        return sheet_name or "未记录"
    names = list(dict.fromkeys(str(item.get("sheet_name"))
                               for item in sheets if item.get("sheet_name")))
    return "、".join(names) if names else "多个工作表"


class RecordsPage(QWidget):
    """正式记录历史页。"""

    def __init__(self, service, navigator=None, *, batch=None, batch_history=None,
                 transformer=None, motor=None, generic_categories=False, analysis_available=True):
        super().__init__()
        self.service = service
        self.transformer_service = transformer
        self.motor_service = motor
        self.generic_categories = generic_categories
        self.analysis_available = analysis_available
        from ....application.services.motor_analysis_service import get_motor_product_input_contract
        self.motor_contract = get_motor_product_input_contract()
        self.transformer_contract = (transformer.input_contract
                                     if transformer is not None else get_transformer_input_contract())
        self._transformer_categories = {
            item.category_id: item.label
            for item in getattr(self.transformer_contract, "categories", ())
        }
        self.navigator = navigator
        self.batch_import_available = batch is not None
        self.batch_service = batch_history if batch_history is not None else batch
        self._record_renderers = {
            PUMP_PUBLIC_DEVICE_TYPE: (self._show_pump_record, None),
            "transformer": (self._show_transformer_record, None),
            "motor_lv": (self._show_motor_record, None),
            "motor_hv": (self._show_motor_record, None),
            "motor_pmsm": (self._show_motor_record, lambda inputs: is_product_motor_record("motor_pmsm", inputs)),
            "boiler": (self._show_boiler_record,
                       lambda inputs: inputs.get("input_contract_revision") in ("boiler-input.v1", "boiler-input.v2")),
            "extended": (self._show_extended_record, None),
            "compressor": (self._show_compressor_record,
                           lambda inputs: inputs.get("input_contract_revision") == "compressor-input.v1"),
        }
        #: 当前已加载的**投影**（跨页累积，用于列表显示）
        self._visible: list = []
        #: 符合条件的总数（由 SQL COUNT 给出，不是"已加载条数"）
        self._total = 0
        #: 下一页偏移量
        self._offset = 0
        self._retry_reset = True
        #: 已加载条数上限（供测试与提示使用）
        self._records: list = []
        #: 批次列表按需递增加载；每次多取一条作为“还有更早记录”的哨兵。
        self._batch_limit = BATCH_RECORD_PAGE_SIZE
        self._batch_visible: list = []
        self._batch_has_more = False
        self._batch_retry_reset = True
        self._sort_column = ""
        self._sort_descending = False
        self._report_identity = ""
        self._report_name = "分析记录.pdf"
        self._build()
        self.refresh()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        page_gutter(outer)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        listing = QWidget()
        layout = QVBoxLayout(listing)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        listing.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(heading("分析记录"))
        top.addStretch()
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.clicked.connect(self.refresh)
        top.addWidget(self.refresh_button)
        layout.addLayout(top)
        selector = QHBoxLayout()
        self.classification = QButtonGroup(self)
        self.single_button = QPushButton("单台记录")
        self.batch_button = QPushButton("批次记录")
        for index, button in enumerate((self.single_button, self.batch_button)):
            button.setCheckable(True)
            self.classification.addButton(button, index)
            selector.addWidget(button)
        selector.addStretch()
        self.single_button.setChecked(True)
        self.batch_button.setEnabled(self.batch_service is not None)
        layout.addLayout(selector)
        self.lists = QStackedWidget()
        self.single_tab = QWidget()
        single = QVBoxLayout(self.single_tab)
        single.setContentsMargins(0, 0, 0, 0)
        filters = QGridLayout()
        self.search = QLineEdit()
        self.search.setAccessibleName("搜索单台分析记录")
        self.search.setPlaceholderText("搜索设备编号、位置、项目、标准或结论")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filters)
        filters.addWidget(self.search, 0, 0, 1, 2)
        self.category_filter = QComboBox()
        self.category_filter.setAccessibleName("设备类别")
        self.category_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.category_filter.setMinimumContentsLength(8)
        self.category_filter.currentIndexChanged.connect(self._apply_filters)
        filters.addWidget(self.category_filter, 1, 0)
        self.conclusion_filter = QComboBox()
        self.conclusion_filter.setAccessibleName("评价结论")
        for label, _ in CONCLUSION_FILTERS:
            self.conclusion_filter.addItem(label)
        self.conclusion_filter.currentIndexChanged.connect(self._apply_filters)
        filters.addWidget(self.conclusion_filter, 1, 1)
        self.date_filter = QLineEdit()
        self.date_filter.setAccessibleName("评价日期（YYYY-MM-DD）")
        self.date_filter.textChanged.connect(self._apply_filters)
        date_row = QHBoxLayout()
        date_label = QLabel("评价日期")
        date_label.setBuddy(self.date_filter)
        self.date_filter.setPlaceholderText("年 / 年-月 / 年-月-日")
        date_row.addWidget(date_label)
        date_row.addWidget(self.date_filter, 1)
        choose_date = QPushButton("选择日期")
        menu = QMenu(choose_date)
        calendar = QCalendarWidget(menu)
        calendar_action = QWidgetAction(menu)
        calendar_action.setDefaultWidget(calendar)
        menu.addAction(calendar_action)
        calendar.clicked.connect(lambda day: self.date_filter.setText(day.toString("yyyy-MM-dd")))
        calendar.clicked.connect(menu.close)
        from PySide6.QtCore import QDate
        for label, months, fmt in (("本月", 0, "yyyy-MM"), ("上月", -1, "yyyy-MM"), ("今年", 0, "yyyy")):
            action = menu.addAction(label)
            action.triggered.connect(lambda checked=False, n=months, f=fmt:
                                     self.date_filter.setText(QDate.currentDate().addMonths(n).toString(f)))
        choose_date.setMenu(menu)
        date_row.addWidget(choose_date)
        filters.addLayout(date_row, 2, 0, 1, 2)
        self.clear_filters_button = QPushButton("清除筛选")
        self.clear_filters_button.clicked.connect(self.clear_filters)
        filters.addWidget(self.clear_filters_button, 3, 1, alignment=Qt.AlignmentFlag.AlignRight)
        single.addLayout(filters)
        self.filter_summary = QLabel()
        self.filter_summary.setWordWrap(True)
        self.list = self._table(
            ["设备/项目", "设备类别", "采用标准", "结论", "评价日期", "设备编号", "安装位置", "操作"],
            [175, 160, 125, 80, 110, 105, 115, 72], [82, 90, 94, 55, 80, 70, 84, 62],
        )
        self.list.setAccessibleName("单台分析记录")
        header = self.list.horizontalHeader()
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._change_sort)
        self.list.setMinimumHeight(220)
        self.list.cellActivated.connect(lambda row, column: self._on_selected(row))
        self.list.cellDoubleClicked.connect(lambda row, column: self._on_selected(row))
        single.addWidget(self.list, 1)
        self.empty_status = QLabel()
        self.empty_status.setWordWrap(True)
        single.addWidget(self.empty_status)
        self.empty_action = QPushButton()
        self.empty_action.clicked.connect(self._empty_action)
        single.addWidget(self.empty_action, alignment=Qt.AlignmentFlag.AlignLeft)
        self.load_more_button = QPushButton("加载更多")
        self.load_more_button.clicked.connect(self.load_more)
        footer = QHBoxLayout()
        footer.addWidget(self.filter_summary, 1)
        footer.addWidget(self.load_more_button)
        single.addLayout(footer)
        single.addStretch()
        self.lists.addWidget(self.single_tab)
        self.batch_tab = QWidget()
        batch_layout = QVBoxLayout(self.batch_tab)
        batch_layout.setContentsMargins(0, 0, 0, 0)
        self.batch_search = QLineEdit()
        self.batch_search.setAccessibleName("搜索批次记录")
        self.batch_search.setPlaceholderText("搜索批次号、项目、文件名、标准或工作表")
        self.batch_search.setClearButtonEnabled(True)
        self.batch_search.textChanged.connect(self.refresh_batch_records)
        batch_layout.addWidget(self.batch_search)
        self.batch_summary = QLabel()
        self.batch_summary.setWordWrap(True)
        self.batch_list = self._table(
            ["输入文件", "标准/设备", "数据行数", "处理摘要", "保存时间（本地）", "操作"],
            [190, 145, 85, 390, 155, 75], [100, 85, 66, 177, 115, 62],
        )
        self.batch_list.setAccessibleName("批次记录")
        self.batch_list.setMinimumHeight(220)
        self.batch_list.cellActivated.connect(lambda row, column: self._on_batch_selected(row))
        self.batch_list.cellDoubleClicked.connect(lambda row, column: self._on_batch_selected(row))
        batch_layout.addWidget(self.batch_list, 1)
        self.batch_empty_status = QLabel()
        self.batch_empty_status.setWordWrap(True)
        batch_layout.addWidget(self.batch_empty_status)
        self.batch_empty_action = QPushButton()
        self.batch_empty_action.clicked.connect(self._batch_empty_action)
        batch_layout.addWidget(self.batch_empty_action, alignment=Qt.AlignmentFlag.AlignLeft)
        self.batch_load_more_button = QPushButton("加载更多批次")
        self.batch_load_more_button.clicked.connect(self.load_more_batch_records)
        batch_footer = QHBoxLayout()
        batch_footer.addWidget(self.batch_summary, 1)
        batch_footer.addWidget(self.batch_load_more_button)
        batch_layout.addLayout(batch_footer)
        batch_layout.addStretch()
        self.lists.addWidget(self.batch_tab)
        self.classification.idClicked.connect(self.lists.setCurrentIndex)
        layout.addWidget(self.lists, 1)
        # 小窗口滚动整个列表正文，筛选和按钮不能把表内正文压成细条。
        self.list_scroll_area = QScrollArea()
        self.list_scroll_area.setWidgetResizable(True)
        self.list_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_scroll_area.setWidget(listing)
        self.stack.addWidget(self.list_scroll_area)
        detail_page = QWidget()
        detail_layout = QVBoxLayout(detail_page)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        self.back_button = QPushButton("返回分析记录")
        self.back_button.setIcon(icon("back"))
        self.back_button.setProperty("role", "light")
        self.back_button.clicked.connect(self._return_to_list)
        self.detail_heading = heading("记录详情")
        detail_header = QHBoxLayout()
        detail_header.addWidget(self.detail_heading, 1)
        self.export_button = QPushButton("导出 PDF")
        self.export_button.clicked.connect(self._export_pdf)
        detail_header.addWidget(self.export_button)
        self.print_button = QPushButton("打印")
        self.print_button.clicked.connect(self._print_record)
        detail_header.addWidget(self.print_button)
        detail_header.addWidget(self.back_button)
        detail_layout.addLayout(detail_header)
        self.workbook_actions = QWidget()
        actions = QHBoxLayout(self.workbook_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.workbook_buttons = {}
        for label, key in (("打开结果工作簿", "result"), ("打开所在文件夹", "folder"),
                           ("打开输入工作簿", "source")):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, action=key: self._open_workbook(action))
            self.workbook_buttons[key] = button
            actions.addWidget(button)
        actions.addStretch()
        detail_layout.addWidget(self.workbook_actions)
        self.detail_tabs = QTabWidget()
        self._detail_scrolls = []
        labels = []
        for title in ("基本信息与结果", "输入数据与计算依据"):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            body.setObjectName("recordPaper")
            content = QVBoxLayout(body)
            content.setContentsMargins(16, 16, 16, 20)
            label = ReadableDetail("请选择一条记录。")
            label.setAccessibleName(title)
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            content.addWidget(label)
            content.addStretch()
            scroll.setWidget(body)
            self.detail_tabs.addTab(scroll, title)
            self._detail_scrolls.append(scroll)
            labels.append(label)
        self.detail, self.inputs_detail = labels
        self.batch_detail = self.detail
        detail_layout.addWidget(self.detail_tabs, 1)
        self.stack.addWidget(detail_page)

    @staticmethod
    def _table(headers, widths, compact):
        table = CompactTable(headers, widths, compact)
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().hide()
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setWordWrap(True)
        table.verticalHeader().setMinimumSectionSize(48)
        return table

    def _set_workbook_paths(self, snapshot):
        self._source_path = getattr(snapshot, "source_workbook", "") or ""
        self._result_path = getattr(snapshot, "result_workbook", "") or ""
        for key, button in self.workbook_buttons.items():
            button.setEnabled(bool(self._source_path if key == "source" else self._result_path))

    def _open_workbook(self, action):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        path = Path(self._source_path if action == "source" else self._result_path)
        folder = action == "folder"
        target = path.parent if folder else path
        if (not path.is_absolute() or path.suffix.lower() != ".xlsx"
                or not (target.is_dir() if folder else target.is_file())):
            QMessageBox.warning(self, "无法打开", "找不到原位置的工作簿或目录，请检查文件是否已移动。")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            QMessageBox.warning(self, "无法打开", "请检查文件关联或访问权限。")

    def _record_document(self):
        from PySide6.QtGui import QTextDocument

        document = QTextDocument()
        def rows(text):
            result = []
            for line in text.splitlines():
                if not line.strip():
                    continue
                key, sep, value = line.partition("：")
                if sep and len(key) < 24:
                    result.append(f'<tr><td width="25%" bgcolor="#e8eff4">{escape(key)}</td>'
                                  f'<td width="75%" bgcolor="#f5f8fa">{escape(value)}</td></tr>')
                else:
                    result.append(f'<tr><td colspan="2">{escape(line)}</td></tr>')
            return '<table width="100%" cellspacing="2" cellpadding="5">' + "".join(result) + "</table>"

        title = escape(self.detail_heading.text())
        basic = self.detail.text().splitlines()
        # 结论在前，详细输入及证据独立分页。全部取保存时快照。
        basic.sort(key=lambda line: not line.startswith(("评价结论：", "本批 ")))
        details = self.inputs_detail.text()
        inputs, _, evidence = details.partition("\n计算依据\n")
        sections = [
            '<style>body{font-size:10pt;color:#20394b} h1,h2{color:#164664}</style>',
            f"<h1>{title}</h1>",
            f"<p>{escape(self._report_identity)}</p>",
            rows("\n".join(basic)),
            f'<h2 style="page-break-before:always">{escape(self.detail_tabs.tabText(1))}</h2>',
            rows(inputs.removeprefix("保存时输入数据\n")),
        ]
        if evidence:
            sections.extend(("<h2>计算依据与追溯信息</h2>", rows(evidence)))
        document.setHtml("".join(sections))
        return document

    def _print_record(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(self.detail_heading.text())
        dialog = QPrintDialog(printer, self)
        if dialog.exec():
            self._record_document().print_(printer)

    @staticmethod
    def _pdf_name(*parts):
        return "_".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(p))[:40] for p in parts if p) + ".pdf"

    def _export_pdf(self):
        filename, _ = QFileDialog.getSaveFileName(self, "导出分析记录", self._report_name, "PDF (*.pdf)")
        if not filename:
            return
        from PySide6.QtCore import QSaveFile, QIODevice
        from PySide6.QtGui import QPdfWriter

        output = QSaveFile(filename)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly):
            QMessageBox.warning(self, "导出失败", output.errorString())
            return
        writer = QPdfWriter(output)
        writer.setTitle(self.detail_heading.text())
        self._record_document().print_(writer)
        del writer
        if not output.commit():
            QMessageBox.warning(self, "导出失败", output.errorString())

    def _return_to_list(self):
        table = self.batch_list if self.lists.currentIndex() == 1 else self.list
        row = table.currentRow()
        self.stack.setCurrentIndex(0)
        if row >= 0:
            table.setFocus()
            table.setCurrentCell(row, 0)

    def _enter_detail(self, title, *, batch=False):
        self.workbook_actions.setVisible(batch and "无法读取" not in title)
        self.export_button.setVisible("无法读取" not in title)
        self.print_button.setVisible("无法读取" not in title)
        self.detail_heading.setText(title)
        detail_label = "汇总与问题明细" if batch else "输入数据与计算依据"
        self.detail_tabs.setTabText(1, detail_label)
        self.inputs_detail.setAccessibleName(detail_label)
        self.detail_tabs.setCurrentIndex(0)
        self.stack.setCurrentIndex(1)
        for scroll in self._detail_scrolls:
            scroll.verticalScrollBar().setValue(0)

    # -- 数据 ---------------------------------------------------------------

    def refresh(self) -> None:
        """刷新单台记录与批次记录；两类数据各走自身只读服务。"""

        self._sync_category_filter()
        self._single_empty = False
        self._reload()
        self.refresh_batch_records()
        if (self._single_empty and self._batch_visible and not self.batch_search.text().strip()
                and not self._filters_active()):
            self.batch_button.setChecked(True)
            self.lists.setCurrentIndex(1)

    def refresh_batch_records(self) -> None:
        """重新读取最近批次；不读取工作簿，也不运行评价器。"""

        if self.batch_service is None:
            return
        self._batch_limit = BATCH_RECORD_PAGE_SIZE
        self._load_batch_records(reset=True)

    def load_more_batch_records(self) -> None:
        """递增读取上限，使列表中的更早批次始终可继续访问。"""

        if self.batch_service is None or not self._batch_has_more:
            return
        self._batch_limit += BATCH_RECORD_PAGE_SIZE
        self._load_batch_records(reset=False)

    def _load_batch_records(self, *, reset=False) -> None:
        try:
            keyword = self.batch_search.text().strip()
            records = list(self.batch_service.list_batch_records(limit=self._batch_limit + 1, **({"keyword": keyword} if keyword else {})))
        except Exception:  # noqa: BLE001 - 失败明确显示，不伪装成无历史
            import logging

            logging.getLogger("equipeffi.qt.records").exception(
                "查询批次记录失败")
            self._batch_retry_reset = reset
            if reset:
                self._batch_visible = []
                self.batch_list.setRowCount(0)
            self.batch_summary.clear()
            self._set_empty_state(True,
                "读取批次记录失败。" if reset else "更早批次读取失败，已加载记录仍可查看。", "重试")
            self.batch_load_more_button.setEnabled(False)
            return

        selected_id = None
        selected_row = self.batch_list.currentRow()
        if 0 <= selected_row < len(self._batch_visible):
            selected_id = self._batch_visible[selected_row].batch_record_id
        self._batch_has_more = len(records) > self._batch_limit
        self._batch_visible = records[:self._batch_limit]
        self.batch_list.setRowCount(len(self._batch_visible))
        for row, record in enumerate(self._batch_visible):
            summary = record.summary or {}
            standards = _batch_standard_label(record.standard_code, summary)
            compact_standard = f"{len(standards.split('、'))} 项标准" if "、" in standards else standards
            sheets = [sheet["sheet_name"] for sheet in summary.get("sheets", ())
                      if sheet.get("sheet_name") and sheet.get("data_row_count")]
            display = "、".join(sheets[:2]) + (f" 等 {len(sheets)} 张表" if len(sheets) > 2 else "")
            coverage = batch_quantity_balance({"total_quantity": record.total_quantity,
                                               "evaluated_quantity": record.evaluated_quantity, **summary})
            if unknown := uncertain_pump_quantity_line(summary):
                coverage += "\n" + unknown
            values = (record.source_file_name or "未记录文件名",
                      display or compact_standard,
                      str(record.data_row_count),
                      coverage,
                      format_saved_time(record.created_at_utc, include_zone=False))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.batch_list.setItem(row, column, item)
            self.batch_list.item(row, 1).setToolTip(standards)
            self.batch_list.item(row, 3).setToolTip(coverage)
            self.batch_list.row_action(row, 5, "查看", f"查看 {values[0]} 的批次记录", self._on_batch_selected)
            if record.batch_record_id == selected_id:
                self.batch_list.selectRow(row)
        self.batch_list.resizeRowsToContents()
        self._set_empty_state(True,
            "没有符合筛选条件的批次记录。" if self.batch_search.text().strip() else "暂无批次记录。",
            "清除筛选" if self.batch_search.text().strip() else "去批量评价" if self.batch_import_available else "",
            visible=not self._batch_visible)
        shown = len(self._batch_visible)
        if self._batch_has_more:
            self.batch_summary.setText(f"已显示 {shown} 条批次记录")
        else:
            self.batch_summary.setText(f"共 {shown} 条批次记录" if shown else "")
        self.batch_load_more_button.setEnabled(self._batch_has_more)

    def _on_batch_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._batch_visible):
            return
        self.show_batch_record(self._batch_visible[row].batch_record_id)

    def show_batch_record(self, batch_record_id: str) -> str:
        """显示批次原始摘要快照；只读，不触发重新评价。"""

        try:
            snapshot = self.batch_service.open_batch_record(batch_record_id)
        except Exception:  # noqa: BLE001 - 列表项失效时保留明确错误状态
            import logging

            logging.getLogger("equipeffi.qt.records").exception(
                "打开批次记录失败")
            self._set_workbook_paths(None)
            text = "无法读取这条批次记录，请刷新后重试。"
            self.batch_detail.setText(text)
            self.inputs_detail.clear()
            self._enter_detail("批次记录无法读取", batch=True)
            return text

        summary = snapshot.summary if isinstance(snapshot.summary, dict) else {}
        source_name = snapshot.source_file_name or "该记录未保存此信息"
        result_name = snapshot.output_file_name or "该记录未保存此信息"
        lines = batch_balance_lines({"total_quantity": snapshot.total_quantity,
                                     "evaluated_quantity": snapshot.evaluated_quantity, **summary})
        self._set_workbook_paths(snapshot)
        self._report_identity = snapshot.evaluation_date or ""
        project = summary.get("project_name")
        if project:
            lines.append(f"企业/项目名称：{project}")
        self._report_name = self._pdf_name("批次记录", project, snapshot.evaluation_date, batch_record_id)
        lines.extend((f"批次号：{batch_record_id}", f"结果工作簿：{result_name}",
                      "逐行评价明细仅保存在结果工作簿中。"))
        lines.append(f"数据行数：{snapshot.data_row_count} 行")
        lines.extend(summary.get("lifecycle_warnings", ()))
        sheets = summary.get("sheets", ())
        totals = combine_standard_summaries(sheets)
        if totals:
            testing = dict.fromkeys(code for sheet in sheets for code in sheet.get("testing_standards", ()))
            if testing:
                lines.append("保存时为测试支持：" + "、".join(testing))
            for code, counts in totals.items():
                grades = "；".join(f"{name} {n} 台" for name, n in counts["conclusion_quantities"].items())
                if counts.get("input_error_rows"):
                    errors = f"输入错误 {counts['input_error_rows']} 行"
                    if "input_error_quantity" in counts:
                        errors += f" / {counts['input_error_quantity']} 台"
                    grades = "；".join(filter(None, (grades, errors)))
                names = [sheet.get("sheet_name") for sheet in sheets if code in sheet.get("standard_summaries", {})]
                device = "、".join(filter(None, names))
                prefix = f"{device}　" if device else ""
                lines.append(f"{prefix}{code or '标准未确定'}：共 {counts['total_quantity']} 台" + (f"（{grades}）" if grades else ""))
        else:
            lines.extend(format_device_summary_lines(sheets))
        unprocessed = summary.get("unprocessed_sheets") or ()
        if unprocessed:
            lines.append("未处理工作表：" + "、".join(str(name) for name in unprocessed))
        conclusion_quantities = summary.get("conclusion_quantities")
        if (not totals and snapshot.standard_code not in ("MULTI", "", None)
                and isinstance(conclusion_quantities, dict) and conclusion_quantities):
            distribution = "；".join(
                f"{name} {quantity} 台"
                for name, quantity in conclusion_quantities.items())
            lines.append(f"正式结论分布：{distribution}")
        lines.extend(format_location_summary_lines(summary))
        lines.extend(("工作簿与评价信息",
            f"采用标准：{_batch_standard_label(snapshot.standard_code, summary)}",
            f"工作表：{_batch_sheet_label(snapshot.sheet_name, summary.get('sheets', ())) }",
            f"评价日期：{snapshot.evaluation_date or '未记录'}",
            f"输入工作簿：{source_name}",
        ))
        if snapshot.created_at_utc:
            lines.append(f"保存时间：{format_saved_time(snapshot.created_at_utc)}")
        text = "\n".join(lines)
        self.batch_detail.setText(text)
        for row, record in enumerate(self._batch_visible):
            if record.batch_record_id == batch_record_id:
                self.batch_list.selectRow(row)
        self.inputs_detail.setText(self._batch_basis(snapshot, summary))
        self.batch_button.setChecked(True)
        self.lists.setCurrentIndex(1)
        self._enter_detail("批次记录", batch=True)
        return text

    def _sync_category_filter(self) -> None:
        """泵型筛选项来自数据库里**真实出现过**的类别，不引入第二份泵型目录。"""

        current = self.category_filter.currentData()
        try:
            categories = list(self.service.record_categories())
        except Exception:  # noqa: BLE001 - 筛选项不可用不应让整页失效
            import logging

            logging.getLogger("equipeffi.qt.records").exception("读取泵型筛选项失败")
            categories = []
        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        all_label = "全部类别" if self.generic_categories or self.transformer_service is not None else "全部泵型"
        self.category_filter.addItem(all_label, "")
        for category in categories:
            label = self._category_label(category)
            self.category_filter.addItem(label, category)
        index = self.category_filter.findData(current)
        self.category_filter.setCurrentIndex(index if index >= 0 else 0)
        self.category_filter.blockSignals(False)

    def _change_sort(self, index):
        columns = ("display_name", "product_category", "standard_code", "ui_conclusion", "as_of", "equipment_no", "location")
        if index >= len(columns):
            return
        column = columns[index]
        self._sort_descending = column == self._sort_column and not self._sort_descending
        self._sort_column = column
        header = self.list.horizontalHeader()
        header.setSortIndicator(index, Qt.SortOrder.DescendingOrder if self._sort_descending else Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorShown(True)
        self._reload()

    def build_query(self, offset: int = 0) -> RecordQuery:
        """把界面筛选条件转成**查询参数**（筛选在 SQL 里执行）。"""

        conclusion_index = max(self.conclusion_filter.currentIndex(), 0)
        statuses = CONCLUSION_FILTERS[conclusion_index][1]
        category = self.category_filter.currentData()
        return RecordQuery(
            keyword=self.search.text().strip(),
            product_category=category or "",
            statuses=tuple(statuses),
            as_of_prefix=self.date_filter.text().strip().replace("/", "-"),
            limit=PAGE_SIZE,
            offset=max(offset, 0),
            sort_column=self._sort_column, descending=self._sort_descending,
        )

    def _reload(self) -> None:
        """重新查询第一页并重建列表。"""

        self._offset = 0
        self._visible = []
        self._load_page(reset=True)

    def load_more(self) -> None:
        """加载下一页（简单"加载更多"，不引入复杂分页框架）。"""

        if self._offset >= self._total:
            return
        self._load_page(reset=False)

    def _load_page(self, *, reset: bool) -> None:
        query = self.build_query(self._offset)
        if value := query.as_of_prefix:
            try:
                if not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
                    raise ValueError
                date.fromisoformat((value + "-01-01")[:10])
            except ValueError:
                self._visible = []
                self._total = self._offset = 0
                self.list.setRowCount(0)
                self.load_more_button.setEnabled(False)
                self.filter_summary.setText("请输入有效日期，例如 2026-12 或 2026-12-02。")
                self._set_empty_state(False, "请调整评价日期筛选。", "清除筛选")
                return
        try:
            page = self.service.search_records(query)
        except Exception:  # noqa: BLE001 - 查询失败只提示，不伪装成"无记录"
            import logging

            logging.getLogger("equipeffi.qt.records").exception("查询历史记录失败")
            if reset:
                self._visible = []
                self.list.setRowCount(0)
            self._retry_reset = reset
            self.load_more_button.setEnabled(False)
            self.filter_summary.clear()
            self._set_empty_state(False,
                "读取分析记录失败。" if reset else "更早记录读取失败，已加载记录仍可查看。", "重试")
            return
        self._single_empty = page.total == 0
        self._total = page.total
        self._visible = list(page.records) if reset else [*self._visible,
                                                          *page.records]
        self._offset = page.offset + len(page.records)
        self._render_list()
        self._update_summary()

    def _filters_active(self):
        return bool(self.search.text().strip() or self.category_filter.currentData()
                    or self.conclusion_filter.currentIndex() or self.date_filter.text().strip())

    def _render_list(self) -> None:
        selected = self.list.currentRow()
        scroll = self.list.verticalScrollBar().value()
        self.list.setRowCount(len(self._visible))
        for row, record in enumerate(self._visible):
            conclusion = saved_record_conclusion(record)
            category = self._category_label(record.product_category)
            values = (getattr(record, "display_name", "") or category, category, saved_standard_code(record), conclusion, record.as_of,
                      getattr(record, "equipment_no", "") or "—", getattr(record, "location", "") or "—")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.list.setItem(row, column, item)
            self.list.row_action(row, 7, "查看", f"查看{values[0]}的分析记录", self._on_selected)
        self.list.resizeRowsToContents()
        if 0 <= selected < len(self._visible):
            self.list.selectRow(selected)
        self.list.verticalScrollBar().setValue(scroll)
        filtered = self._filters_active()
        self._set_empty_state(False,
            "没有符合筛选条件的分析记录。" if filtered else "暂无分析记录",
            "清除筛选" if filtered else "新建分析" if self.analysis_available else "",
            visible=not self._visible)

    def _set_empty_state(self, batch, text, action, *, visible=True):
        label = self.batch_empty_status if batch else self.empty_status
        button = self.batch_empty_action if batch else self.empty_action
        table = self.batch_list if batch else self.list
        tab = self.batch_tab if batch else self.single_tab
        more = self.batch_load_more_button if batch else self.load_more_button
        has_rows = table.rowCount() > 0
        table.setVisible(has_rows)
        more.setVisible(has_rows)
        layout = tab.layout()
        layout.setStretch(layout.count() - 1, 0 if has_rows else 1)
        if not batch:
            self.clear_filters_button.setVisible(not (visible and action == "清除筛选"))
        label.setText(text)
        button.setText(action)
        button.setEnabled(action in ("重试", "清除筛选") or bool(self.navigator))
        label.setVisible(visible)
        button.setVisible(visible and bool(action))

    def _empty_action(self):
        action = self.empty_action.text()
        if action == "重试":
            self._load_page(reset=self._retry_reset)
        elif action == "清除筛选":
            self.clear_filters()
        elif self.navigator:
            self.navigator.open_analysis()

    def _batch_empty_action(self):
        action = self.batch_empty_action.text()
        if action == "重试":
            self._load_batch_records(reset=self._batch_retry_reset)
        elif action == "清除筛选":
            self.batch_search.clear()
        elif self.navigator:
            self.navigator.open_batch()

    def _update_summary(self) -> None:
        shown = len(self._visible)
        if shown < self._total:
            self.filter_summary.setText(
                f"已显示 {shown} / {self._total} 条记录")
        else:
            self.filter_summary.setText(f"共 {shown} 条记录" if shown else "")
        self.load_more_button.setEnabled(shown < self._total)

    def _apply_filters(self, *_args) -> None:
        """筛选条件变化：回到第一页重新查询。"""

        self._reload()

    def filtered_records(self) -> list:
        """当前**已加载**的筛选结果（只用于界面显示与测试）。"""

        return list(self._visible)

    def clear_filters(self) -> None:
        for widget in (self.search, self.date_filter):
            widget.blockSignals(True)
            widget.clear()
            widget.blockSignals(False)
        for combo in (self.conclusion_filter, self.category_filter):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self._reload()

    def _on_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._visible):
            return
        # `show_record` 会用 record_id 取**完整不可变快照**（列表只有轻量投影）。
        self.show_record(self._visible[row].record_id)

    def show_record(self, record_id: str) -> str:
        """Reopen：只读原快照，不调用 evaluator、不按今天日期重算。"""

        try:
            snapshot = self.service.open_record(record_id)
        except Exception:
            import logging
            logging.getLogger("equipeffi.qt.records").exception("打开单台记录失败")
            self.detail.setText("无法读取这条记录，请返回列表并刷新后重试。")
            self.inputs_detail.clear()
            self._enter_detail("记录无法读取")
            return self.detail.text()
        inputs = snapshot.input_snapshot or {}
        self._report_identity = f"记录编号：{snapshot.record_id}"
        self._report_name = self._pdf_name("单台分析记录", inputs.get("project_name"),
                                           inputs.get("equipment_no"), snapshot.as_of, snapshot.record_id)
        device = getattr(snapshot, "device_type", "")
        if device not in self._record_renderers:
            code = saved_standard_code(snapshot)
            device = _LEGACY_STANDARD_DEVICE_TYPES.get(code, device)
        render, verifies = self._record_renderers.get(device, (self._show_generic_record, None))
        if verifies is not None and not verifies(inputs):
            render = self._show_generic_record
        return render(snapshot, snapshot.result_snapshot or {}, inputs)

    def _show_extended_record(self, snapshot, result, input_snapshot) -> str:
        basic = [
            f"采用标准：{saved_standard_code(snapshot)}",
            f"设备类别：{snapshot.product_category}",
            f"评价日期：{snapshot.as_of}",
            _conclusion_line(snapshot, result, snapshot.ui_conclusion),
        ]
        basic.extend(_identity_lines(input_snapshot))
        if label_status := STANDARD_SUPPORT_LABELS.get(result.get("support_status")):
            basic.append(f"保存时软件状态：{label_status}")
        explanation = result.get("explanation")
        if explanation:
            basic.append(explanation)
        if snapshot.finalized_at_utc:
            basic.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        self.detail.setText("\n".join(basic))
        fields = [f"{label}（{unit}）：{input_snapshot[key]}" if unit else f"{label}：{input_snapshot[key]}"
                  for key, label, unit in result.get("fields", ())
                  if input_snapshot.get(key) not in ("", None)]
        references = snapshot.reference_snapshot or {}
        if references.get("rule_version"):
            fields.append("判级规则版本：" + references["rule_version"])
        sources = references.get("sources", ())
        if sources:
            fields.append("计算依据：" + "、".join(str(source) for source in sources))
        self.inputs_detail.setText("\n".join(fields) or _MISSING_SNAPSHOT_VALUE)
        self.lists.setCurrentIndex(0)
        self._enter_detail("单台分析记录")
        return self.detail.text()

    def _show_pump_record(self, snapshot, result, input_snapshot) -> str:
        # 业务详情：面向用户，不出现内部 rule / data id / profile 名。
        # 全部取自**不可变快照**，因此天然是"当时"的事实，不重算、不改写。
        lines = [
            f"记录编号：{snapshot.record_id}",
            f"采用标准：{saved_standard_code(snapshot)}",
            f"设备类别：{snapshot.product_category}",
            f"评价日期：{snapshot.as_of}",
            _conclusion_line(snapshot, result, saved_record_conclusion(snapshot, result)),
        ]
        grade_text = user_grade_text(snapshot.grade)
        if grade_text:
            lines.append(f"能效等级：{grade_text}")
        explanation = str(result.get("explanation") or "").strip()
        if explanation:
            lines.append(f"判定说明：{explanation}")
        metrics, basis = self._pump_record_details(snapshot, result)
        input_lines = []
        for key, full_label, tab_label in (
            ("QBEP", "规定点流量 Q_BEP（m³/h）", "流量 Q（m³/h）"),
            ("HBEP", "规定点扬程 H_BEP（m）", "扬程 H（m）"),
            ("speed", "规定点转速 n（r/min）", "转速 n（r/min）"),
            ("efficiency", "规定点泵效率 η（%）", "泵效率 η（%）"),
            ("suction", "吸入方式", "吸入方式"), ("stages", "级数", "级数"),
        ):
            value = input_snapshot.get(key)
            if value not in (None, ""):
                lines.append(f"{full_label}：{value}")
            else:
                value = _MISSING_SNAPSHOT_VALUE
            input_lines.append(f"{tab_label}：{value}")
        if result.get("missing_fields"):
            missing = "缺失信息：" + "、".join(map(str, result["missing_fields"]))
            lines.append(missing)
            input_lines.append(missing)
        lines.extend(_identity_lines(input_snapshot))
        lines.extend(metrics)
        lines.extend(basis)
        lines.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        text = "\n".join(lines)
        self._display_record(snapshot, result, (metrics, input_lines, basis))
        return text

    def _show_generic_record(self, snapshot, result, inputs):
        """对没有专用展示的旧记录，仍可打开已保存的结论和可识别的输入。"""
        absent = "未记录"
        category = self._category_label(snapshot.product_category)
        label = inputs.get("category_label") or category
        basic = [f"采用标准：{saved_standard_code(snapshot) or absent}",
                 f"设备类别：{label or absent}",
                 f"评价日期：{snapshot.as_of or absent}",
                 _conclusion_line(snapshot, result, saved_record_conclusion(snapshot, result))]
        if result.get("explanation"):
            basic.append(f"判定说明：{result['explanation']}")
        basic.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        input_lines = [f"{label}：{inputs[key]}" for key, label in (
            ("project_name", "企业/项目名称"), ("equipment_no", "设备编号"), ("device_name", "设备名称"), ("location", "安装位置"),
        ) if inputs.get(key) not in (None, "")]
        self.detail.setText("\n".join(basic))
        self.inputs_detail.setText("保存时输入数据\n" + "\n".join(input_lines or ["该记录没有可显示的输入字段。"]))
        self.single_button.setChecked(True)
        self.lists.setCurrentIndex(0)
        self._enter_detail("单台分析记录")
        return self.detail.text()

    def _category_label(self, value: str) -> str:
        motor_labels = {item.category_id: item.label for item in getattr(self.motor_contract, "categories", ())}
        return motor_labels.get(value, self._transformer_categories.get(value, value))

    def _show_compressor_record(self, snapshot, result, inputs):
        from ....application.services.compressor_analysis_service import get_compressor_input_contract
        contract = get_compressor_input_contract()
        category = inputs.get("category_id")
        label = next((c.label for c in contract.categories if c.category_id == category), snapshot.product_category)
        basic = [f"采用标准：{saved_standard_code(snapshot)}", f"设备类别：{label}", f"评价日期：{snapshot.as_of}",
                 _conclusion_line(snapshot, result, result.get("ui_conclusion") or snapshot.ui_conclusion)]
        basic.extend(_identity_lines(inputs))
        if label_status := STANDARD_SUPPORT_LABELS.get(result.get("support_status")):
            basic.append(f"保存时软件状态：{label_status}")
        if result.get("explanation"):
            basic.append(result["explanation"])
        for key, threshold in result.get("thresholds", {}).items():
            basic.append(f"{key[-1]}级比功率限值：{threshold.get('display_text', '—')} kW/(m³/min)")
        basic.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        lines = []
        for field in contract.visible_fields(category):
            value = inputs.get(field.field_id)
            if value not in (None, ""):
                value = dict(contract.options(category, field.field_id)).get(value, value)
                lines.append(f"{field.label}" + (f"（{field.unit}）" if field.unit else "") + f"：{value}")
        refs = result.get("references") or snapshot.reference_snapshot
        basis = [f"采用标准：{saved_standard_code(snapshot)}"]
        if refs.get("table_number"):
            basis.append(f"表{refs['table_number']}；选用额定功率 {refs.get('selected_power_kw', '—')} kW；排气表压 {refs.get('selected_pressure_mpa', '—')} MPa")
        self.detail.setText("\n".join(basic))
        self.inputs_detail.setText("保存时输入数据\n" + "\n".join(lines) + "\n\n计算依据\n" + "\n".join(basis))
        self.lists.setCurrentIndex(0)
        self._enter_detail("单台分析记录")
        return self.detail.text()

    def _show_boiler_record(self, snapshot, result, inputs):
        from ....application.services.boiler_analysis_service import boiler_result_headline, get_boiler_input_contract
        contract = get_boiler_input_contract()
        category = inputs.get("category_id")
        label = next((c.label for c in contract.categories if c.category_id == category), snapshot.product_category)
        limit = result.get("minimum_limit") or {}
        headline = result.get("ui_conclusion") or snapshot.ui_conclusion
        if inputs.get("input_contract_revision") == "boiler-input.v2":
            headline = boiler_result_headline(headline, result.get("grade"), limit)
        basic = [f"采用标准：{saved_standard_code(snapshot)}", f"设备类别：{label}", f"评价日期：{snapshot.as_of}",
                 _conclusion_line(snapshot, result, headline)]
        basic.extend(_identity_lines(inputs))
        if label_status := STANDARD_SUPPORT_LABELS.get(result.get("support_status")):
            basic.append(f"保存时软件状态：{label_status}")
        if result.get("explanation"):
            basic.append(result["explanation"])
        for key, threshold in result.get("thresholds", {}).items():
            title = "三级判定采用值" if threshold.get("source_kind") == "COMBINED_LIMIT" else f"{key[-1]}级热效率限值"
            basic.append(f"{title}：{threshold.get('display_text', '—')}%")
        basic.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        lines = []
        for field in contract.visible_fields(category, inputs):
            value = inputs.get(field.field_id)
            if value not in (None, ""):
                value = dict(contract.options(category, field.field_id)).get(value, value)
                lines.append(f"{field.label}" + (f"（{field.unit}）" if field.unit else "") + f"：{value}")
        refs = result.get("references") or snapshot.reference_snapshot
        basis = [f"采用标准：{saved_standard_code(snapshot)}"]
        if refs.get("table_number"):
            basis.append(f"表{refs['table_number']}；效率基准：" + ("高位" if refs.get("efficiency_basis") == "HIGHER" else "低位"))
        if limit.get("source_kind") == "COMBINED_LIMIT":
            basis.append(f"设计热效率：{limit.get('design_value', '—')}%")
            basis.append(f"表列三级值：{limit.get('table_value', '—')}%")
        if limit:
            basis.append(("设计限定值" if limit.get("source_kind") == "OWNER_DESIGN_LIMIT" else "限定值") + f"：{limit['value']}%；" + ("达到" if limit['met'] else "未达到"))
        self.detail.setText("\n".join(basic))
        self.inputs_detail.setText("保存时输入数据\n" + "\n".join(lines) + "\n\n计算依据\n" + "\n".join(basis))
        self.lists.setCurrentIndex(0)
        self._enter_detail("单台分析记录")
        return self.detail.text()

    def _show_motor_record(self, snapshot, result, inputs):
        from ....application.services.motor_basis_formatter import format_motor_basis_lines
        category = inputs.get("category_id") or snapshot.product_category
        contract = self.motor_contract
        if contract is None:
            # 仅读取静态字段标签，不加载标准包或重新运行算法。
            from ....application.services.motor_analysis_service import get_motor_product_input_contract
            contract = get_motor_product_input_contract()
        label = next((item.label for item in contract.categories
                      if item.category_id == category), snapshot.product_category)
        lines = [f"采用标准：{saved_standard_code(snapshot)}",
                 f"设备类别：{label}", f"评价日期：{snapshot.as_of}",
                 _conclusion_line(snapshot, result, result.get("ui_conclusion") or snapshot.ui_conclusion)]
        if result.get("support_status") == "IMPLEMENTED":
            lines.append("保存时软件状态：测试支持")
        for field in contract.snapshot_fields(category, inputs):
            value = inputs.get(field.field_id)
            if value is None or value == "":
                continue
            choices = dict(contract.options(category, field.field_id))
            if field.field_id == "efficiency_basis_status":
                choices["AS_DECLARED_BY_FIELD"] = "按字段要求填报"
            value = choices.get(value, value)
            unit = f"（{field.unit}）" if field.unit else ""
            lines.append(f"{field.label}{unit}：{value}")
        for level, value in (result.get("thresholds") or {}).items():
            if not isinstance(value, dict):
                continue
            if value.get("state") == "AVAILABLE":
                lines.append(f"{level[-1]}级效率限值：{value.get('display_text', '')}%")
            elif value.get("state") == "NO_INDICATOR":
                lines.append(f"{level[-1]}级效率限值：—（标准无指标）")
        if result.get("explanation"):
            lines.append(result["explanation"])
        lines.extend(format_motor_basis_lines(result.get("trace", ())))
        lines.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        text = "\n".join(lines)
        self._display_record(snapshot, result, self._motor_record_details(result, inputs, category, contract),
                             category_label=label, show_project=False)
        return text

    def _show_transformer_record(self, snapshot, result, input_snapshot) -> str:
        """展示变压器记录的冻结快照，不调用计算服务。"""

        category_id = input_snapshot.get("category_id") or snapshot.product_category
        category_label = (self._transformer_categories.get(category_id)
                          or input_snapshot.get("category_label")
                          or self._category_label(snapshot.product_category)
                          or "变压器")
        lines = [
            f"采用标准：{saved_standard_code(snapshot)}",
            f"设备类别：{category_label}",
            f"评价日期：{snapshot.as_of}",
            _conclusion_line(snapshot, result, saved_record_conclusion(snapshot, result)),
        ]
        grade = user_grade_text(snapshot.grade)
        if grade:
            lines.append(f"能效等级：{grade}")
        values = input_snapshot
        category = next((item for item in getattr(self.transformer_contract, "categories", ())
                         if item.category_id == category_id), None)
        fields = (self.transformer_contract.visible_fields(category_id)
                  if category is not None else ())
        field_labels = {field.field_id: field for field in fields}
        for field_id, field in field_labels.items():
            value = values.get(field_id)
            if value in (None, "", {}):
                continue
            if field_id == "standard_conditions":
                value = self._condition_label(category_id, value)
            elif isinstance(value, dict):
                continue
            unit = f"（{field.unit}）" if field.unit else ""
            lines.append(f"{field.label}{unit}：{value}")
        if values.get("project_name"):
            lines.append(f"企业/项目名称：{values['project_name']}")
        if values.get("equipment_no"):
            lines.append(f"设备编号：{values['equipment_no']}")

        missing = [field_labels[key].label for key in result.get("missing_fields", ())
                   if key in field_labels]
        if missing:
            lines.append("缺失信息：" + "、".join(missing))
        explanation = str(result.get("explanation") or "").strip()
        if explanation:
            lines.append(f"判定说明：{explanation}")
        lines.extend(format_transformer_basis_lines(result.get("trace")))
        thresholds = result.get("thresholds") or {}
        threshold_labels = (
            ("no_load_loss_1", "空载损耗限值（1级）"),
            ("load_loss_1", "负载损耗限值（1级）"),
            ("no_load_loss_2", "空载损耗限值（2级）"),
            ("load_loss_2", "负载损耗限值（2级）"),
            ("no_load_loss_3", "空载损耗限值（3级）"),
            ("load_loss_3", "负载损耗限值（3级）"),
        )
        threshold_lines = [f"{label}：{format_metric(thresholds[key], name=key)} W"
                           for key, label in threshold_labels
                           if thresholds.get(key) is not None]
        if threshold_lines:
            lines.extend(threshold_lines)
        if result.get("support_status") == "IMPLEMENTED":
            lines.append("保存时软件状态：测试支持")
        if snapshot.finalized_at_utc:
            lines.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc)}")
        text = "\n".join(lines)
        self._display_record(snapshot, result, self._transformer_record_details(result, values, category_id),
                             category_label=category_label)
        return text

    def _condition_label(self, category_id: str, value) -> str:
        options = self.transformer_contract.condition_options(category_id)
        if isinstance(value, str):
            option = next((item for item in options if item.condition_id == value), None)
            return option.label if option else "已记录"
        if isinstance(value, dict):
            option = next((item for item in options
                           if dict(item.values) == value), None)
            return option.label if option else "已记录"
        return "已记录"

    def _display_record(self, snapshot, result, details, *, category_label=None, show_project=True):
        """将记录渲染器生成的内容放入共用的两个页签。"""
        inputs = snapshot.input_snapshot or {}
        absent = _MISSING_SNAPSHOT_VALUE
        category = inputs.get("category_id") or snapshot.product_category
        metrics, input_lines, basis = details
        basic = [f"采用标准：{saved_standard_code(snapshot) or absent}",
                 f"设备类别：{category_label or self._category_label(category)}",
                 f"评价日期：{snapshot.as_of or absent}",
                 _conclusion_line(snapshot, result, saved_record_conclusion(snapshot, result))]
        basic.extend(_identity_lines(inputs, show_missing_project=show_project))
        if inputs.get("device_name"):
            basic.append(f"设备名称：{inputs['device_name']}")
        status = result.get("support_status")
        basic.append("保存时软件状态：" + ("测试支持" if status == "IMPLEMENTED"
                     else support_status_text(status) if status else absent))
        if result.get("explanation"):
            basic.append(f"判定说明：{result['explanation']}")
        if result.get("missing_fields"):
            basic.append("本次存在缺失信息，详见输入数据。")
        basic.extend(metrics)
        basic.append(f"保存时间：{format_saved_time(snapshot.finalized_at_utc) if snapshot.finalized_at_utc else absent}")
        self.detail.setText("\n".join(basic))
        self.inputs_detail.setText("保存时输入数据\n" + "\n".join(input_lines or [absent])
                                  + "\n\n计算依据\n" + "\n".join(basis or ["该记录未保存完整计算依据。未使用当前标准补齐。 "]))
        self.single_button.setChecked(True)
        for row, record in enumerate(self._visible):
            if record.record_id == snapshot.record_id:
                self.list.selectRow(row)
        self.lists.setCurrentIndex(0)
        self._enter_detail("单台分析记录")

    def _transformer_record_details(self, result, inputs, category):
        from .transformer_analysis import _THRESHOLD_LABELS

        input_lines = []
        if category in self._transformer_categories:
            for field in self.transformer_contract.visible_fields(category):
                value = inputs.get(field.field_id)
                if field.field_id == "standard_conditions" and value not in (None, ""):
                    value = self._condition_label(category, value)
                input_lines.append(self._snapshot_field_line(field, value))
        thresholds = result.get("thresholds") or {}
        metrics = [f"{label}：{format_metric(thresholds[key], name=key)} W"
                   for key, label in _THRESHOLD_LABELS if thresholds.get(key) is not None]
        for key, label in (("no_load_loss_w", "空载损耗"), ("load_loss_w", "负载损耗")):
            if inputs.get(key) is not None:
                metrics.append(f"{label}：{inputs[key]} W")
        return metrics, input_lines, format_transformer_basis_lines(result.get("trace", ()))

    def _motor_record_details(self, result, inputs, category, contract):
        from ....application.services.motor_basis_formatter import format_motor_basis_lines

        input_lines = []
        if any(item.category_id == category for item in contract.categories):
            for field in contract.snapshot_fields(category, inputs):
                value = inputs.get(field.field_id)
                if value not in (None, ""):
                    choices = dict(contract.options(category, field.field_id))
                    if field.field_id == "efficiency_basis_status":
                        choices["AS_DECLARED_BY_FIELD"] = "按字段要求填报"
                    value = choices.get(value, value)
                input_lines.append(self._snapshot_field_line(field, value))
        metrics = []
        for key, threshold in (result.get("thresholds") or {}).items():
            if isinstance(threshold, dict) and threshold.get("state") == "AVAILABLE":
                metrics.append(f"{key[-1]}级效率限值：{threshold.get('display_text', _MISSING_SNAPSHOT_VALUE)}%")
            elif isinstance(threshold, dict) and threshold.get("state") == "NO_INDICATOR":
                metrics.append(f"{key[-1]}级效率限值：—（标准无指标）")
        if inputs.get("rated_efficiency_pct") is not None:
            metrics.append(f"额定效率：{inputs['rated_efficiency_pct']}%")
        elif inputs.get("measured_efficiency_pct") is not None:
            metrics.append(f"实测效率：{inputs['measured_efficiency_pct']}%")
        return metrics, input_lines, format_motor_basis_lines(result.get("trace", ()))

    def _pump_record_details(self, snapshot, result):
        stored = result.get("metrics_by_id") or {}
        actual = stored.get(PUMP_METRIC_IDS["actual_efficiency"]) or {}
        value = actual.get("value", (result.get("extra_metrics") or {}).get("泵效率_%"))
        metrics = []
        if value is not None:
            metrics.append(f"实际泵效率：{format_metric(value, name='泵效率_%')}%")
        basis = self._basis_lines(snapshot, result)
        for title, ids, fallback, target in (
            ("原等级阈值", PUMP_LEVEL_LIMIT_METRIC_IDS, result.get("thresholds"), metrics),
            ("原关键计算参数", PUMP_ANALYSIS_DETAIL_METRIC_IDS,
             (result.get("calculation_trace") or {}).get("derived"), basis),
        ):
            entries = [(metric.get("display_name") or metric_id, metric.get("value"))
                       for metric_id in ids if isinstance(metric := stored.get(metric_id), dict)]
            if not entries:
                entries = [(THRESHOLD_DISPLAY_NAMES.get(name, name), number)
                           for name, number in (fallback or {}).items()]
            if entries:
                target.append(title + "：" + "；".join(
                    f"{name} {format_metric(number, name=str(name))}" for name, number in entries))
        return metrics, basis

    @staticmethod
    def _snapshot_field_line(field, value):
        unit = f"（{field.unit}）" if field.unit else ""
        return f"{field.label}{unit}：{value if value not in (None, '') else _MISSING_SNAPSHOT_VALUE}"

    @staticmethod
    def _batch_basis(snapshot, summary):
        lines = ["本记录保存本批汇总与问题明细。逐行数据请打开结果工作簿或输入工作簿。",
                 f"模板版本：{getattr(snapshot, 'template_version', '') or '该记录未保存此信息'}"]
        for issue in summary.get("issues", ()):
            if isinstance(issue, dict):
                sheet = issue.get("sheet_name") or "工作表"
                address = "、".join(f"{sheet}!{cell}" for cell in issue.get("cells", ()))
                position = address or f"{sheet} · 第{issue.get('row', '未记录')}行"
                field = f"（{issue['field_label']}）" if issue.get("field_label") else ""
                reason = batch_issue_reason(issue) or _MISSING_SNAPSHOT_VALUE
                current = "、".join(map(str, issue.get("current_values", ())))
                allowed = "、".join(map(str, issue.get("allowed_values", ())))
                values = [text for text in (f"当前值「{current}」" if current else "",
                                            f"允许值「{allowed}」" if allowed else "") if text]
                lines.append(f"{position}{field} · {batch_issue_label(issue.get('kind'))}："
                             + ("，".join(values) + "。" if values else "") + reason)
        if not summary.get("issues"):
            lines.append("本批次未记录需关注的行。" if "issues" in summary else
                         "该记录未保存逐行问题明细。")
        return "\n".join(lines)

    @staticmethod
    def _basis_lines(snapshot, result) -> list[str]:
        """从**快照自身**还原标准依据；缺失时降级说明，不伪造。

        只冻结运行时**真实存在且可信**的依据（标准号/名称、数据版本、
        Canonical 包哈希、命中数据 ID、表号与来源页）。不快照整张标准表、
        不建 Citation Framework、不为不存在的数据编造条款/页码。
        """

        standard = snapshot.reference_snapshot.get("standard") or {}
        lines: list[str] = []
        code = saved_standard_code(snapshot) or standard.get("standard_code") or ""
        if code:
            lines.append(f"原标准依据：{code}《离心泵能效限定值及能效等级》")
        data_version = standard.get("data_version") or snapshot.canonical_version or ""
        if data_version:
            lines.append(f"标准数据版本：{data_version}")
        if snapshot.canonical_package_hash:
            lines.append(f"标准数据指纹：{snapshot.canonical_package_hash}")

        # 命中依据来自快照自身的 trace「标准查询结果」步骤（真实存在才展示）。
        tables: list[str] = []
        clauses: list[str] = []
        for step in (result.get("calculation_trace") or {}).get("steps") or []:
            if not isinstance(step, dict) or step.get("step_type") != "标准查询结果":
                continue
            if step.get("table"):
                tables.append(str(step["table"]))
            if step.get("clause"):
                clauses.append(str(step["clause"]))
        # 标准表和条款供用户查对；data_id 随快照存档。
        if tables:
            lines.append("标准表：" + "、".join(dict.fromkeys(tables)))
        if clauses:
            lines.append("标准条款：" + "、".join(dict.fromkeys(clauses)))

        # 依据类字段（数据版本 / 指纹 / 命中条目 / 表 / 条款）一个都没有时，
        # 说明这是保存时未冻结依据的旧 Record：明确降级，不伪造。
        has_detail = any(
            marker in "\n".join(lines)
            for marker in ("标准数据版本", "标准数据指纹",
                           "标准表", "标准条款"))
        if not has_detail:
            lines.append("该历史记录保存时未包含完整标准依据。")
        return lines
