from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QApplication, QWidget


class TouchDragScroll(QObject):
    """Also support Pi displays that report a finger as a held left mouse button."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.areas: set[QAbstractScrollArea] = set()
        self.area = None
        self.pressed = None
        self.dragging = False
        self.start = None
        self.value = 0
        QApplication.instance().installEventFilter(self)

    def register(self, area: QAbstractScrollArea) -> None:
        self.areas.add(area)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            # Ignored presses on labels propagate to parents as the same gesture.
            if self.area is not None:
                return False
            self.dragging = False
            widget = watched if isinstance(watched, QWidget) else None
            while widget is not None:
                if widget in self.areas and widget.verticalScrollBar().maximum() > 0:
                    # Let the scrollbar keep its normal thumb and track interaction.
                    if watched is widget.verticalScrollBar():
                        break
                    self.area = widget
                    self.start = event.globalPosition()
                    self.value = widget.verticalScrollBar().value()
                    self.pressed = watched
                    break
                widget = widget.parentWidget()
        elif kind == QEvent.Type.MouseMove and self.area is not None:
            movement = event.globalPosition() - self.start
            if (
                not self.dragging
                and abs(movement.y()) >= 12
                and abs(movement.y()) > abs(movement.x())
            ):
                self.dragging = True
                if isinstance(self.pressed, QAbstractButton):
                    self.pressed.setDown(False)
            if self.dragging:
                self.area.verticalScrollBar().setValue(self.value - round(movement.y()))
                return True
        elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            dragging = self.dragging
            self.area = self.pressed = None
            self.dragging = False
            return dragging
        return False
