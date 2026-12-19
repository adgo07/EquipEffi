"""无侧栏任务首页，最近记录来自正式服务。"""
import logging
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame,
                              QLabel, QPushButton, QTableWidgetItem, QScrollArea, QAbstractItemView,
                              QStyleOptionButton, QStyle, QStylePainter, QSizePolicy)
from ..labels import saved_record_conclusion, saved_standard_code
from ..style import brand, icon
from ..widgets.page_layout import page_gutter
from ..widgets.compact_table import CompactTable


class TaskCard(QPushButton):
    """保留原生按钮键盘/焦点行为，图标与动作名称分行排列。"""

    def __init__(self, name, description, symbol, primary=False):
        super().__init__(name)
        self.setObjectName("taskCard")
        self.setProperty("recommendedAction", primary)
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(name)
        self.setAccessibleDescription(description)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 20, 16, 20)
        layout.setSpacing(10)
        symbol_label = QLabel()
        symbol_label.setObjectName("taskIcon")
        symbol_label.setProperty("recommendedAction", primary)
        symbol_label.setContentsMargins(9, 0, 0, 0)
        symbol_label.setFixedSize(46, 46)
        symbol_label.setPixmap(icon(symbol, "#116FAE" if primary else "#197CC2").pixmap(28, 28))
        layout.addWidget(symbol_label, alignment=Qt.AlignmentFlag.AlignLeft)
        title = QLabel(name)
        title.setObjectName("taskTitle")
        title.setProperty("recommendedAction", primary)
        title.setWordWrap(True)
        title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        heading_row = QHBoxLayout()
        heading_row.addWidget(title)
        if primary:
            badge = QLabel("推荐")
            badge.setObjectName("taskRecommendation")
            heading_row.addWidget(badge)
        heading_row.addStretch()
        layout.addLayout(heading_row)
        caption = QLabel(description)
        caption.setWordWrap(True)
        caption.setObjectName("taskDescription")
        layout.addWidget(caption)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self):
        return QSize(200, 172)

    def minimumSizeHint(self):
        return QSize(0, 150)

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        option.icon = QIcon()
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)


class HomePage(QWidget):
    def __init__(self, service, navigator=None, parent=None, *, transformer=None, motor=None,
                 analysis_available=True, batch_available=True, batch_history=None):
        super().__init__(parent)
        self.service, self.navigator = service, navigator
        self.analysis_available = analysis_available
        self.batch_history = batch_history
        self._recent_batch_id = None
        self._record_ids = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        page_gutter(layout, scroll.viewport())
        layout.setSpacing(18)
        bar = QHBoxLayout()
        self.brand = brand()
        self.brand.setFixedWidth(180)
        bar.addWidget(self.brand)
        divider = QFrame()
        divider.setFixedSize(1, 60)
        divider.setStyleSheet("background:#BAD0E0;")
        bar.addWidget(divider)
        titles = QVBoxLayout()
        title = QLabel("设备能效分析工具")
        title.setObjectName("homeHeading")
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        titles.addWidget(title)
        bar.addLayout(titles, 1)
        settings = QPushButton("设置")
        settings.setIcon(icon("settings"))
        settings.clicked.connect(lambda: navigator.open_settings() if navigator else None)
        bar.addWidget(settings)
        layout.addLayout(bar)
        self.cards = QGridLayout()
        self.cards.setSpacing(14)
        self.task_buttons = []
        primary_task = "批量评价" if batch_available else "新建分析" if analysis_available else "标准库"
        for name, description, symbol, action in (
            ("标准库", "标准要求与适用范围", "book", self._open_standard),
            ("新建分析", "单台设备能效评价", "plus", self._start_new_analysis),
            ("批量评价", "多台设备填报", "excel", lambda: navigator.open_batch() if navigator else None),
            ("分析记录", "单台与批量评价结果", "records", lambda: navigator.open_records() if navigator else None),
        ):
            button = TaskCard(name, description, symbol, primary=name == primary_task)
            button.clicked.connect(action)
            self.task_buttons.append(button)
        self.task_buttons[1].setEnabled(analysis_available)
        if not analysis_available:
            self.task_buttons[1].setToolTip("当前没有可用的设备能效标准。")
        self.task_buttons[2].setEnabled(batch_available)
        if not batch_available:
            self.task_buttons[2].setToolTip("当前没有可用于批量评价的标准。")
        self.task_buttons[3].setEnabled(service is not None)
        layout.addLayout(self.cards)
        self.recent_card = QFrame()
        self.recent_card.setObjectName("homeRecent")
        self.recent_card.setStyleSheet("QFrame#homeRecent {background:white; border:1px solid #DAE7F1; border-radius:12px;}")
        recent = QVBoxLayout(self.recent_card)
        recent.setContentsMargins(18, 16, 18, 16)
        row = QHBoxLayout()
        recent_title = QLabel("最近分析记录")
        recent_title.setStyleSheet("font-size:16px; font-weight:600;")
        row.addWidget(recent_title)
        row.addStretch()
        all_records = QPushButton("查看全部")
        all_records.setEnabled(service is not None)
        all_records.clicked.connect(lambda: navigator.open_records() if navigator else None)
        all_records.setProperty("role", "light")
        row.addWidget(all_records)
        recent.addLayout(row)
        self.records = CompactTable(["设备/项目", "采用标准", "结论", "评价日期", "操作"],
                                    [210, 160, 100, 115, 68], [200, 180, 75, 110, 62])
        self.records.setAccessibleName("最近分析记录")
        self.records.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.records.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.records.cellActivated.connect(lambda row, column: self._open_record(row))
        self.records.cellDoubleClicked.connect(lambda row, column: self._open_record(row))
        recent.addWidget(self.records)
        self.record_status = QLabel()
        self.record_status.setWordWrap(True)
        self.record_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.record_status.setMinimumHeight(64)
        recent.addWidget(self.record_status)
        self.retry_button = QPushButton("重试")
        self.retry_button.clicked.connect(self.refresh)
        recent.addWidget(self.retry_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.new_analysis_button = QPushButton("新建分析")
        self.new_analysis_button.clicked.connect(self._start_new_analysis)
        self.new_analysis_button.setEnabled(navigator is not None)
        recent.addWidget(self.new_analysis_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.recent_batch = QWidget()
        batch_row = QHBoxLayout(self.recent_batch)
        batch_row.setContentsMargins(0, 0, 0, 0)
        self.recent_batch_status = QLabel()
        self.recent_batch_status.setWordWrap(True)
        self.recent_batch_status.setTextFormat(Qt.TextFormat.PlainText)
        batch_row.addWidget(self.recent_batch_status, 1)
        self.recent_batch_button = QPushButton("打开批次")
        self.recent_batch_button.clicked.connect(self._open_recent_batch)
        batch_row.addWidget(self.recent_batch_button)
        self.recent_batch.setVisible(batch_history is not None)
        recent.addWidget(self.recent_batch)
        layout.addWidget(self.recent_card)
        layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self._columns = 0
        self.refresh()

    def resizeEvent(self, event):
        self.brand.setFixedWidth(180)
        columns = 4 if self.width() >= 900 else 2 if self.width() >= 540 else 1
        if columns != self._columns:
            self._columns = columns
            for index, button in enumerate(self.task_buttons):
                self.cards.addWidget(button, index // columns, index % columns)
            for column in range(4):
                self.cards.setColumnStretch(column, 1 if column < columns else 0)
        super().resizeEvent(event)

    def refresh(self):
        batch_failed = self._refresh_recent_batch()
        self.records.hide()
        self.record_status.show()
        self._record_ids = []
        self.new_analysis_button.hide()
        try:
            records = self.service.list_records(limit=5) if self.service is not None else ()
        except Exception:
            logging.getLogger("equipeffi.qt.home").exception("最近分析记录读取失败")
            self.records.setRowCount(0)
            self.record_status.setText("暂时无法读取记录")
            self.retry_button.show()
            return
        self.retry_button.setVisible(batch_failed)
        self.records.setVisible(bool(records))
        self.record_status.setVisible(not records)
        self.records.setRowCount(len(records))
        self.records.fit_content_height = True
        self.record_status.setText("" if records else "暂无分析记录")
        self.new_analysis_button.setVisible(not records and self.analysis_available)
        for row, record in enumerate(records):
            values = getattr(record, "input_snapshot", None) or {}
            name = (values.get("project_name") or values.get("equipment_no")
                    or values.get("device_name") or record.product_category)
            conclusion = saved_record_conclusion(record)
            self._record_ids.append(record.record_id)
            standard_code = saved_standard_code(record).replace("—", "-")
            for column, value in enumerate((name, standard_code, conclusion, record.as_of)):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, record.record_id)
                self.records.setItem(row, column, item)
            self.records.row_action(row, 4, "打开", f"打开{name}的分析记录", self._open_record)

    def _refresh_recent_batch(self) -> bool:
        self._recent_batch_id = None
        self.recent_batch_button.hide()
        if self.batch_history is None:
            return False
        try:
            batches = self.batch_history.list_batch_records(limit=1)
        except Exception:
            logging.getLogger("equipeffi.qt.home").exception("最近批次读取失败")
            self.recent_batch_status.setText("暂时无法读取最近批次")
            return True
        if batches:
            batch = batches[0]
            self._recent_batch_id = batch.batch_record_id
            title = batch.source_file_name or "批量评价"
            status = f"最近批次：{title} · {batch.evaluation_date} · {batch.total_quantity} 台"
            summary = getattr(batch, "summary", {}) or {}
            if summary.get("input_error_rows"):
                status += f" · 待修正 {summary['input_error_rows']} 行"
            self.recent_batch_status.setText(status)
            self.recent_batch_button.setVisible(self.navigator is not None)
        else:
            self.recent_batch_status.setText("暂无批次记录")
        return False

    def _open_recent_batch(self):
        if self.navigator and self._recent_batch_id:
            self.navigator.open_batch_record(self._recent_batch_id)

    def _start_new_analysis(self):
        if self.navigator:
            self.navigator.open_analysis()

    def _open_standard(self):
        if self.navigator:
            self.navigator.open_standards()

    def _open_record(self, row):
        if self.navigator and 0 <= row < len(self._record_ids):
            self.navigator.open_records(record_id=self._record_ids[row])
