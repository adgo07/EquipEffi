"""仅在当前页面内按类别保留参数，避免跨类别误用同名字段。"""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox

from .form_fields import selected_category


class CategoryInputs:
    def __init__(self):
        self.current = None
        self.values = {}

    def switch(self, category, controls):
        if self.current is not None:
            saved = {}
            for key, widget in controls.items():
                if isinstance(widget, QComboBox):
                    saved[key] = selected_category(widget)
                elif not getattr(widget.validator(), "rejected_issue", ""):
                    saved[key] = widget.text()
            self.values[self.current] = saved
        self.current = category

    def restore(self, controls):
        for key, value in self.values.get(self.current, {}).items():
            if key not in controls or value is None:
                continue
            widget = controls[key]
            with QSignalBlocker(widget):
                if isinstance(widget, QComboBox):
                    index = widget.findData(value)
                    if index >= 0:
                        widget.setCurrentIndex(index)
                else:
                    widget.setText(value)
