"""记录快照文本的可读排版；不重算、不补齐或改写字段。"""
from html import escape
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


class ReadableDetail(QLabel):
    def __init__(self, text=""):
        super().__init__()
        self._plain = ""
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setText(text)

    def setText(self, text):
        self._plain = text
        paragraphs = []
        for line in text.splitlines():
            if not line:
                paragraphs.append('<p style="margin:14px 0 0 0;"></p>')
            elif line in ("保存时输入数据", "计算依据", "工作簿与评价信息"):
                paragraphs.append(f'<h3 style="font-size:16px; color:#18364F; margin:18px 0 12px;">{escape(line)}</h3>')
            else:
                name, sep, value = line.partition("：")
                if name in ("评价结论", "设备数量总计") and sep:
                    paragraphs.append(
                        f'<p style="margin:6px 0 12px; color:#193F54;">'
                        f'{escape(name)}： <b style="font-size:22px;">{escape(value)}</b></p>')
                else:
                    content = (f'<span style="color:#506575;">{escape(name)}：</span>{escape(value)}'
                               if sep else escape(line))
                    paragraphs.append(f'<p style="line-height:145%; margin:0 0 8px; color:#213A4F;">{content}</p>')
        super().setText(''.join(paragraphs))
        self.setAccessibleDescription(text)

    def text(self):
        return self._plain

    def clear(self):
        self.setText("")
