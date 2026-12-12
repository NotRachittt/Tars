import asyncio
import io
import os
import re
import tempfile
import time
import wave
from collections import deque

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import edge_tts
import numpy as np
import pygame
import sounddevice as sd
from dotenv import load_dotenv
from groq import Groq

load_dotenv()
groq_stt = Groq()

# Locked TARS Voice: Madhur (slightly deeper & crisp PA tuning)
VOICE_NAME = "hi-IN-MadhurNeural"
VOICE_RATE = "+6%"
VOICE_PITCH = "-2Hz"

SAMPLE_RATE = 16000
BLOCK_SIZE = 1600  # 100ms chunks
SILENCE_THRESHOLD = 0.018

WHISPER_PHANTOMS = {
    "",
    ".",
    "..",
    "...",
    "you",
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "thanks for watching!",
    "subtitles by the amara.org community",
}

try:
    pygame.mixer.init()
except Exception as e:
    print(f"[Voice Warning]: Audio output init issue: {e}")


def _clean_for_speech(text: str) -> str:
    """Markdown symbols aur lambe URLs hata kar bolne layak clean text banata hai."""
    if not text:
        return ""
    clean = re.sub(r"https?://\S+", "the link", text)
    clean = re.sub(r"[*_#`~>|]", "", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


async def _synthesize_mp3(text: str, voice: str, rate: str, pitch: str) -> bytes:
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate,
        pitch=pitch,
    )
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return buf.getvalue()


def speak(text: str, voice: str = None, rate: str = None, pitch: str = None):
    """Text ko TARS ki neural voice mein bol kar sunata hai (transient drop par auto-retry ke saath)."""
    clean = _clean_for_speech(text)
    if not clean:
        return

    v_name = voice or VOICE_NAME
    v_rate = rate or VOICE_RATE
    v_pitch = pitch or VOICE_PITCH

    mp3_bytes = b""
    for attempt in range(2):
        try:
            mp3_bytes = asyncio.run(_synthesize_mp3(clean, v_name, v_rate, v_pitch))
            if mp3_bytes:
                break
        except Exception as e:
            if attempt == 0:
                time.sleep(0.35)
                continue
            print(f"[Voice Output Error]: {e}")
            return

    if not mp3_bytes:
        return

    try:
        if not pygame.mixer.get_init():
            pygame.mixer.init()

        temp_path = None
        try:
            pygame.mixer.music.load(io.BytesIO(mp3_bytes))
        except Exception:
            fd, temp_path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            with open(temp_path, "wb") as f:
                f.write(mp3_bytes)
            pygame.mixer.music.load(temp_path)

        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)

        try:
            pygame.mixer.music.unload()
        except Exception:
            pass

        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

        # Chhota gap taaki TARS apni hi aakhiri aawaz mic mein dubara na sun le
        time.sleep(0.25)
    except Exception as e:
        print(f"[Audio Playback Error]: {e}")


def calibrate_mic(duration: float = 0.8):
    """Room ke fan/AC noise ko measure karke silence threshold auto-set karta hai."""
    global SILENCE_THRESHOLD
    try:
        print("[Mic]: Room noise calibrate kar raha hoon (1 sec shant raho)...")
        recording = sd.rec(
            int(duration * SAMPLE_RATE),
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
        )
        sd.wait()
        ambient_rms = float(np.sqrt(np.mean(recording ** 2)))
        SILENCE_THRESHOLD = max(0.012, min(0.06, ambient_rms * 2.6))
        print(f"[Mic Ready]: Threshold set to {SILENCE_THRESHOLD:.4f}")
    except Exception as e:
        print(f"[Mic Calibration Warning]: {e} (default threshold use ho raha hai)")


def _float_to_wav_bytes(audio_np: np.ndarray) -> io.BytesIO:
    pcm = np.clip(audio_np, -1.0, 1.0)
    pcm_int16 = (pcm * 32767).astype(np.int16)
    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm_int16.tobytes())
    wav_buf.seek(0)
    return wav_buf


def listen(silence_duration: float = 1.3, max_duration: float = 15.0, standby: bool = False) -> str:
    """Mic se auto-start/auto-stop speech record karke Groq Whisper se Hinglish text nikalta hai."""
    pre_buffer = deque(maxlen=4)
    recorded = []
    speaking = False
    silent_chunks = 0
    speech_chunks = 0
    max_silent_chunks = int(silence_duration * (SAMPLE_RATE / BLOCK_SIZE))
    max_total_chunks = int(max_duration * (SAMPLE_RATE / BLOCK_SIZE))

    prompt_label = "[Standby: 'TARS' bol kar jagao...]" if standby else "[Listening...]"
    print(prompt_label, flush=True)

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=BLOCK_SIZE,
    ) as stream:
        while True:
            chunk, _ = stream.read(BLOCK_SIZE)
            rms = float(np.sqrt(np.mean(chunk ** 2)))

            if not speaking:
                pre_buffer.append(chunk.copy())
                if rms > SILENCE_THRESHOLD:
                    speaking = True
                    recorded.extend(pre_buffer)
                    speech_chunks = 1
                    silent_chunks = 0
            else:
                recorded.append(chunk.copy())
                if rms > SILENCE_THRESHOLD:
                    speech_chunks += 1
                    silent_chunks = 0
                else:
                    silent_chunks += 1

                if silent_chunks >= max_silent_chunks or len(recorded) >= max_total_chunks:
                    break

    if speech_chunks < 3:
        return ""

    audio_np = np.concatenate(recorded, axis=0)
    wav_buf = _float_to_wav_bytes(audio_np)

    try:
        transcription = groq_stt.audio.transcriptions.create(
            file=("speech.wav", wav_buf),
            model="whisper-large-v3-turbo",
            prompt="Boss, TARS, Bye TARS, Shutdown TARS, Ranchoo, Brave, Chrome, Spotify, WhatsApp, Gmail, YouTube, Amazon, VS Code, Hinglish.",
            temperature=0.0,
        )
        text = (transcription.text or "").strip()
        if text.lower() in WHISPER_PHANTOMS:
            return ""
        return text
    except Exception as e:
        print(f"[STT Error]: {e}")
        return ""


if __name__ == "__main__":
    speak("TARS online है Boss. बताइए क्या काम शुरू करें?")