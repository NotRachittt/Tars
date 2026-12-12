<div align="center">

# TARS — Cozy Desktop AI Assistant for Windows 11

**A lightweight, voice & text-powered personal assistant that lives on your desktop—not inside a heavy browser tab.**

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/UI-PySide6%20(Qt6)-41CD52?style=for-the-badge&logo=qt&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-11-0078D6?style=for-the-badge&logo=windows11&logoColor=white)
![Tools](https://img.shields.io/badge/Built--in%20Tools-31-FF6F00?style=for-the-badge)

</div>

---

## Why I Built TARS

Most AI assistants force you to switch tabs, copy-paste context, and do all the clicking yourself. I wanted something that actually feels like a quiet, reliable sidekick right on Windows 11.

Instead of a bulky chat window, **TARS** sits out of your way as a **floating corner orb** and a **smoked-glass command capsule** (inspired by the Dynamic Island). Press **`Alt + Space`** from any app, type or speak what you need in natural English or Hinglish, and TARS handles it—from adjusting system settings and managing Chrome profiles to reading your screen, checking WhatsApp, or running multi-step UI tasks.

---

## Key Features

### 1. Cozy Desktop HUD (`PySide6` + Windows 11 DWM)
* **Floating Corner Orb (`hud_orb.py`):** Always-on, non-intrusive status indicator that reacts smoothly to states (`IDLE`, `LISTENING`, `EXECUTING`, `SPEAKING`) and voice cadence.
* **Dynamic Island Command Capsule (`tars_island.py`):** Glides in at the bottom-center on `Alt + Space`, displays live tool execution status (e.g., *Thinking...* -> *Running set volume...*), floating replies, a one-click mic button, and an instant **Stop (`■`)** kill-switch.
* **Zero-Freeze Multi-Threading (`tars_app.py`):** All LLM calls, tool executions, and voice loops run on background `QThread` workers so the UI stays locked at 60 FPS.

### 2. Multi-Provider Brain with Automatic Fallback
If a model hits a rate limit, timeout, or API error, TARS automatically falls back to the next provider without breaking your flow:

```text
NVIDIA Nemotron Stack (Ultra 550B -> Super VL 120B -> Lightning 30B)
        │
        ▼  (if rate-limited / timeout)
OpenRouter (Optional)
        │
        ▼
Groq Buckets (gpt-oss-120b -> qwen3.8-27b -> gpt-oss-20b)
        │
        ▼
Gemini 3.5 Flash-Lite (Emergency Backup Brain)
```

### 3. 31 Built-in PC, Browser & Web Tools
TARS doesn't just chat—it takes action across your PC:

| Category | What TARS Can Do |
| :--- | :--- |
| **System & Media** | Set exact volume/brightness, mute/unmute, play/pause/skip media, and launch Spotify Liked Songs in Brave. |
| **Apps & Windows** | Open or close apps, switch active windows, switch browser tabs, and wait for pages to load. |
| **Smart Chrome Routing** | Launch specific Chrome profiles (`TARS`, `Ranchoo`, etc.) with built-in guards so personal and assistant sessions never mix up. |
| **Screen Vision & UI Autopilot** | See what's on your screen, answer questions about it, click/double-click/right-click elements, scroll, type, press shortcuts, and execute multi-step UI goals autonomously. |
| **Messaging & Email** | Check unread WhatsApp messages, send WhatsApp Desktop messages, draft Gmail emails, and even run multi-turn conversations with web AIs. |
| **Local Memory & Time** | Remember facts permanently, manage pending reminders, and run live countdown timers stored locally in SQLite (`tars_memory.db`). |

### 4. Built-in Safety & Persona Architecture
* **Modular Prompting:** Personality, rules, and PC environment live cleanly in `SOUL.md`, `AGENTS.md`, and `PC_ENV.md`—reloaded live on every command.
* **Hard Safety Guards:** Prevents accidental closing of protected windows (like VS Code or Terminal) when an app isn't explicitly named, and enforces strict Chrome profile routing.

---

## Controls & Shortcuts

| Action | Trigger |
| :--- | :--- |
| **Summon / Hide Command Island** | `Alt + Space` (works globally across Windows) |
| **Toggle Island** | Left-click the Corner Orb |
| **Voice Command** | Click the `🎙` button inside the pill |
| **Abort Running Task** | Click the `■` Stop button |
| **Quit TARS** | Right-click the Corner Orb -> Exit |

---

## Project Structure

```text
TARS/
├── tars_app.py        # Main desktop launcher (wires UI, threads, voice & brain)
├── tars.py            # Core multi-provider LLM brain, tool router & CLI mode
├── tars_island.py     # Bottom-center Dynamic Island command capsule (PySide6)
├── hud_orb.py         # Floating corner status orb with audio reactivity
├── pc_tools.py        # 31 Windows, browser, WhatsApp, vision & UI automation tools
├── ui_engine.py       # Screen vision & UI interaction helpers
├── voice.py           # Mic calibration, speech-to-text & TTS voice engine
├── memory.py          # SQLite persistence for memories, reminders & timers
├── SOUL.md            # TARS personality & tone guidelines
├── AGENTS.md          # Tool-usage rules & decision logic
├── PC_ENV.md          # Local PC environment & profile mapping
└── .gitignore         # Keeps .env and tars_memory.db private
```

---

## Getting Started

### 1. Clone the repository
```powershell
git clone [https://github.com/NotRachittt/Tars.git](https://github.com/NotRachittt/Tars.git)
cd Tars
```

### 2. Install dependencies
```powershell
pip install PySide6 python-dotenv openai groq google-genai
```
*(Install any additional audio/automation packages used by `voice.py` and `pc_tools.py`, such as `pyautogui`, `SpeechRecognition`, etc.)*

### 3. Configure environment variables
Create a `.env` file in the root folder (this file is git-ignored so your keys stay private):

```env
NVIDIA_API_KEY=your_nvidia_api_key
GROQ_API_KEY=your_groq_api_key
GEMINI_API_KEY=your_gemini_api_key
OPENROUTER_API_KEY=optional_openrouter_key
```

### 4. Run TARS

**Desktop HUD Mode (Recommended):**
```powershell
python tars_app.py
```

**Classic Terminal Mode (Voice / Text CLI):**
```powershell
python tars.py
```

---

## Roadmap
- [x] Core multi-LLM brain with automatic fallback chain
- [x] 31 PC, browser, WhatsApp & screen-vision tools
- [x] Cozy Dynamic Island HUD + Floating Corner Orb (`PySide6`)
- [x] Async threaded engine wiring with live tool telemetry
- [ ] Hands-free background wake-word (`Hey TARS`) for Desktop HUD
- [ ] Silent `.pyw` launcher & Windows auto-startup support
- [ ] Live screenshot preview & expanded history drawer

---

<div align="center">
Built with Python & PySide6 by <a href="https://github.com/NotRachittt">NotRachittt</a>
</div>
