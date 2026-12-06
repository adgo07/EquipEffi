"""无侧栏首页与正式 Windows 业务壳；沿用最小跨页导航契约。"""
from __future__ import annotations

import base64
import binascii
import logging

from PySide6.QtCore import QByteArray, QTimer, QSize, Qt, QRect
from PySide6.QtGui import QGuiApplication, QCursor
from PySide6.QtWidgets import (QHBoxLayout, QVBoxLayout, QListWidget, QMainWindow,
                              QStackedWidget, QWidget, QFrame, QLabel, QPushButton)

from ...application.services.settings_service import SettingsService
from ...application.standard_runtime import resolve_registered_code
from .navigation import PAGES
from .pages.analysis import AnalysisPage
from .pages.batch import BatchPage
from .pages.boiler_analysis import BoilerAnalysisPage
from .pages.extended_analysis import ExtendedAnalysisPage
from .pages.compressor_analysis import CompressorAnalysisPage
from .pages.home import HomePage
from .pages.motor_analysis import MotorAnalysisPage
from .pages.records import RecordsPage
from .pages.settings import SettingsPage
from .pages.standards import StandardsPage
from .pages.transformer_analysis import DeviceAnalysisPage, TransformerAnalysisPage
from .tokens import TOKENS
from .style import STYLE, brand, icon


# Runtime device id, public selector id, display label and presentation adapter.
_ANALYSIS_ADAPTERS = {
    "pump": ("centrifugal_pump", "离心泵", AnalysisPage),
    "transformer": ("transformer", "变压器", TransformerAnalysisPage),
    "motor": ("motor_lv", "电动机", MotorAnalysisPage),
    "compressor": ("compressor", "空压机", CompressorAnalysisPage),
    "boiler": ("boiler", "工业锅炉", BoilerAnalysisPage),
}


class MainWindow(QMainWindow):
    def __init__(self, settings: SettingsService, analysis=None, *,
                 batch=None, transformer=None, motor=None, compressor=None, boiler=None, extended=None,
                 workspace_id: str | None = None, app_version: str = "",
                 data_location=None, external_launch_context=None, runtime=None):
        super().__init__()
        self.settings = settings
        self.app_version = app_version or _app_version()
        # 用户在批量任务进行中请求关闭时，先拒绝销毁 QThread 所属页面；
        # 待线程真正 finished 后自动重试关闭。
        self._close_pending = False
        services = {"pump": analysis, "transformer": transformer, "motor": motor,
                    "compressor": compressor, "boiler": boiler}
        capabilities = None
        records = analysis
        if runtime is not None:
            services = {device: getattr(runtime, device) for device in _ANALYSIS_ADAPTERS}
            capabilities = runtime.capabilities
            records = runtime.records
            extended = runtime.extended
        devices = [label for device, (_, label, _) in _ANALYSIS_ADAPTERS.items()
                   if services[device] is not None]
        title = "设备能效分析工具"
        if devices and extended is None:
            title += " · " + "、".join(devices) + "能效分析"
        self.setWindowTitle(title)
        self.resize(1280, 800)
        self._settings_from_home = False
        self._first_show = True
        self._geometry_restored = False
        # 允许用户把窗口缩小；页面内容由各自的滚动区域承载，
        # 不得让内容的最小宽度把窗口锁在大尺寸上。
        self.setMinimumSize(560, 420)
        font = self.font()
        font.setPixelSize(TOKENS.font_size)
        self.setFont(font)
        self.setStyleSheet(STYLE)

        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(TOKENS.navigation_width)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(14, 24, 14, 20)
        self.sidebar_brand = brand(46)
        sidebar_layout.addWidget(self.sidebar_brand)
        self.brand_title = QLabel("设备能效分析工具")
        self.brand_title.setWordWrap(True)
        sidebar_layout.addWidget(self.brand_title)
        sidebar_layout.addSpacing(24)
        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.navigation.setAccessibleName("主导航")
        self.navigation.setWordWrap(True)
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.navigation.setIconSize(QSize(18, 18))
        self.navigation.addItems(PAGES)
        self.navigation.item(PAGES.index("表格导入")).setText("批量评价")
        for index, name in enumerate(("home", "book", "plus", "excel", "records", "settings")):
            self.navigation.item(index).setIcon(icon(name))
        # 设置保持原导航索引契约，由独立底部按钮承载。
        self.navigation.item(5).setHidden(True)
        sidebar_layout.addWidget(self.navigation, 1)
        self.settings_button = QPushButton("设置")
        self.settings_button.setCheckable(True)
        self.settings_button.setIcon(icon("settings"))
        self.settings_button.setIconSize(QSize(18, 18))
        self.settings_button.setObjectName("sidebarSettings")
        self.settings_button.clicked.connect(lambda: self.open_settings(from_home=False))
        sidebar_layout.addWidget(self.settings_button)
        self.pages = QStackedWidget()

        enabled_devices = ({cap.device for cap in capabilities if cap.available and cap.enabled}
                           if capabilities is not None else set(services))
        analysis_widgets = {
            device: factory(services[device], navigator=self)
            for device, (_, _, factory) in _ANALYSIS_ADAPTERS.items()
            if device in enabled_devices and services[device] is not None
        }
        self.analysis_page = analysis_widgets.get("pump")
        self.transformer_analysis_page = analysis_widgets.get("transformer")
        self.motor_analysis_page = analysis_widgets.get("motor")
        self.compressor_analysis_page = analysis_widgets.get("compressor")
        self.boiler_analysis_page = analysis_widgets.get("boiler")
        self.extended_page = ExtendedAnalysisPage(extended, self) if extended is not None else None
        if self.extended_page is not None:
            analysis_widgets["extended"] = self.extended_page
        self._standard_reasons = {}
        routes = {}
        if capabilities is not None:
            for capability in capabilities:
                if capability.available and capability.enabled and capability.device in analysis_widgets:
                    routes[capability.display_code] = capability.device
                else:
                    self._standard_reasons[capability.display_code] = (
                        f"{capability.display_code} 标准数据当前不可用，请检查安装。"
                        if capability.enabled else f"{capability.display_code} 当前尚未开放分析。"
                    )
        else:
            for device in analysis_widgets:
                service = analysis_widgets[device].service
                list_overviews = getattr(service, "standard_overviews", None)
                overview = getattr(service, "standard_overview", None)
                overviews = list_overviews() if list_overviews else (overview(),) if overview else ()
                routes.update((item["standard_code"], device) for item in overviews)

        self.device_analysis_page = None
        standalone_analysis = None
        if len(analysis_widgets) > 1 or (analysis_widgets and runtime is not None) or self.extended_page is not None:
            options = [(selector_id, label, analysis_widgets[device])
                       for device, (selector_id, label, _) in _ANALYSIS_ADAPTERS.items()
                       if device in analysis_widgets]
            if runtime is None and "motor" not in analysis_widgets:
                options.insert(2, ("motor_lv", "电动机（尚未开放）", None))
            if self.extended_page is not None:
                options.extend((item["standard_code"], item["name"], self.extended_page)
                               for item in extended.standard_overviews()
                               if routes.get(item["standard_code"]) == "extended")
            selector_routes = {
                code: code if device == "extended" else _ANALYSIS_ADAPTERS[device][0]
                for code, device in routes.items()
            }
            self.device_analysis_page = DeviceAnalysisPage(
                options=options, standard_routes=selector_routes, extended_page=self.extended_page)
        elif analysis_widgets:
            standalone_analysis = next(iter(analysis_widgets.values()))
        self._analysis_routes = {code: analysis_widgets[device] for code, device in routes.items()}
        self.home_page = HomePage(records, self, analysis_available=bool(analysis_widgets),
                                  batch_available=batch is not None,
                                  batch_history=runtime.batch_records if runtime is not None else None)
        self.standards_page = StandardsPage(
            services["pump"], self, transformer=services["transformer"], motor=services["motor"],
            compressor=services["compressor"], boiler=services["boiler"], extended=extended,
            capabilities=capabilities, standard_workbooks=getattr(batch, "standard_workbooks", {}),
        )
        # Phase 8：批量评价页只在装配了批量服务时构建（Excel 仍是 adapter 表面）。
        self.batch_page = (
            BatchPage(
                batch, navigator=self, settings=settings,
                testing_standards=self.standards_page.testing_standards,
                supported_count=self.standards_page.supported_count,
                external_launch_context=external_launch_context,
            )
            if batch is not None else None)
        if self.batch_page is not None:
            self.batch_page.background_idle.connect(self._finish_deferred_close)
        self.records_page = (
            RecordsPage(records, navigator=self, batch=batch,
                        transformer=services["transformer"], motor=services["motor"],
                        batch_history=runtime.batch_records if runtime is not None else None,
                        generic_categories=runtime is not None, analysis_available=bool(analysis_widgets))
            if records is not None else None)
        self.settings_page = SettingsPage(
            settings, services["pump"], app_version=self.app_version, data_location=data_location,
            navigator=self, transformer=services["transformer"], motor=services["motor"],
            compressor=services["compressor"], boiler=services["boiler"], extended=extended,
            capabilities=capabilities,
        )

        self._page_widgets = {
            "首页": self.home_page,
            "标准库": self.standards_page,
            "新建分析": self.device_analysis_page or standalone_analysis,
            "表格导入": self.batch_page,
            "分析记录": self.records_page,
            "设置": self.settings_page,
        }
        for title in PAGES:
            widget = self._page_widgets[title]
            self.pages.addWidget(widget if widget is not None else QWidget())
            if widget is None and title != "首页":
                self.navigation.item(PAGES.index(title)).setFlags(
                    self.navigation.item(PAGES.index(title)).flags() & ~Qt.ItemFlag.ItemIsEnabled)
                self.navigation.item(PAGES.index(title)).setToolTip("此功能暂不可用。")

        layout.addWidget(self.sidebar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(container)
        self.navigation.currentRowChanged.connect(self._on_navigation_changed)
        self.navigation.setCurrentRow(0)
        self._geometry_restored = self._restore("window.geometry", self.restoreGeometry)
        self._restore("window.state", self.restoreState)
        self.settings_home_button = QPushButton("返回首页")
        self.settings_home_button.setProperty("role", "light")
        self.settings_home_button.setIcon(icon("back"))
        self.settings_home_button.clicked.connect(self.open_home)
        self.settings_home_button.hide()
        self.settings_page.header_row.addWidget(self.settings_home_button)
        for screen in QGuiApplication.screens():
            screen.availableGeometryChanged.connect(self._ensure_on_screen)
        QGuiApplication.instance().screenRemoved.connect(self._ensure_on_screen)

    # -- 最小导航契约 -------------------------------------------------------

    def _on_navigation_changed(self, row: int) -> None:
        self.sidebar.setVisible(row != 0 and not (row == 5 and self._settings_from_home))
        if hasattr(self, "settings_home_button"):
            self.settings_home_button.setVisible(row == 5 and self._settings_from_home)
        self.settings_button.setChecked(row == 5)
        self.pages.setCurrentIndex(row)
        widget = self.pages.currentWidget()
        refresh = getattr(widget, "refresh", None)
        if callable(refresh):
            refresh()

    def _show_page(self, title: str) -> None:
        index = PAGES.index(title)
        same_page = self.navigation.currentRow() == index
        self.navigation.setCurrentRow(index)
        self.pages.setCurrentIndex(index)
        if same_page:
            refresh = getattr(self.pages.currentWidget(), "refresh", None)
            if callable(refresh):
                refresh()

    def open_batch(self) -> None:
        if self.batch_page is not None:
            self._show_page("表格导入")

    def open_home(self) -> None:
        self._show_page("首页")

    def open_standards(self, standard_code: str | None = None) -> None:
        self._show_page("标准库")

    def open_analysis(self, workspace_id: str | None = None, *,
                      standard_code: str | None = None) -> None:
        """切到「新建分析」页。

        Phase 7：普通产品流程已取消草稿概念，因此这里只切页，不再载入草稿。
        `workspace_id` 参数保留仅为兼容既有调用方，**不再**驱动任何草稿行为。
        """

        if standard_code is not None:
            try:
                standard_code = resolve_registered_code(
                    standard_code, self._analysis_routes.keys() | self._standard_reasons.keys())
            except ValueError:
                pass
            if standard_code not in self._analysis_routes:
                self._show_page("标准库")
                self.standards_page.show_list(self._standard_reasons.get(
                    standard_code, "该标准尚未开放分析，请从标准库选择已接入的标准。"))
                return
        if self._page_widgets["新建分析"] is None:
            return
        if self.device_analysis_page is not None:
            self.device_analysis_page.select_standard(standard_code)
        else:
            select_standard = getattr(self._page_widgets["新建分析"], "select_standard", None)
            if select_standard is not None:
                select_standard(standard_code)
        self._show_page("新建分析")

    def resizeEvent(self, event):
        if hasattr(self, "sidebar_brand"):
            narrow = event.size().width() < 760
            self.sidebar.setFixedWidth(160 if narrow else TOKENS.navigation_width)
            inset = 8 if narrow else 14
            self.sidebar.layout().setContentsMargins(inset, 24, inset, 20)
            self.sidebar_brand.setFixedWidth(140 if narrow else 180)
        super().resizeEvent(event)

    def open_records(self, record_id: str | None = None) -> None:
        page = self.records_page
        if page is None:
            return
        self._show_page("分析记录")
        if record_id:
            page.show_record(record_id)

    def open_batch_record(self, batch_record_id: str) -> None:
        self.open_records()
        if self.records_page is not None:
            self.records_page.show_batch_record(batch_record_id)

    def open_settings(self, *, from_home=None) -> None:
        self._settings_from_home = (self.navigation.currentRow() == 0 if from_home is None else from_home)
        self._show_page("设置")
        self.sidebar.setVisible(not self._settings_from_home)
        self.settings_home_button.setVisible(self._settings_from_home)

    # -- 窗口状态 -----------------------------------------------------------

    def _restore(self, key, restore):
        value = self.settings.get(key)
        if not value:
            return
        try:
            data = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            logging.getLogger("equipeffi.qt").warning("窗口设置无效，使用默认窗口布局")
            return
        restored = restore(QByteArray(data))
        if not restored:
            logging.getLogger("equipeffi.qt").warning("窗口设置无法恢复，使用默认窗口布局")

        return bool(restored)

    def showEvent(self, event):
        super().showEvent(event)
        if self._first_show:
            self._first_show = False
            if self.windowHandle() is not None:
                self.windowHandle().screenChanged.connect(self._ensure_on_screen)
            # Native frame margins are reliable only after the first show.
            QTimer.singleShot(0, self, self._ensure_on_screen)

    def _ensure_on_screen(self, *_):
        screens = QGuiApplication.screens()
        if not screens:
            return
        current = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        frame = self.frameGeometry()
        screen = max(screens, key=lambda item: frame.intersected(item.availableGeometry()).width()
                     * frame.intersected(item.availableGeometry()).height())
        if not any(frame.intersects(item.availableGeometry()) for item in screens):
            screen = current
        if not self._geometry_restored:
            screen = current
        available = screen.availableGeometry()
        extra_w = max(0, frame.width() - self.width())
        extra_h = max(0, frame.height() - self.height())
        self.setMinimumSize(min(560, max(1, available.width() - extra_w)),
                            min(420, max(1, available.height() - extra_h)))
        if self.isMaximized():
            # Keep maximized restoration; Qt chooses the available work area.
            return
        desired = QRect(frame)
        desired.setWidth(min(frame.width(), available.width()))
        desired.setHeight(min(frame.height(), available.height()))
        if not self._geometry_restored:
            desired.moveCenter(available.center())
        desired.moveLeft(max(available.left(), min(desired.left(), available.right() - desired.width() + 1)))
        desired.moveTop(max(available.top(), min(desired.top(), available.bottom() - desired.height() + 1)))
        self.resize(max(1, desired.width() - extra_w), max(1, desired.height() - extra_h))
        self.move(desired.topLeft())
        self._geometry_restored = True

    def _finish_deferred_close(self) -> None:
        """后台批量线程真正退出后，完成此前被拒绝的窗口关闭请求。"""

        if not self._close_pending:
            return
        self._close_pending = False
        # 不在 QThread.finished 信号栈内直接 close，避免对象销毁与信号派发重入。
        QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        """关闭窗口。

        两类情形必须分开（M2）：

        ```text
        后台批量评价仍在运行（正在写结果 Workbook / 提交 batch_record）
            -> event.ignore()：正式写入不能安全中断，等线程真正结束后自动关闭。

        普通窗口布局保存失败
            -> 记 warning/error 日志后**正常退出**：这是偏好设置，不是正式数据，
               不得因为它拒绝关闭窗口（此前会卡住用户）。
        ```

        正式的 Record / batch_record 写入失败**不会**走到这里：它们的失败在批量
        流程内部就已显式报错，绝不伪装成成功。
        """

        batch_page = self.batch_page
        if batch_page is not None and batch_page.has_active_run():
            self._close_pending = True
            batch_page.notify_close_deferred()
            event.ignore()
            return

        self._close_pending = False
        try:
            self.settings.set(
                "window.geometry",
                base64.b64encode(bytes(self.saveGeometry())).decode("ascii"))
            self.settings.set(
                "window.state",
                base64.b64encode(bytes(self.saveState())).decode("ascii"))
        except Exception:  # noqa: BLE001 - 偏好设置失败不得阻止正常退出
            logging.getLogger("equipeffi.qt").exception(
                "窗口布局保存失败（不影响退出，本次不保存布局偏好）")
        super().closeEvent(event)

def _app_version() -> str:
    try:
        from ... import __version__

        return __version__
    except Exception:  # pragma: no cover - 版本信息缺失不应阻止启动
        return ""
