"""Professional Agent Overlay UI component for real-time desktop action status and user takeover."""
from __future__ import annotations

from typing import Callable, Dict, Optional, Tuple
from PyQt6.QtCore import Qt, QPoint, QSettings
from PyQt6.QtGui import QColor, QFont, QCursor
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QApplication,
    QFrame,
)

from theme import C


def _create_btn(text: str, callback: Callable, parent: Optional[QWidget] = None) -> QPushButton:
    btn = QPushButton(text, parent)
    btn.setMinimumHeight(28)
    btn.setAccessibleName(text)
    btn.setToolTip(text)
    btn.clicked.connect(callback)
    btn.setStyleSheet(f"""
        QPushButton {{
            background-color: {C.PANEL2};
            color: {C.TEXT};
            border: 1px solid {C.BORDER};
            border-radius: 6px;
            padding: 4px 10px;
            font-size: 11px;
            font-weight: 500;
        }}
        QPushButton:hover {{
            background-color: {C.BORDER_A};
            border-color: {C.PRI};
        }}
        QPushButton:pressed {{
            background-color: {C.PRI_GHO};
        }}
    """)
    return btn


class AgentOverlay(QWidget):
    """
    Floating, frameless, non-focus-stealing desktop overlay.
    Displays agent status chips, active action, screen context, step progress,
    and user control buttons (Pause, Stop, Take Over, Confirm).
    """

    # Status color mapping
    STATUS_COLORS: Dict[str, Tuple[str, str]] = {
        "IDLE": (C.TEXT_DIM, C.PANEL2),
        "OBSERVING": (C.PRI, C.PRI_GHO),
        "RESOLVING": (C.CYAN, C.PRI_GHO),
        "ACTING": (C.ACC, "#382e1e"),
        "VERIFYING": (C.ACC2, "#332c1b"),
        "PAUSED": (C.ACC, "#382e1e"),
        "WAITING_CONFIRMATION": (C.ACC, "#382e1e"),
        "COMPLETED": (C.GREEN, "#1e382b"),
        "SUCCESS": (C.GREEN, "#1e382b"),
        "FAILED": (C.RED, "#3e1e24"),
        "TAKEN_OVER": (C.RED, "#3e1e24"),
        "CANCELLED": (C.TEXT_DIM, C.PANEL2),
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("JARVIS 2.0 Agent Overlay")

        self._drag_pos: Optional[QPoint] = None
        self._on_pause: Optional[Callable[[], None]] = None
        self._on_resume: Optional[Callable[[], None]] = None
        self._on_stop: Optional[Callable[[], None]] = None
        self._on_take_over: Optional[Callable[[], None]] = None
        self._on_confirm: Optional[Callable[[], None]] = None

        self._init_ui()

    def _init_ui(self) -> None:
        self.main_frame = QFrame(self)
        self.main_frame.setStyleSheet(f"""
            QFrame {{
                background-color: {C.PANEL};
                color: {C.TEXT};
                border: 1px solid {C.BORDER_B};
                border-radius: 12px;
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.main_frame)

        frame_layout = QVBoxLayout(self.main_frame)
        frame_layout.setContentsMargins(14, 10, 14, 10)
        frame_layout.setSpacing(6)

        # Header Row: Title & Status Chip & Context Chip
        header_row = QHBoxLayout()
        header_row.setSpacing(8)

        self.title_label = QLabel("AGENT OVERLAY")
        self.title_label.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.title_label.setStyleSheet(f"color: {C.TEXT_DIM}; border: none;")

        self.status_chip = QLabel("IDLE")
        self.status_chip.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.status_chip.setContentsMargins(8, 2, 8, 2)
        self.set_chip_style("IDLE")

        self.context_chip = QLabel("Window context")
        self.context_chip.setFont(QFont("Segoe UI", 9))
        self.context_chip.setStyleSheet(f"color: {C.TEXT_MED}; border: none;")

        header_row.addWidget(self.title_label)
        header_row.addWidget(self.status_chip)
        header_row.addWidget(self.context_chip)
        header_row.addStretch()

        frame_layout.addLayout(header_row)

        # Active Action / Description Label
        self.action_label = QLabel("Ready for instructions.")
        self.action_label.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
        self.action_label.setStyleSheet(f"color: {C.TEXT}; border: none;")
        self.action_label.setWordWrap(True)
        frame_layout.addWidget(self.action_label)

        # Step Progress Label
        self.step_label = QLabel("")
        self.step_label.setFont(QFont("Segoe UI", 9))
        self.step_label.setStyleSheet(f"color: {C.TEXT_DIM}; border: none;")
        self.step_label.hide()
        frame_layout.addWidget(self.step_label)

        # Controls Row
        self.controls_row = QHBoxLayout()
        self.controls_row.setSpacing(6)

        self._paused = False
        self.pause_btn = _create_btn("Pause", self._handle_pause_click, self)
        self.stop_btn = _create_btn("Stop", self._handle_stop_click, self)
        self.takeover_btn = _create_btn("Take Over", self._handle_takeover_click, self)
        self.confirm_btn = _create_btn("Confirm Action", self._handle_confirm_click, self)
        self.confirm_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {C.ACC};
                color: {C.DARK};
                border: 1px solid {C.ACC2};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {C.ACC2};
            }}
        """)
        self.confirm_btn.hide()

        self.controls_row.addWidget(self.pause_btn)
        self.controls_row.addWidget(self.stop_btn)
        self.controls_row.addWidget(self.takeover_btn)
        self.controls_row.addWidget(self.confirm_btn)
        self.controls_row.addStretch()

        frame_layout.addLayout(self.controls_row)
        self.setMinimumWidth(380)
        self.adjustSize()

    def set_chip_style(self, status: str) -> None:
        text_color, bg_color = self.STATUS_COLORS.get(status.upper(), (C.TEXT_DIM, C.PANEL2))
        self.status_chip.setText(status.upper())
        self.status_chip.setStyleSheet(f"""
            QLabel {{
                color: {text_color};
                background-color: {bg_color};
                border: 1px solid {text_color};
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 9px;
                font-weight: bold;
            }}
        """)

    def set_status(self, status: str, message: str = "") -> None:
        self.set_chip_style(status)
        if message:
            self.action_label.setText(message)
        self.adjustSize()

    def set_context(self, active_process: str, window_title: str) -> None:
        title = (window_title[:32] + "...") if len(window_title) > 35 else window_title
        if active_process or title:
            self.context_chip.setText(f"{active_process} · {title}" if active_process else title)
            self.context_chip.show()
        else:
            self.context_chip.hide()

    def set_step(self, current_step: int, total_steps: int, description: str = "") -> None:
        if total_steps > 0:
            self.step_label.setText(f"Step {current_step} of {total_steps}: {description}")
            self.step_label.show()
        else:
            self.step_label.hide()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.pause_btn.setText("Resume")
            self.set_chip_style("PAUSED")
        else:
            self.pause_btn.setText("Pause")

    def show_confirmation(self, required: bool, on_confirm: Optional[Callable[[], None]] = None) -> None:
        self._on_confirm = on_confirm
        if required:
            self.confirm_btn.show()
            self.set_chip_style("WAITING_CONFIRMATION")
        else:
            self.confirm_btn.hide()

    def set_callbacks(
        self,
        on_pause: Optional[Callable[[], None]] = None,
        on_resume: Optional[Callable[[], None]] = None,
        on_stop: Optional[Callable[[], None]] = None,
        on_take_over: Optional[Callable[[], None]] = None,
    ) -> None:
        self._on_pause = on_pause
        self._on_resume = on_resume
        self._on_stop = on_stop
        self._on_take_over = on_take_over

    def _handle_pause_click(self) -> None:
        if not self._paused:
            if self._on_pause:
                self._on_pause()
            self.set_paused(True)
        else:
            if self._on_resume:
                self._on_resume()
            self.set_paused(False)

    def _handle_stop_click(self) -> None:
        if self._on_stop:
            self._on_stop()
        self.set_status("CANCELLED", "Task stopped by user.")

    def _handle_takeover_click(self) -> None:
        if self._on_take_over:
            self._on_take_over()
        self.set_status("TAKEN_OVER", "User took manual control.")

    def _handle_confirm_click(self) -> None:
        self.confirm_btn.hide()
        if self._on_confirm:
            self._on_confirm()

    def reveal(self) -> None:
        settings = QSettings("AssistantWorker", "DesktopAgent")
        point = settings.value("agent_overlay_position", None)
        screen = QApplication.screenAt(point) if isinstance(point, QPoint) else QApplication.screenAt(QCursor.pos())
        screen = screen or QApplication.primaryScreen()
        area = screen.availableGeometry()

        if not isinstance(point, QPoint):
            point = QPoint(area.right() - self.width() - 32, area.top() + 32)

        self.move(
            max(area.left(), min(point.x(), area.right() - self.width())),
            max(area.top(), min(point.y(), area.bottom() - self.height())),
        )
        self.show()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        QSettings("AssistantWorker", "DesktopAgent").setValue("agent_overlay_position", self.pos())
