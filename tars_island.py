import ctypes
from ctypes import wintypes
import math
import sys
import time

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from hud_orb import TarsHudOrb

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
HOTKEY_ID = 707


THEMES = [
    {
        "name": "Warm Dusk",
        "bg_top": (28, 25, 33, 236),
        "bg_bot": (17, 16, 22, 244),
        "accent": (245, 194, 123),      # Cozy warm amber-gold
        "accent2": (235, 142, 118),     # Soft sunset coral
        "listen": (124, 223, 255),      # Gentle aurora blue when listening
        "text": "#F5F1EA",
        "muted": "#A39CA8",
        "rim": (255, 244, 230, 44),
    },
    {
        "name": "Nordic Ice",
        "bg_top": (20, 26, 36, 236),
        "bg_bot": (12, 16, 24, 244),
        "accent": (128, 222, 255),      # Soft glacial cyan
        "accent2": (165, 180, 252),     # Calm lavender-blue
        "listen": (110, 242, 230),
        "text": "#EEF5FA",
        "muted": "#92A4B8",
        "rim": (225, 245, 255, 42),
    },
    {
        "name": "Sage Mist",
        "bg_top": (21, 28, 26, 236),
        "bg_bot": (13, 18, 17, 244),
        "accent": (134, 228, 182),      # Cozy soft jade-mint
        "accent2": (242, 208, 138),     # Warm cream-gold
        "listen": (122, 235, 212),
        "text": "#F0F5F1",
        "muted": "#94A89E",
        "rim": (230, 255, 242, 40),
    },
]


class CozyMonolithWave(QWidget):
    """Capsule ke left side ka living TARS monolith + fluid voice wave."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(46, 36)
        self.state = "IDLE"
        self.level = 0.1
        self.t = 0.0
        self.theme = THEMES[0]

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0

        c_main = QColor(*self.theme["listen"]) if self.state == "LISTENING" else QColor(*self.theme["accent"])
        c_sec = QColor(*self.theme["accent2"])

        # Soft cozy ambient halo behind monolith
        glow = QRadialGradient(QPointF(cx, cy), 20.0 + self.level * 5.0)
        g0 = QColor(c_main)
        g0.setAlpha(int(65 + self.level * 85))
        glow.setColorAt(0.0, g0)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), 22.0, 22.0)

        # 4 minimal rounded TARS monolith bars
        bar_w = 4.2
        gap = 3.0
        start_x = cx - (4 * bar_w + 3 * gap) / 2.0

        for i in range(4):
            bx = start_x + i * (bar_w + gap)
            if self.state == "IDLE":
                scale = 0.56 + 0.10 * math.sin(self.t * 2.2 + i * 0.7)
            elif self.state == "LISTENING":
                w_mult = [0.75, 1.0, 0.9, 0.7][i]
                scale = 0.36 + min(0.64, self.level * 0.75 * w_mult) + 0.08 * math.sin(self.t * 9.0 + i)
            elif self.state == "EXECUTING":
                scale = 0.62 + 0.25 * math.sin(self.t * 6.5 + i * 1.2)
            else:  # SPEAKING
                scale = 0.38 + self.level * (0.45 + 0.25 * abs(math.sin(self.t * 11.0 + i * 1.1)))

            bh = 22.0 * scale
            by = cy - bh / 2.0
            rect = QRectF(bx, by, bar_w, bh)

            grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            grad.setColorAt(0.0, QColor(255, 250, 244, 240))
            grad.setColorAt(1.0, c_main if i % 2 == 0 else c_sec)

            p.setBrush(QBrush(grad))
            p.drawRoundedRect(rect, 2.0, 2.0)
        p.end()


class FluidAudioRibbon(QWidget):
    """Listening / Speaking state mein capsule ke upar soft Siri-style fluid wave."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self.level = 0.0
        self.t = 0.0
        self.theme = THEMES[0]
        self.active = False

    def paintEvent(self, event):
        if not self.active:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        mid_y = h / 2.0
        amp = 3.0 + self.level * 9.5

        layers = [
            (QColor(*self.theme["listen"], 175), 1.0, 1.0, 0.0, 2.0),
            (QColor(*self.theme["accent"], 130), 0.78, 1.45, 1.4, 1.5),
            (QColor(*self.theme["accent2"], 95), 0.55, 1.9, 2.6, 1.2),
        ]

        for col, scale_a, freq, phase, width in layers:
            path = QPainterPath()
            steps = 64
            for i in range(steps + 1):
                x = (i / steps) * w
                # Edge taper so wave fades cleanly into nothing at both ends
                env = math.sin((i / steps) * math.pi) ** 1.7
                y = mid_y + math.sin((i / steps) * math.pi * 4.0 * freq + self.t * 6.5 + phase) * amp * scale_a * env
                if i == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.setPen(QPen(col, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.end()


class CozyTarsIsland(QWidget):
    """
    Zero-window Floating Dynamic Command Island:
    - Summon from anywhere with Alt + Space or clicking the Corner Orb
    - Smooth spring glide-up, warm smoked-glass aesthetic, fluid mic wave, floating reply card
    """

    command_submitted = Signal(str)
    stop_requested = Signal()

    def __init__(self, orb: TarsHudOrb):
        super().__init__()
        self.orb = orb
        self.theme_idx = 0
        self.theme = THEMES[0]
        self.state = "IDLE"
        self.status_hint = "Ready when you are"
        self.voice_live = False
        self.has_reply = False
        self._visible_state = False

        # Audio / Animation state
        self.t = 0.0
        self._mic_stream = None
        self._raw_mic = 0.0
        self.smooth_lvl = 0.1

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.capsule_w = 640
        self.compact_h = 116      # Shadow + sleek floating pill
        self.expanded_h = 335     # Shadow + floating reply card + pill
        self.setFixedSize(self.capsule_w, self.compact_h)

        self._build_ui()
        self._apply_theme()
        self._register_global_hotkey()

        # Escape key hides smoothly
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.hide_island)

        # Link Corner Orb click -> toggle Cozy Island
        self.orb.state_requested.connect(lambda _: self.toggle_island())

        # 60 FPS subtle life timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

        self._place_bottom_center(offset_y=0)

    # ---------------- GLOBAL HOTKEY (Alt + Space) ----------------

    def _register_global_hotkey(self):
        try:
            hwnd = int(self.winId())
            ctypes.windll.user32.RegisterHotKey(hwnd, HOTKEY_ID, MOD_ALT | MOD_NOREPEAT, VK_SPACE)
        except Exception:
            pass

    def nativeEvent(self, eventType, message):
        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.toggle_island()
                return True, 0
        except Exception:
            pass
        return super().nativeEvent(eventType, message)

    # ---------------- UI STRUCTURE ----------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 22)
        root.setSpacing(10)

        # 1. FLOATING THOUGHT / REPLY CARD (Hidden jab tak message na ho)
        self.reply_card = QWidget()
        self.reply_card.setVisible(False)
        rc_lay = QVBoxLayout(self.reply_card)
        rc_lay.setContentsMargins(18, 14, 18, 14)
        rc_lay.setSpacing(8)

        # Card top subtle header (Status + Clear)
        rc_top = QHBoxLayout()
        self.lbl_status = QLabel("✦  TARS")
        self.lbl_status.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))

        btn_clear = QPushButton("Clear")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setFixedHeight(22)
        btn_clear.clicked.connect(self._collapse_reply_card)
        self.btn_clear = btn_clear

        rc_top.addWidget(self.lbl_status)
        rc_top.addStretch(1)
        rc_top.addWidget(btn_clear)
        rc_lay.addLayout(rc_top)

        # Scrollable clean conversation view
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("background: transparent; border: none;")
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.msg_holder = QWidget()
        self.msg_holder.setStyleSheet("background: transparent;")
        self.msg_lay = QVBoxLayout(self.msg_holder)
        self.msg_lay.setContentsMargins(0, 2, 4, 2)
        self.msg_lay.setSpacing(10)
        self.msg_lay.addStretch(1)
        self.scroll.setWidget(self.msg_holder)
        rc_lay.addWidget(self.scroll, stretch=1)

        root.addWidget(self.reply_card, stretch=1)

        # 2. FLUID AUDIO RIBBON (Appears smoothly only when listening/speaking)
        self.ribbon = FluidAudioRibbon()
        self.ribbon.setVisible(False)
        root.addWidget(self.ribbon)

        # 3. MAIN COZY FLOATING COMMAND CAPSULE
        self.capsule = QWidget()
        self.capsule.setFixedHeight(62)
        cap_lay = QHBoxLayout(self.capsule)
        cap_lay.setContentsMargins(12, 8, 12, 8)
        cap_lay.setSpacing(10)

        self.monolith = CozyMonolithWave()
        cap_lay.addWidget(self.monolith)

        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("Ask TARS anything...   (Alt + Space)")
        self.cmd_input.setFont(QFont("Segoe UI", 11))
        self.cmd_input.returnPressed.connect(self._on_submit)
        cap_lay.addWidget(self.cmd_input, stretch=1)

        # Subtle Theme Switch Dot (Cozy Warm Dusk / Nordic Ice / Sage Mist)
        self.btn_theme = QPushButton("◐")
        self.btn_theme.setToolTip("Switch Cozy Theme")
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.setFixedSize(34, 34)
        self.btn_theme.clicked.connect(self._cycle_theme)
        cap_lay.addWidget(self.btn_theme)

        # Subtle Stop button (ONLY appears while a task is actively running)
        self.btn_stop = QPushButton("■")
        self.btn_stop.setToolTip("Stop TARS (F9)")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setFixedSize(34, 34)
        self.btn_stop.setVisible(False)
        self.btn_stop.clicked.connect(self._on_stop)
        cap_lay.addWidget(self.btn_stop)

        # Mic Toggle Pill
        self.btn_mic = QPushButton("🎙")
        self.btn_mic.setToolTip("Toggle Voice Listening")
        self.btn_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mic.setFixedSize(38, 38)
        self.btn_mic.clicked.connect(self._toggle_voice)
        cap_lay.addWidget(self.btn_mic)

        # Warm Minimal Send Button
        self.btn_send = QPushButton("↑")
        self.btn_send.setToolTip("Send")
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setFixedSize(38, 38)
        self.btn_send.clicked.connect(self._on_submit)
        cap_lay.addWidget(self.btn_send)

        root.addWidget(self.capsule)

    def _apply_theme(self):
        th = self.theme
        self.monolith.theme = th
        self.ribbon.theme = th
        acc = f"rgb({th['accent'][0]}, {th['accent'][1]}, {th['accent'][2]})"
        acc_soft = f"rgba({th['accent'][0]}, {th['accent'][1]}, {th['accent'][2]}, 48)"
        lis = f"rgb({th['listen'][0]}, {th['listen'][1]}, {th['listen'][2]})"

        self.cmd_input.setStyleSheet(
            f"""
            QLineEdit {{
                background: transparent;
                border: none;
                color: {th['text']};
                selection-background-color: {acc_soft};
            }}
            """
        )
        self.lbl_status.setStyleSheet(f"color: {acc}; background: transparent; letter-spacing: 0.6px;")
        self.btn_clear.setStyleSheet(
            f"""
            QPushButton {{
                background: rgba(255, 255, 255, 10);
                border: none;
                border-radius: 10px;
                padding: 2px 10px;
                color: {th['muted']};
                font-size: 8.5pt;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 22);
                color: {th['text']};
            }}
            """
        )
        self.btn_theme.setStyleSheet(
            f"""
            QPushButton {{
                background: rgba(255, 255, 255, 10);
                border: 1px solid rgba(255, 255, 255, 18);
                border-radius: 17px;
                color: {th['muted']};
                font-size: 12pt;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 22);
                color: {acc};
            }}
            """
        )
        self.btn_stop.setStyleSheet(
            """
            QPushButton {
                background: rgba(235, 78, 88, 195);
                border: 1px solid rgba(255, 160, 165, 140);
                border-radius: 17px;
                color: #FFFFFF;
                font-size: 10pt;
            }
            QPushButton:hover { background: rgba(255, 88, 98, 235); }
            """
        )
        mic_bg = f"rgba({th['listen'][0]}, {th['listen'][1]}, {th['listen'][2]}, 55)" if self.voice_live else "rgba(255, 255, 255, 12)"
        mic_bd = lis if self.voice_live else "rgba(255, 255, 255, 20)"
        self.btn_mic.setStyleSheet(
            f"""
            QPushButton {{
                background: {mic_bg};
                border: 1px solid {mic_bd};
                border-radius: 19px;
                color: {th['text']};
                font-size: 12pt;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 24);
            }}
            """
        )
        self.btn_send.setStyleSheet(
            f"""
            QPushButton {{
                background: {acc};
                border: none;
                border-radius: 19px;
                color: #141218;
                font-size: 13pt;
                font-weight: 800;
            }}
            QPushButton:hover {{
                background: {th['text']};
            }}
            """
        )
        self.update()

    # ---------------- CUSTOM COZY SMOKED-GLASS PAINTING ----------------

    def _draw_floating_glass_panel(self, p: QPainter, rect: QRectF, radius: float, glow_strength: float = 0.0):
        th = self.theme

        # Soft physical multi-layer elevation shadow (gives true floating depth over any window)
        for i in range(4, 0, -1):
            sh_rect = rect.adjusted(-i * 2.2, -i * 1.0 + 3.0, i * 2.2, i * 3.0 + 4.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, int(34 - i * 6)))
            p.drawRoundedRect(sh_rect, radius + i * 1.5, radius + i * 1.5)

        # Warm Smoked Obsidian Glass body
        bg = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        bg.setColorAt(0.0, QColor(*th["bg_top"]))
        bg.setColorAt(1.0, QColor(*th["bg_bot"]))
        p.setBrush(QBrush(bg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, radius, radius)

        # Gentle cozy inner ambient tint (left side near monolith)
        accent_rgb = th["listen"] if self.state == "LISTENING" else th["accent"]
        glow = QRadialGradient(QPointF(rect.left() + 48, rect.center().y()), 210)
        glow.setColorAt(0.0, QColor(*accent_rgb, int(24 + glow_strength * 32)))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(glow))
        p.drawRoundedRect(rect, radius, radius)

        # Subtle warm specular rim border
        rim_grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        rim_grad.setColorAt(0.0, QColor(*th["rim"]))
        rim_grad.setColorAt(0.5, QColor(255, 255, 255, 18))
        rim_grad.setColorAt(1.0, QColor(255, 255, 255, 10))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(rim_grad), 1.15))
        p.drawRoundedRect(rect.adjusted(0.6, 0.6, -0.6, -0.6), radius, radius)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Draw Reply Glass Card if visible
        if self.reply_card.isVisible():
            rc_geo = QRectF(self.reply_card.geometry())
            self._draw_floating_glass_panel(p, rc_geo, radius=22.0, glow_strength=0.25)

        # Draw Main Floating Command Capsule
        cap_geo = QRectF(self.capsule.geometry())
        self._draw_floating_glass_panel(p, cap_geo, radius=31.0, glow_strength=self.smooth_lvl)
        p.end()

    # ---------------- POSITIONING & SMOOTH SPRING SHOW/HIDE ----------------

    def _target_pos(self, height: int) -> QPoint:
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = geo.center().x() - self.capsule_w // 2
        y = geo.bottom() - height - 8
        return QPoint(x, y)

    def _place_bottom_center(self, offset_y: int = 0):
        pt = self._target_pos(self.height())
        self.move(pt.x(), pt.y() + offset_y)

    def _force_focus(self):
        self.raise_()
        self.activateWindow()
        try:
            ctypes.windll.user32.SetForegroundWindow(int(self.winId()))
        except Exception:
            pass
        self.cmd_input.setFocus()

    def show_island(self):
        if self._visible_state:
            self._force_focus()
            return
        self._visible_state = True
        end_pos = self._target_pos(self.height())
        start_pos = QPoint(end_pos.x(), end_pos.y() + 26)

        self.setWindowOpacity(0.0)
        self.move(start_pos)
        self.show()

        self._anim_pos = QPropertyAnimation(self, b"pos", self)
        self._anim_pos.setDuration(240)
        self._anim_pos.setStartValue(start_pos)
        self._anim_pos.setEndValue(end_pos)
        self._anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._anim_op = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim_op.setDuration(210)
        self._anim_op.setStartValue(0.0)
        self._anim_op.setEndValue(1.0)
        self._anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._anim_pos.start()
        self._anim_op.start()
        QTimer.singleShot(40, self._force_focus)

    def hide_island(self):
        if not self._visible_state:
            return
        self._visible_state = False
        start_pos = self.pos()
        end_pos = QPoint(start_pos.x(), start_pos.y() + 20)

        self._anim_pos = QPropertyAnimation(self, b"pos", self)
        self._anim_pos.setDuration(170)
        self._anim_pos.setStartValue(start_pos)
        self._anim_pos.setEndValue(end_pos)
        self._anim_pos.setEasingCurve(QEasingCurve.Type.InCubic)

        self._anim_op = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim_op.setDuration(160)
        self._anim_op.setStartValue(self.windowOpacity())
        self._anim_op.setEndValue(0.0)
        self._anim_op.finished.connect(self.hide)

        self._anim_pos.start()
        self._anim_op.start()

    def toggle_island(self):
        if self._visible_state:
            self.hide_island()
        else:
            self.show_island()

    def _expand_reply_card(self):
        if not self.reply_card.isVisible():
            self.reply_card.setVisible(True)
            self.setFixedSize(self.capsule_w, self.expanded_h)
            self._place_bottom_center(offset_y=0)

    def _collapse_reply_card(self):
        self.reply_card.setVisible(False)
        # Clear message labels cleanly
        while self.msg_lay.count() > 1:
            item = self.msg_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.setFixedSize(self.capsule_w, self.compact_h)
        self._place_bottom_center(offset_y=0)

    # ---------------- LIVE MIC & 60 FPS ANIMATION ----------------

    def _start_mic(self):
        if self._mic_stream is not None:
            return
        try:
            def _cb(indata, frames, t_info, status):
                rms = float(np.sqrt(np.mean(indata ** 2)))
                self._raw_mic = min(1.0, max(0.0, (rms - 0.008) * 9.5))

            self._mic_stream = sd.InputStream(
                samplerate=16000, channels=1, blocksize=512, dtype="float32", callback=_cb
            )
            self._mic_stream.start()
        except Exception:
            self._mic_stream = None

    def _stop_mic(self):
        if self._mic_stream is not None:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None
        self._raw_mic = 0.0

    def _tick(self):
        self.t += 0.016
        if self.state == "LISTENING":
            target = max(0.16, self._raw_mic)
        elif self.state == "SPEAKING":
            target = 0.45 + 0.30 * abs(math.sin(self.t * 9.5)) + 0.15 * math.sin(self.t * 17.0)
        elif self.state == "EXECUTING":
            target = 0.42 + 0.20 * math.sin(self.t * 5.0)
        else:
            target = 0.08 + 0.04 * math.sin(self.t * 2.0)

        self.smooth_lvl += (target - self.smooth_lvl) * 0.22
        self.monolith.t = self.t
        self.monolith.level = self.smooth_lvl
        self.monolith.state = self.state
        self.monolith.update()

        if self.ribbon.isVisible():
            self.ribbon.t = self.t
            self.ribbon.level = self.smooth_lvl
            self.ribbon.update()

        self.update()

    # ---------------- ACTIONS & STATE SYNC ----------------

    def set_state(self, state: str, status_text: str = None):
        self.state = state.upper()
        self.orb.set_state(self.state, status_text)
        self.btn_stop.setVisible(self.state == "EXECUTING")

        wave_on = self.state in ("LISTENING", "SPEAKING")
        self.ribbon.active = wave_on
        self.ribbon.setVisible(wave_on)

        if self.state == "LISTENING":
            self._start_mic()
            self.lbl_status.setText("✦  Listening...")
        else:
            self._stop_mic()
            if self.state == "EXECUTING":
                self.lbl_status.setText(f"✦  {status_text or 'Working on it...'}")
            elif self.state == "SPEAKING":
                self.lbl_status.setText("✦  TARS Speaking")
            else:
                self.lbl_status.setText(f"✦  TARS • {self.theme['name']}")

        self._apply_theme()

    def add_message(self, sender: str, text: str, is_user: bool):
        self._expand_reply_card()
        lbl = QLabel()
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setFont(QFont("Segoe UI", 10))
        th = self.theme

        if is_user:
            lbl.setText(text)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
            lbl.setStyleSheet(
                f"color: {th['muted']}; background: transparent; padding: 2px 4px;"
            )
        else:
            lbl.setText(text)
            lbl.setStyleSheet(
                f"color: {th['text']}; background: rgba(255, 255, 255, 10); "
                f"border-radius: 14px; padding: 10px 14px;"
            )

        self.msg_lay.insertWidget(max(0, self.msg_lay.count() - 1), lbl)
        QTimer.singleShot(
            30,
            lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()),
        )

    def _on_submit(self):
        text = self.cmd_input.text().strip()
        if not text:
            return
        self.cmd_input.clear()
        self.add_message("You", text, is_user=True)
        self.command_submitted.emit(text)

        # Standalone preview flow (agle step mein real TARS engine yahan plug hoga)
        if not self.receivers(self.command_submitted):
            self.set_state("EXECUTING", "Thinking & preparing tools...")
            QTimer.singleShot(
                1300,
                lambda: (
                    self.set_state("SPEAKING", "TARS • SPEAKING"),
                    self.add_message(
                        "TARS",
                        f"Cozy Dynamic Island ready hai Boss. Tumne bola: \"{text}\". "
                        "Agar yeh minimal floating vibe pasand aayi, toh agle step mein seedha asli TARS Brain + 31 Tools isse jod dete hain!",
                        is_user=False,
                    ),
                ),
            )
            QTimer.singleShot(3600, lambda: self.set_state("IDLE", "TARS • STANDBY"))

    def _toggle_voice(self):
        self.voice_live = not self.voice_live
        if self.voice_live:
            self.set_state("LISTENING", "TARS • LISTENING")
        else:
            self.set_state("IDLE", "TARS • STANDBY")

    def _on_stop(self):
        self.stop_requested.emit()
        self.set_state("IDLE", "TARS • STOPPED")
        self.add_message("TARS", "Action turant rok diya Boss.", is_user=False)

    def _cycle_theme(self):
        self.theme_idx = (self.theme_idx + 1) % len(THEMES)
        self.theme = THEMES[self.theme_idx]
        self.lbl_status.setText(f"✦  TARS • {self.theme['name']}")
        self._apply_theme()

    def closeEvent(self, event):
        self._stop_mic()
        try:
            ctypes.windll.user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID)
        except Exception:
            pass
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    orb = TarsHudOrb(demo_mode=False)
    orb.show()

    island = CozyTarsIsland(orb=orb)
    island.show_island()

    print("=== TARS Cozy Dynamic Island + Corner Orb ===")
    print("• Press  Alt + Space  (anywhere on PC) -> Smoothly summon / hide Island")
    print("• Single-click Corner Orb              -> Toggle Island")
    print("• Click  ◐  inside pill                -> Switch Warm Dusk / Nordic Ice / Sage Mist")
    print("• Click  🎙  and speak                 -> Live fluid audio ribbon + Orb sync")
    print("• Press  Esc                           -> Tuck Island away cleanly")
    sys.exit(app.exec())