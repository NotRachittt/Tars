TARS

TARS is my personal desktop AI assistant built for Windows 11. Instead of living inside a heavy browser tab or a bulky chat window, TARS sits quietly on the desktop as a small floating orb and a bottom-center command capsule (inspired by the Dynamic Island).

Hit Alt + Space from anywhere on your PC, type or speak what you need, and TARS handles it—whether that's adjusting volume, checking unread WhatsApp messages, drafting an email, controlling Spotify, or clicking through apps on the screen.

What It Can Do

Cozy Desktop UI (PySide6): A minimal corner orb (hud_orb.py) that shows what TARS is doing in real time, paired with a glassmorphic command pill (tars_island.py) that slides in when you need it and gets out of the way when you don't.

Multi-Model Brain with Auto-Fallback: Runs on a chained LLM setup starting with the NVIDIA Nemotron stack (nemotron-3-ultra-550b-a55b and fallbacks), with automatic switching to OpenRouter, Groq, and Gemini if a model hits a rate limit or times out.

31 Built-in PC & Web Tools:

System & Media: Set exact volume/brightness, mute, play/pause/skip media, and launch Spotify Liked Songs.

Apps & Browsers: Open or close apps, switch windows/tabs, and route websites to specific Chrome profiles.

Screen Vision & UI Autopilot: Look at the current screen to answer questions, click buttons, scroll, type, and complete multi-step UI tasks.

Messaging & Productivity: Check unread WhatsApp messages, send messages, draft Gmail emails, and even hold multi-turn conversations with web AIs.

Memory & Reminders: Saves personal notes, reminders, and live countdown timers locally in SQLite (tars_memory.db).

Voice & Text Support: Click the mic icon in the pill to speak commands and hear TARS reply, or type silently. You can also run TARS in classic terminal mode if you prefer.

Modular Personality: Behavior, rules, and PC environment details are stored in plain Markdown files (SOUL.md, AGENTS.md, PC_ENV.md) and loaded live on every command.

Project Structure

TARS/
├── tars_app.py       # Main desktop launcher (connects UI + Brain + Voice via QThreads)
├── tars.py           # Core brain chain, tool router, safety guards, and CLI mode
├── tars_island.py    # Bottom-center Dynamic Island command capsule
├── hud_orb.py        # Floating corner status orb
├── pc_tools.py       # All 31 desktop, browser, WhatsApp, media, and vision tools
├── ui_engine.py      # Screen automation and UI interaction helpers
├── voice.py          # Mic calibration, speech recognition, and TTS
├── memory.py         # Local SQLite database for memories, reminders, and timers
├── SOUL.md           # Assistant personality and tone
├── AGENTS.md         # Tool usage guidelines and rules
└── PC_ENV.md         # Local machine setup and app/profile context


Setup & Running Locally

1. Clone the repo

git clone https://github.com/NotRachittt/Tars.git
cd Tars


2. Install dependencies

Make sure you have Python 3.10+ installed, then install the required packages:

pip install PySide6 python-dotenv openai groq google-genai


(Depending on the tools/voice modules you use, you may also need your local audio and automation packages like pyautogui, pillow, etc.)

3. Add your API keys

Create a .env file in the root folder (this file is git-ignored so your keys stay private):

NVIDIA_API_KEY=your_nvidia_key_here
GROQ_API_KEY=your_groq_key_here
GEMINI_API_KEY=your_gemini_key_here
# Optional:
OPENROUTER_API_KEY=your_openrouter_key_here


4. Launch TARS

To start the full desktop experience (Corner Orb + Cozy Island):

python tars_app.py


If you want to run the classic terminal-only voice/text mode:

python tars.py


Quick Controls

Alt + Space — Summon or hide the TARS Island from anywhere on Windows.

Click Corner Orb — Toggle the Island open/closed.

Right-Click Corner Orb — Cleanly exit TARS.

Mic Button (🎙) — Speak a command; TARS executes it and replies in voice.

Esc — Tuck the Island away.

Privacy Note

Your .env (API keys) and tars_memory.db (saved memories and reminders) are kept strictly local and excluded via .gitignore.
