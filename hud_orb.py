import math
import sys
import time

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget


class TarsHudOrb(QWidget):
    """
    60 FPS Transparent Floating Corner HUD:
    - TARS Monolith (4 articulated bars) + Iron Man Arc Reactor Telemetry Rings
    - States: IDLE, LISTENING (live mic reactive), EXECUTING (telemetry gear), SPEAKING (vocal equalizer)
    - Draggable, always-on-top, per-pixel transparent, zero window border
    """

    state_requested = Signal(str)
    open_dashboard_requested = Signal()
    stop_task_requested = Signal()

    STATES = ("IDLE", "LISTENING", "EXECUTING", "SPEAKING")

    def __init__(self, demo_mode: bool = False):
        super().__init__()
        self.demo_mode = demo_mode

        # Frameless, always-on-top, transparent background, taskbar se hidden (Tool window)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self.canvas_w = 240
        self.canvas_h = 240
        self.setFixedSize(self.canvas_w, self.canvas_h)

        # State variables
        self.state = "IDLE"
        self.status_text = "TARS • STANDBY"
        self.target_level = 0.0
        self.smooth_level = 0.0
        self.hovered = False
        self.t = 0.0
        self.rot_outer = 0.0
        self.rot_inner = 0.0
        self.ripples = []  # [(radius, alpha)]

        # Drag handling
        self._dragging = False
        self._drag_offset = QPoint()
        self._press_pos = QPoint()

        # Live Mic Stream (sirf LISTENING state mein active)
        self._mic_stream = None
        self._live_mic_level = 0.0

        # Position at bottom-right corner above Windows taskbar
        self._snap_bottom_right()

        # 60 FPS animation timer (~16ms)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def _snap_bottom_right(self):
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.right() - self.canvas_w - 14
            y = geo.bottom() - self.canvas_h - 10
            self.move(x, y)

    # ---------------- PUBLIC API (Baad mein tars_engine.py yahi call karega) ----------------

    def set_state(self, state: str, status_text: str = None):
        state = state.upper().strip()
        if state not in self.STATES:
            return
        self.state = state

        default_labels = {
            "IDLE": "TARS • STANDBY",
            "LISTENING": "TARS • LISTENING",
            "EXECUTING": "TARS • EXECUTING",
            "SPEAKING": "TARS • SPEAKING",
        }
        self.status_text = status_text or default_labels[state]

        if state == "LISTENING":
            self._start_mic_monitor()
        else:
            self._stop_mic_monitor()

    def set_audio_level(self, level: float):
        """External TTS / Voice engine se 0.0 - 1.0 audio energy push karne ke liye."""
        self.target_level = max(0.0, min(1.0, float(level)))

    # ---------------- LIVE MIC REACTIVITY ----------------

    def _start_mic_monitor(self):
        if self._mic_stream is not None:
            return
        try:
            def _callback(indata, frames, time_info, status):
                rms = float(np.sqrt(np.mean(indata ** 2)))
                # Normal room speech (~0.01 - 0.14 RMS) ko crisp 0..1 curve par map karo
                normalized = min(1.0, max(0.0, (rms - 0.008) * 9.5))
                self._live_mic_level = normalized

            self._mic_stream = sd.InputStream(
                samplerate=16000,
                channels=1,
                blocksize=512,
                dtype="float32",
                callback=_callback,
            )
            self._mic_stream.start()
        except Exception:
            self._mic_stream = None

    def _stop_mic_monitor(self):
        if self._mic_stream is not None:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None
        self._live_mic_level = 0.0

    # ---------------- ANIMATION LOOP (60 FPS) ----------------

    def _tick(self):
        dt = 0.016
        self.t += dt

        if self.state == "IDLE":
            self.target_level = 0.08 + 0.06 * math.sin(self.t * 1.8)
            self.rot_outer = (self.rot_outer + 0.25) % 360.0
            self.rot_inner = (self.rot_inner - 0.18) % 360.0

        elif self.state == "LISTENING":
            # Real mic input + gentle ambient pulse jab shant ho
            idle_floor = 0.14 + 0.05 * math.sin(self.t * 4.0)
            self.target_level = max(idle_floor, self._live_mic_level)
            self.rot_outer = (self.rot_outer + 0.8 + self.smooth_level * 1.6) % 360.0
            self.rot_inner = (self.rot_inner - 1.1 - self.smooth_level * 1.8) % 360.0

            # Voice spike par expanding cyan sonar ripple spawn karo
            if self._live_mic_level > 0.28 and (not self.ripples or self.ripples[-1][0] > 58):
                self.ripples.append([48.0, 210.0])

        elif self.state == "EXECUTING":
            self.target_level = 0.45 + 0.25 * math.sin(self.t * 6.5)
            self.rot_outer = (self.rot_outer + 2.6) % 360.0
            self.rot_inner = (self.rot_inner - 3.4) % 360.0

        elif self.state == "SPEAKING":
            if self.demo_mode:
                # Demo mode mein natural speech cadence simulate karo (baad mein real TTS PCM aayega)
                cadence = (
                    0.50
                    + 0.28 * math.sin(self.t * 11.0)
                    + 0.18 * math.sin(self.t * 19.3 + 0.7)
                    + 0.10 * math.cos(self.t * 5.2)
                )
                # Natural word pauses
                pause_gate = 1.0 if math.sin(self.t * 2.1) > -0.65 else 0.18
                self.target_level = max(0.08, min(1.0, cadence * pause_gate))
            self.rot_outer = (self.rot_outer + 1.2 + self.smooth_level * 1.4) % 360.0
            self.rot_inner = (self.rot_inner - 1.5 - self.smooth_level * 1.2) % 360.0

        # Smooth spring interpolation (silky, zero jitter)
        lerp_speed = 0.28 if self.target_level > self.smooth_level else 0.14
        self.smooth_level += (self.target_level - self.smooth_level) * lerp_speed

        # Update expanding ripples
        updated_ripples = []
        for rad, alpha in self.ripples:
            rad += 1.45
            alpha -= 6.5
            if alpha > 0 and rad < 94:
                updated_ripples.append([rad, alpha])
        self.ripples = updated_ripples

        self.update()

    # ---------------- VECTOR RENDERING ----------------

    def _palette(self):
        if self.state == "IDLE":
            return (
                QColor(115, 190, 235),   # Primary steel cyan
                QColor(70, 125, 165),    # Secondary ring
                QColor(150, 215, 250),   # Core glow
            )
        if self.state == "LISTENING":
            return (
                QColor(0, 238, 255),     # Electric cyan
                QColor(40, 165, 255),    # Deep azure
                QColor(120, 250, 255),   # Core bright cyan
            )
        if self.state == "EXECUTING":
            return (
                QColor(255, 182, 55),    # Telemetry amber-gold
                QColor(0, 225, 255),     # Cyan dual-gear
                QColor(255, 205, 95),    # Warm core
            )
        # SPEAKING
        return (
            QColor(0, 240, 255),         # Vocal cyan
            QColor(255, 165, 50),        # Warm gold equalizer highlights
            QColor(170, 250, 255),       # Bright radiant core
        )

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        primary, secondary, core_col = self._palette()
        cx, cy = self.canvas_w / 2.0, 146.0
        lvl = self.smooth_level

        # 1. Floating Liquid-Glass Status Pill (top)
        self._draw_status_pill(p, primary)

        # 2. Ambient Outer Glow Halo
        glow_radius = 68.0 + lvl * 22.0 + (6.0 if self.hovered else 0.0)
        glow = QRadialGradient(QPointF(cx, cy), glow_radius)
        c0 = QColor(primary)
        c0.setAlpha(int(65 + lvl * 85))
        c1 = QColor(secondary)
        c1.setAlpha(int(22 + lvl * 35))
        c2 = QColor(0, 0, 0, 0)
        glow.setColorAt(0.0, c0)
        glow.setColorAt(0.55, c1)
        glow.setColorAt(1.0, c2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), glow_radius, glow_radius)

        # 3. Expanding Sonar Ripples (LISTENING voice peaks)
        for rad, alpha in self.ripples:
            rp_col = QColor(primary)
            rp_col.setAlpha(int(alpha))
            p.setPen(QPen(rp_col, 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), rad, rad)

        # 4. State-Specific Outer Energy Ring (Equalizer / Waveform)
        if self.state == "SPEAKING":
            self._draw_speaking_equalizer(p, cx, cy, lvl, primary, secondary)
        elif self.state == "LISTENING":
            self._draw_listening_waves(p, cx, cy, lvl, primary, secondary)

        # 5. Dark Translucent Glass Core Backing (taaki bright white window par bhi crisp dikhe)
        core_bg = QRadialGradient(QPointF(cx, cy), 54.0)
        core_bg.setColorAt(0.0, QColor(14, 24, 38, 228))
        core_bg.setColorAt(0.82, QColor(8, 14, 24, 212))
        core_bg.setColorAt(1.0, QColor(6, 10, 18, 150))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(core_bg))
        p.drawEllipse(QPointF(cx, cy), 53.0, 53.0)

        # 6. Outer Segmented Telemetry Arcs (Arc Reactor Geometry)
        self._draw_arc_rings(p, cx, cy, lvl, primary, secondary)

        # 7. Center Interstellar TARS Monolith (4 Articulated Bars)
        self._draw_tars_monolith(p, cx, cy, lvl, primary, secondary, core_col)

        p.end()

    def _draw_status_pill(self, p: QPainter, accent: QColor):
        # Idle mein subtle dikhega, hover ya active states mein full crisp glass pill
        opacity = 0.55 if (self.state == "IDLE" and not self.hovered) else 0.96
        p.save()
        p.setOpacity(opacity)

        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        p.setFont(font)
        fm = p.fontMetrics()
        text_w = fm.horizontalAdvance(self.status_text)
        pill_w = min(self.canvas_w - 16, max(126, text_w + 34))
        pill_h = 26
        px = (self.canvas_w - pill_w) / 2.0
        py = 14.0
        rect = QRectF(px, py, pill_w, pill_h)

        # Frosted liquid glass gradient fill
        bg_grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        bg_grad.setColorAt(0.0, QColor(24, 36, 54, 215))
        bg_grad.setColorAt(1.0, QColor(10, 16, 26, 225))
        p.setBrush(QBrush(bg_grad))

        border_col = QColor(accent)
        border_col.setAlpha(155)
        p.setPen(QPen(border_col, 1.1))
        p.drawRoundedRect(rect, 13.0, 13.0)

        # Live pulsing status dot
        dot_alpha = int(150 + 105 * (0.5 + 0.5 * math.sin(self.t * 5.5)))
        dot_col = QColor(accent)
        dot_col.setAlpha(dot_alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(dot_col))
        p.drawEllipse(QPointF(px + 13.0, py + pill_h / 2.0), 3.6, 3.6)

        # Status text
        p.setPen(QColor(232, 245, 255, 240))
        text_rect = QRectF(px + 22.0, py, pill_w - 28.0, pill_h)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.status_text)
        p.restore()

    def _draw_arc_rings(self, p: QPainter, cx: float, cy: float, lvl: float, primary: QColor, secondary: QColor):
        # Thin outer hairline ring
        r_outer = 55.0 + lvl * 2.5
        hair_col = QColor(primary)
        hair_col.setAlpha(95 if self.state == "IDLE" else 165)
        p.setPen(QPen(hair_col, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r_outer, r_outer)

        # 3 Rotating Arc Reactor Outer Segments
        p.save()
        p.translate(cx, cy)
        p.rotate(self.rot_outer)
        arc_r = 50.0 + lvl * 2.0
        arc_rect = QRectF(-arc_r, -arc_r, arc_r * 2, arc_r * 2)

        seg_pen = QPen(primary, 3.2 if self.state != "IDLE" else 2.2)
        seg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(seg_pen)
        for angle in (0, 120, 240):
            span = 62 if self.state == "EXECUTING" else 52
            p.drawArc(arc_rect, angle * 16, span * 16)

        # Small precision tick marks on outer ring
        tick_col = QColor(primary)
        tick_col.setAlpha(130)
        p.setPen(QPen(tick_col, 1.2))
        for i in range(24):
            a = math.radians(i * 15)
            r1 = arc_r + 3.5
            r2 = arc_r + (7.5 if i % 6 == 0 else 5.2)
            p.drawLine(QPointF(math.cos(a) * r1, math.sin(a) * r1), QPointF(math.cos(a) * r2, math.sin(a) * r2))
        p.restore()

        # Counter-Rotating Inner Telemetry Ring
        p.save()
        p.translate(cx, cy)
        p.rotate(self.rot_inner)
        in_r = 41.0
        in_rect = QRectF(-in_r, -in_r, in_r * 2, in_r * 2)

        in_col = QColor(secondary)
        in_col.setAlpha(190 if self.state != "IDLE" else 110)
        in_pen = QPen(in_col, 2.2)
        in_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(in_pen)
        for angle in (20, 110, 200, 290):
            p.drawArc(in_rect, angle * 16, 42 * 16)

        # Executing state mein 2 glowing orbital telemetry dots
        if self.state == "EXECUTING":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(primary))
            p.drawEllipse(QPointF(in_r, 0), 3.6, 3.6)
            p.setBrush(QBrush(secondary))
            p.drawEllipse(QPointF(-in_r, 0), 3.6, 3.6)
        p.restore()

    def _draw_listening_waves(self, p: QPainter, cx: float, cy: float, lvl: float, primary: QColor, secondary: QColor):
        # Smooth radial voice-reactive audio ring
        points = 48
        base_r = 60.0 + lvl * 4.0
        path = QPainterPath()
        for i in range(points + 1):
            ang = (i / points) * 2.0 * math.pi
            wave = (
                math.sin(ang * 6.0 + self.t * 8.0) * 4.5
                + math.cos(ang * 3.0 - self.t * 5.0) * 3.5
            ) * (0.25 + lvl * 1.45)
            r = base_r + wave
            pt = QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r)
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        col = QColor(primary)
        col.setAlpha(int(120 + lvl * 120))
        p.setPen(QPen(col, 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _draw_speaking_equalizer(self, p: QPainter, cx: float, cy: float, lvl: float, primary: QColor, secondary: QColor):
        # 36 radial vocal equalizer spikes around orb perimeter
        bars = 36
        inner_r = 58.0
        for i in range(bars):
            ang = math.radians(i * (360.0 / bars) + self.rot_outer * 0.4)
            # Multi-harmonic rhythmic modulation
            harmonic = abs(math.sin(i * 0.65 + self.t * 10.5) * 0.6 + math.cos(i * 1.3 - self.t * 7.2) * 0.4)
            bar_len = 4.0 + (lvl * 21.0) * (0.35 + 0.65 * harmonic)
            outer_r = inner_r + bar_len

            # Alternate cyan & warm gold spikes for Iron-Man JARVIS vocal feel
            bar_col = QColor(secondary if (i % 4 == 0 and bar_len > 12.0) else primary)
            bar_col.setAlpha(int(135 + min(120, bar_len * 5.0)))
            pen = QPen(bar_col, 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)

            p1 = QPointF(cx + math.cos(ang) * inner_r, cy + math.sin(ang) * inner_r)
            p2 = QPointF(cx + math.cos(ang) * outer_r, cy + math.sin(ang) * outer_r)
            p.drawLine(p1, p2)

    def _draw_tars_monolith(
        self, p: QPainter, cx: float, cy: float, lvl: float, primary: QColor, secondary: QColor, core_col: QColor
    ):
        """Interstellar TARS ke 4 iconic articulated vertical monolith bars."""
        p.save()
        p.translate(cx, cy)

        # Executing state mein halka mechanical tilt feel
        if self.state == "EXECUTING":
            p.rotate(math.sin(self.t * 3.5) * 8.0)

        bar_w = 7.2
        gap = 3.2
        total_w = 4 * bar_w + 3 * gap
        start_x = -total_w / 2.0

        for idx in range(4):
            bx = start_x + idx * (bar_w + gap)

            if self.state == "IDLE":
                h_scale = 0.72 + 0.08 * math.sin(self.t * 2.0 + idx * 0.6)
                y_shift = 0.0
            elif self.state == "LISTENING":
                # Live mic voice equalizer bounce across the 4 monolith columns
                freq_w = [0.75, 1.0, 0.92, 0.70][idx]
                h_scale = 0.48 + min(0.58, lvl * 0.65 * freq_w) + 0.07 * math.sin(self.t * 9.0 + idx * 1.1)
                y_shift = 0.0
            elif self.state == "EXECUTING":
                # Articulated walking/telemetry shift like Interstellar TARS moving
                h_scale = 0.78 + 0.14 * math.sin(self.t * 7.0 + idx * 1.4)
                y_shift = math.sin(self.t * 6.0 + idx * 1.5) * 4.5
            else:  # SPEAKING
                wave = abs(math.sin(self.t * 12.0 + idx * 1.25))
                h_scale = 0.45 + lvl * (0.45 + 0.25 * wave)
                y_shift = 0.0

            bar_h = 40.0 * h_scale
            by = -bar_h / 2.0 + y_shift
            rect = QRectF(bx, by, bar_w, bar_h)

            # Luminous holographic metallic gradient
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            top_c = QColor(core_col)
            top_c.setAlpha(235 if self.state != "IDLE" else 175)
            bot_c = QColor(primary if idx % 2 == 0 else secondary)
            bot_c.setAlpha(185 if self.state != "IDLE" else 120)
            grad.setColorAt(0.0, top_c)
            grad.setColorAt(1.0, bot_c)

            p.setPen(QPen(QColor(255, 255, 255, 110), 0.7))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(rect, 1.8, 1.8)

            # TARS upper display screen slit (signature detail on bar 2 & 3)
            if idx in (1, 2):
                slit = QRectF(bx + 1.4, by + 5.0, bar_w - 2.8, 4.2)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(12, 22, 34, 190))
                p.drawRoundedRect(slit, 1.0, 1.0)

        p.restore()

    # ---------------- MOUSE & CONTEXT MENU INTERACTION ----------------

    def enterEvent(self, event):
        self.hovered = True
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def leaveEvent(self, event):
        self.hovered = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._press_pos = event.globalPosition().toPoint()
            self._drag_offset = self._press_pos - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            new_pos = event.globalPosition().toPoint() - self._drag_offset
            self.move(new_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            moved_dist = (event.globalPosition().toPoint() - self._press_pos).manhattanLength()
            self._dragging = False
            # Agar drag nahi kiya (clean single click tha)
            if moved_dist < 6:
                if self.demo_mode:
                    # Demo mode: click karne par next state cycle karo
                    idx = (self.STATES.index(self.state) + 1) % len(self.STATES)
                    self.set_state(self.STATES[idx])
                else:
                    # Live app mode: IDLE <-> LISTENING toggle
                    next_st = "LISTENING" if self.state == "IDLE" else "IDLE"
                    self.state_requested.emit(next_st)
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.open_dashboard_requested.emit()
            event.accept()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: rgba(14, 22, 34, 238);
                color: #E4F4FF;
                border: 1px solid rgba(0, 225, 255, 110);
                border-radius: 10px;
                padding: 6px;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 6px;
            }
            QMenu::item:selected {
                background-color: rgba(0, 220, 255, 55);
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background: rgba(255, 255, 255, 30);
                margin: 4px 8px;
            }
            """
        )

        act_idle = QAction("State: Standby / Idle", self)
        act_listen = QAction("State: Listening (Live Mic)", self)
        act_exec = QAction("State: Executing Task", self)
        act_speak = QAction("State: Speaking (Equalizer)", self)
        act_snap = QAction("Snap to Bottom-Right", self)
        act_quit = QAction("Exit TARS HUD", self)

        act_idle.triggered.connect(lambda: self.set_state("IDLE"))
        act_listen.triggered.connect(lambda: self.set_state("LISTENING"))
        act_exec.triggered.connect(lambda: self.set_state("EXECUTING", "TARS • RUNNING AUTOPILOT"))
        act_speak.triggered.connect(lambda: self.set_state("SPEAKING"))
        act_snap.triggered.connect(self._snap_bottom_right)
        act_quit.triggered.connect(QApplication.quit)

        menu.addAction(act_idle)
        menu.addAction(act_listen)
        menu.addAction(act_exec)
        menu.addAction(act_speak)
        menu.addSeparator()
        menu.addAction(act_snap)
        menu.addAction(act_quit)
        menu.exec(event.globalPos())

    def closeEvent(self, event):
        self._stop_mic_monitor()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    orb = TarsHudOrb(demo_mode=True)
    orb.show()
    print("=== TARS Floating Corner HUD Preview ===")
    print("• Single Left-Click on Orb  -> Cycle states (Idle -> Listening -> Executing -> Speaking)")
    print("• Right-Click on Orb        -> Direct state menu & Exit")
    print("• Drag Orb                  -> Move anywhere on screen")
    print("• Listening state mein mic par bolo -> Real-time voice waveform react karega!")
    sys.exit(app.exec())