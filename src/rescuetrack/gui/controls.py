from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import (
    QComboBox, QListView, QStyle, QStyledItemDelegate, QStyleOptionComboBox, QStylePainter,
)


class ComboItemDelegate(QStyledItemDelegate):
    def __init__(self, combo):
        super().__init__(combo.view())
        self.combo = combo

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.row() == self.combo.currentIndex():
            role = QPalette.ColorRole.Text
            if option.state & QStyle.StateFlag.State_Selected:
                role = QPalette.ColorRole.HighlightedText
            mark = QRect(option.rect.right() - 24, option.rect.top(), 20, option.rect.height())
            painter.save()
            painter.setPen(option.palette.color(role))
            painter.drawText(mark, Qt.AlignmentFlag.AlignCenter, "✓")
            painter.restore()


class SelectBox(QComboBox):
    def __init__(self):
        super().__init__()
        self.setView(QListView())
        self.setItemDelegate(ComboItemDelegate(self))
        self.setMaxVisibleItems(8)

    def showPopup(self):
        view = self.view()
        width = view.sizeHintForColumn(self.modelColumn()) + 8
        if self.count() > self.maxVisibleItems():
            width += view.verticalScrollBar().sizeHint().width()
        view.setMinimumWidth(min(max(self.width() - 2, width), self.screen().availableGeometry().width() - 12))
        super().showPopup()

    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        style = self.style()
        field = style.subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        if self.currentIndex() == -1:
            option.currentText = self.placeholderText()
            option.palette.setColor(QPalette.ColorRole.ButtonText, option.palette.color(QPalette.ColorRole.PlaceholderText))
        icon_width = option.iconSize.width() + 4 if not option.currentIcon.isNull() else 0
        option.currentText = option.fontMetrics.elidedText(
            option.currentText, Qt.TextElideMode.ElideRight, max(0, field.width() - icon_width)
        )
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        arrow = style.subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self
        ).center()
        path = QPainterPath()
        path.moveTo(arrow.x() - 4, arrow.y() - 2)
        path.lineTo(arrow.x(), arrow.y() + 2)
        path.lineTo(arrow.x() + 4, arrow.y() - 2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(option.palette.color(QPalette.ColorRole.ButtonText), 1.5))
        painter.drawPath(path)
