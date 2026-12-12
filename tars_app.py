import math
import sys
import threading
import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication

import tars
from hud_orb import TarsHudOrb
from tars_island import CozyTarsIsland

# Text commands par bhi TARS bole toh True kar dena (Voice commands par hamesha bolega)
SPEAK_TEXT_REPLIES = False


class CommandWorker(QThread):
    """Background thread mein TARS Brain + 31 Tools chalata hai (zero UI freeze)."""

    status_changed = Signal(str)
    reply_ready = Signal(str)
    speaking_started = Signal()
    finished_all = Signal()

    def __init__(self, user_text: str, speak_reply: bool, stop_event: threading.Event):
        super().__init__()
        self.user_text = user_text
        self.speak_reply = speak_reply
        self.stop_event = stop_event

    def run(self):
        try:
            reply = tars.process_command(
                self.user_text,
                voice_mode=False,  # TTS hum reply UI par dikhane ke turant baad chalayenge
                status_cb=lambda st: self.status_changed.emit(st),
                stop_event=self.stop_event,
            )
            if reply and not self.stop_event.is_set():
                self.reply_ready.emit(reply)
                if self.speak_reply:
                    self.speaking_started.emit()
                    tars.speak(reply)
        except Exception as e:
            self.reply_ready.emit(f"Error: {e}")
        finally:
            self.finished_all.emit()


class VoiceListenWorker(QThread):
    """Background mein mic se real speech sun kar command emit karta hai."""

    heard_text = Signal(str)
    listen_stopped = Signal()

    def __init__(self):
        super().__init__()
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            heard = tars.listen(standby=False)
            if heard and not self._cancelled:
                self.heard_text.emit(heard)
        except Exception as e:
            print(f"[Voice Error]: {e}")
        finally:
            self.listen_stopped.emit()


class TarsDesktopController(QObject):
    """Orb + Cozy Island + Real TARS Engine ko sync mein rakhta hai."""

    def __init__(self, orb: TarsHudOrb, island: CozyTarsIsland):
        super().__init__()
        self.orb = orb
        self.island = island
        self.stop_event = threading.Event()
        self.cmd_worker = None
        self.listen_worker = None
        self._busy = False
        self._speaking_t = 0.0

        # Wire Cozy Island signals to real TARS engine
        self.island.command_submitted.connect(self.on_text_command)
        self.island.stop_requested.connect(self.on_stop)

        # Override Island's preview mic button with real voice.listen()
        try:
            self.island.btn_mic.clicked.disconnect()
        except Exception:
            pass
        self.island.btn_mic.clicked.connect(self.toggle_voice_listen)

        # Smooth vocal cadence driver for Corner Orb while TARS is speaking
        self._speak_anim = QTimer(self)
        self._speak_anim.timeout.connect(self._pulse_speaking_orb)

    def _pulse_speaking_orb(self):
        self._speaking_t += 0.03
        cadence = (
            0.50
            + 0.28 * math.sin(self._speaking_t * 11.0)
            + 0.18 * math.sin(self._speaking_t * 19.3)
        )
        pause = 1.0 if math.sin(self._speaking_t * 2.1) > -0.65 else 0.2
        self.orb.set_audio_level(max(0.1, min(1.0, cadence * pause)))

    def on_text_command(self, text: str):
        self._run_command(text, speak_reply=SPEAK_TEXT_REPLIES)

    def _run_command(self, text: str, speak_reply: bool):
        if self._busy:
            self.island.add_message("TARS", "Ek kaam already chal raha hai Boss, pehle woh complete hone do ya Stop dabao.", is_user=False)
            return

        self._busy = True
        self.stop_event.clear()
        self.island.set_state("EXECUTING", "Thinking...")

        self.cmd_worker = CommandWorker(text, speak_reply=speak_reply, stop_event=self.stop_event)
        self.cmd_worker.status_changed.connect(lambda st: self.island.set_state("EXECUTING", st))
        self.cmd_worker.reply_ready.connect(lambda rep: self.island.add_message("TARS", rep, is_user=False))
        self.cmd_worker.speaking_started.connect(self._on_speaking_started)
        self.cmd_worker.finished_all.connect(self._on_command_finished)
        self.cmd_worker.start()

    def _on_speaking_started(self):
        self.island.set_state("SPEAKING", "TARS • SPEAKING")
        self._speak_anim.start(30)

    def _on_command_finished(self):
        self._speak_anim.stop()
        self._busy = False
        self.island.set_state("IDLE", "TARS • STANDBY")

    def toggle_voice_listen(self):
        if self._busy:
            return

        # Agar already listening chal rahi hai -> cancel karo
        if self.listen_worker and self.listen_worker.isRunning():
            self.listen_worker.cancel()
            self.island.voice_live = False
            self.island.set_state("IDLE", "TARS • STANDBY")
            return

        self.island.voice_live = True
        self.island.set_state("LISTENING", "TARS • LISTENING")

        self.listen_worker = VoiceListenWorker()
        self.listen_worker.heard_text.connect(self._on_voice_heard)
        self.listen_worker.listen_stopped.connect(self._on_listen_stopped)
        self.listen_worker.start()

    def _on_voice_heard(self, heard: str):
        self.island.voice_live = False
        low = heard.lower()
        if any(k in low for k in ["shutdown tars", "exit tars", "quit tars"]):
            self.island.add_message("TARS", "Shutting down Boss. Milte hain.", is_user=False)
            QTimer.singleShot(800, QApplication.quit)
            return

        self.island.add_message("You", heard, is_user=True)
        self._run_command(heard, speak_reply=True)

    def _on_listen_stopped(self):
        if not self._busy:
            self.island.voice_live = False
            self.island.set_state("IDLE", "TARS • STANDBY")

    def on_stop(self):
        self.stop_event.set()
        self._speak_anim.stop()
        if self.listen_worker and self.listen_worker.isRunning():
            self.listen_worker.cancel()
        self._busy = False
        self.island.voice_live = False
        self.island.set_state("IDLE", "TARS • STOPPED")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    orb = TarsHudOrb(demo_mode=False)
    orb.show()

    island = CozyTarsIsland(orb=orb)
    controller = TarsDesktopController(orb=orb, island=island)

    island.show_island()
    print("=== TARS Desktop App Online (Nemotron 550B + 31 Tools + Cozy Island) ===")
    print("• Alt + Space       -> Summon / Hide TARS anywhere on Windows")
    print("• Click Corner Orb  -> Toggle Island | Right-Click Orb -> Exit")
    print("• Click 🎙 in pill  -> Speak a real command (auto-executes & replies in voice)")
    sys.exit(app.exec())