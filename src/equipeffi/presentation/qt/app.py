"""Qt 生命周期与消息日志适配；依赖服务由外层注入。"""
import logging

from PySide6.QtCore import Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QMessageBox

from ...application.services.settings_service import SettingsService
from .shell import MainWindow


def show_startup_error(message: str, details: str) -> None:
    application = QApplication.instance() or QApplication([])
    dialog = QMessageBox()
    dialog.setIcon(QMessageBox.Icon.Critical)
    dialog.setWindowTitle("设备能效分析工具启动失败")
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(message)
    dialog.setDetailedText(details)
    dialog.exec()


def install_qt_message_handler(logger: logging.Logger):
    levels = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}

    def handler(kind, context, message):
        logger.log(levels.get(kind, logging.WARNING), "Qt: %s", message)

    return qInstallMessageHandler(handler)


def run(settings: SettingsService, logger: logging.Logger, analysis=None,
        *, batch=None, transformer=None, motor=None, compressor=None, boiler=None, extended=None,
        workspace_id: str | None = None, data_location=None, external_launch_context=None, runtime=None) -> int:
    application = QApplication.instance() or QApplication([])
    previous = install_qt_message_handler(logger)
    try:
        window = MainWindow(settings, analysis, batch=batch,
                            transformer=transformer, motor=motor, compressor=compressor, boiler=boiler, extended=extended,
                            workspace_id=workspace_id, data_location=data_location,
                            external_launch_context=external_launch_context, runtime=runtime)
        window.show()
        return application.exec()
    finally:
        qInstallMessageHandler(previous)
