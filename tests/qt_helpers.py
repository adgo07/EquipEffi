"""Qt 测试的控件释放。"""
from PySide6.QtCore import QCoreApplication, QEvent


def dispose_widget(widget) -> None:
    """在当前测试内处理延迟删除，避免 C++ 控件残留到下一用例或解释器退出。"""
    if widget is None:
        return
    try:
        widget.close()
    except RuntimeError:  # already destroyed
        return
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()
