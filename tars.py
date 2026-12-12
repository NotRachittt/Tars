import json
import os
import re
import sys
from dotenv import load_dotenv
from groq import Groq
from openai import OpenAI
from google import genai
from google.genai import types
from memory import (
    save_memory,
    get_memories,
    add_reminder,
    get_reminders,
    complete_reminder,
    set_timer,
    check_timers,
)
from pc_tools import (
    get_live_context,
    get_active_window_title,
    open_chrome_profile,
    play_spotify_liked,
    check_whatsapp_unread,
    switch_to_window,
    switch_browser_tab,
    media_control,
    set_brightness,
    set_volume,
    mute_volume,
    wait_seconds,
    open_app,
    close_app,
    open_website,
    see_screen,
    scroll_screen,
    send_whatsapp_message,
    whatsapp_auto_roast_loop,
    click_on_screen,
    click_and_read,
    autonomous_ui_agent,
    converse_with_web_ai,
    type_text,
    press_key,
    draft_gmail,
)
from voice import speak, listen, calibrate_mic

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROMPT_FILES = ["SOUL.md", "AGENTS.md", "PC_ENV.md"]

load_dotenv()
groq_client = Groq()
gemini_client = genai.Client()

# Multi-Provider Brain Chain: NVIDIA Stack -> OpenRouter (optional) -> Groq Buckets -> Gemini Backup
BRAIN_CHAIN = []

nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
if nvidia_key:
    nvidia_client = OpenAI(
        base_url="https://integrate.api.nvidia.com/v1",
        api_key=nvidia_key,
        timeout=25.0,
    )
    default_nv_models = (
        "nvidia/nemotron-3-ultra-550b-a55b,"
        "nvidia/nemotron-3.5-super-vl-120b-a12b,"
        "nvidia/nemotron-3.5-lightning-30b-a3b"
    )
    raw_nv_models = os.getenv("NVIDIA_MODELS", "").strip() or os.getenv("NVIDIA_MODEL", "").strip() or default_nv_models
    for nv_model in [m.strip() for m in raw_nv_models.split(",") if m.strip()]:
        BRAIN_CHAIN.append(("nvidia", nv_model, nvidia_client))

openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
if openrouter_key:
    openrouter_client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=openrouter_key,
        timeout=25.0,
    )
    BRAIN_CHAIN.append((
        "openrouter",
        os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free").strip(),
        openrouter_client,
    ))

for groq_model in [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]:
    BRAIN_CHAIN.append(("groq", groq_model, groq_client))


def _read_prompt_file(filename: str) -> str:
    """Root folder se modular markdown instruction file padhta hai."""
    path = os.path.join(BASE_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""
    except Exception as e:
        print(f"[Prompt Warning]: {filename} read error: {e}")
        return ""


def build_system_prompt() -> str:
    """Har command par live SOUL.md, AGENTS.md, PC_ENV.md + fresh memories/reminders combine karta hai."""
    sections = []
    for fname in PROMPT_FILES:
        content = _read_prompt_file(fname)
        if content:
            sections.append(content)

    if not sections:
        sections.append(
            "Tumhara naam TARS hai. User ko 'Boss' bolo aur sirf Roman Hinglish mein 1-2 crisp lines mein reply do."
        )

    saved_memories = get_memories()
    saved_reminders = get_reminders()

    sections.append(f"[TUMHARI SAVED MEMORIES]:\n{saved_memories}")
    sections.append(f"[PENDING REMINDERS]:\n{saved_reminders}")

    return "\n\n---\n\n".join(sections)


TOOL_MAP = {
    "save_memory": save_memory,
    "get_memories": get_memories,
    "add_reminder": add_reminder,
    "get_reminders": get_reminders,
    "complete_reminder": complete_reminder,
    "set_timer": set_timer,
    "check_timers": check_timers,
    "open_chrome_profile": open_chrome_profile,
    "play_spotify_liked": play_spotify_liked,
    "check_whatsapp_unread": check_whatsapp_unread,
    "whatsapp_auto_roast_loop": whatsapp_auto_roast_loop,
    "switch_to_window": switch_to_window,
    "switch_browser_tab": switch_browser_tab,
    "media_control": media_control,
    "set_brightness": set_brightness,
    "set_volume": set_volume,
    "mute_volume": mute_volume,
    "wait_seconds": wait_seconds,
    "open_app": open_app,
    "close_app": close_app,
    "open_website": open_website,
    "see_screen": see_screen,
    "scroll_screen": scroll_screen,
    "send_whatsapp_message": send_whatsapp_message,
    "click_on_screen": click_on_screen,
    "click_and_read": click_and_read,
    "converse_with_web_ai": converse_with_web_ai,
    "ui_autopilot": autonomous_ui_agent,
    "autonomous_ui_agent": autonomous_ui_agent,
    "type_text": type_text,
    "press_key": press_key,
    "draft_gmail": draft_gmail,
}

# Saare 30 tools compact format mein
TOOLS = [
    {"type": "function", "function": {"name": "whatsapp_auto_roast_loop", "description": "WhatsApp par kisi contact ka chat continuously monitor karta hai aur har naye reply par funny Hinglish roast/troll bhejta hai loop mein.", "parameters": {"type": "object", "properties": {"contact_name": {"type": "string"}, "roast_style": {"type": "string"}, "max_replies": {"type": "integer"}, "timeout_minutes": {"type": "number"}, "start_first": {"type": "boolean"}}, "required": ["contact_name"]}}},
    {"type": "function", "function": {"name": "converse_with_web_ai", "description": "Khuli hui ChatGPT/web AI par Boss ke behalf par multi-turn baat karta hai: prompt bhejta hai, reply generate hone ka wait karta hai, follow-up sawaal poochta hai, aur poori research summary deta hai.", "parameters": {"type": "object", "properties": {"goal": {"type": "string"}, "max_turns": {"type": "integer"}}, "required": ["goal"]}}},
    {"type": "function", "function": {"name": "check_whatsapp_unread", "description": "WhatsApp open/focus karke Search bar ke niche 'Unread' filter click karta hai aur exact list deta hai ki koi unread msg hai ya kin-kin logo ke hain.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "play_spotify_liked", "description": "Brave check/launch karke Spotify Liked Songs kholta hai aur Play click karta hai.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "open_chrome_profile", "description": "Chrome ko direct specific profile ('TARS', 'Ranchoo', '1 Personal', 'Lewis') mein kholta hai.", "parameters": {"type": "object", "properties": {"profile_name": {"type": "string"}, "url": {"type": "string"}}, "required": ["profile_name"]}}},
    {"type": "function", "function": {"name": "ui_autopilot", "description": "Khuli hui app/website par multi-step task (search, click, filter, scroll) khud pura karta hai.", "parameters": {"type": "object", "properties": {"goal": {"type": "string"}, "max_steps": {"type": "integer"}}, "required": ["goal"]}}},
    {"type": "function", "function": {"name": "open_website", "description": "Website kholta hai (Spotify->brave, baaki sab->chrome; default profile='TARS', personal ke liye 'Ranchoo', sirf 'yahan/isme' bolne par 'active').", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "browser": {"type": "string"}, "profile": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "switch_to_window", "description": "Pehle se khuli window/app par switch karta hai.", "parameters": {"type": "object", "properties": {"window_name": {"type": "string"}}, "required": ["window_name"]}}},
    {"type": "function", "function": {"name": "switch_browser_tab", "description": "Browser mein pehle se khule tab par switch karta hai.", "parameters": {"type": "object", "properties": {"tab_name": {"type": "string"}, "browser": {"type": "string"}}, "required": ["tab_name"]}}},
    {"type": "function", "function": {"name": "media_control", "description": "Pehle se chal rahe media ko play/pause/stop/next/previous karta hai.", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["play", "pause", "stop", "next", "previous"]}}, "required": ["action"]}}},
    {"type": "function", "function": {"name": "see_screen", "description": "Current screen dekh kar sawal ka jawab deta hai.", "parameters": {"type": "object", "properties": {"question": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "scroll_screen", "description": "Screen ya WhatsApp list ko up/down scroll karta hai.", "parameters": {"type": "object", "properties": {"direction": {"type": "string", "enum": ["down", "up"]}, "clicks": {"type": "integer"}, "region": {"type": "string", "enum": ["center", "left", "right"]}}, "required": ["direction"]}}},
    {"type": "function", "function": {"name": "click_on_screen", "description": "Screen par target button/icon par smooth left, right, ya double click karta hai.", "parameters": {"type": "object", "properties": {"target_description": {"type": "string"}, "verify": {"type": "boolean"}, "button": {"type": "string", "enum": ["left", "right", "double"]}}, "required": ["target_description"]}}},
    {"type": "function", "function": {"name": "click_and_read", "description": "Target par click karke khula hua message/content turant padhta hai.", "parameters": {"type": "object", "properties": {"target_description": {"type": "string"}, "question": {"type": "string"}}, "required": ["target_description"]}}},
    {"type": "function", "function": {"name": "type_text", "description": "Current focus par text type karta hai.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}, "press_enter": {"type": "boolean"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "press_key", "description": "Single key ya shortcut dabata hai (jaise 'enter', 'esc', 'win+a').", "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}}},
    {"type": "function", "function": {"name": "open_app", "description": "Installed app open ya switch karta hai.", "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}}, "required": ["app_name"]}}},
    {"type": "function", "function": {"name": "close_app", "description": "App/browser band karta hai. Specific Chrome profile band karne ke liye profile='TARS'/'Ranchoo'/'1 Personal'/'Lewis' pass karo (saare Chrome band karne ke liye profile='all').", "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}, "profile": {"type": "string"}}, "required": ["app_name"]}}},
    {"type": "function", "function": {"name": "set_brightness", "description": "Screen brightness 0-100 set karta hai.", "parameters": {"type": "object", "properties": {"level": {"type": "integer"}}, "required": ["level"]}}},
    {"type": "function", "function": {"name": "set_volume", "description": "PC volume 0-100 set karta hai.", "parameters": {"type": "object", "properties": {"level": {"type": "integer"}}, "required": ["level"]}}},
    {"type": "function", "function": {"name": "mute_volume", "description": "PC volume mute/unmute toggle karta hai.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "wait_seconds", "description": "Page/app load hone ke liye kuch seconds wait karta hai.", "parameters": {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]}}},
    {"type": "function", "function": {"name": "send_whatsapp_message", "description": "WhatsApp Desktop par contact ko message bhejta hai.", "parameters": {"type": "object", "properties": {"contact_name": {"type": "string"}, "message": {"type": "string"}}, "required": ["contact_name", "message"]}}},
    {"type": "function", "function": {"name": "draft_gmail", "description": "Chrome mein Gmail compose draft kholta hai (default Ranchoo profile).", "parameters": {"type": "object", "properties": {"to_email": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}, "profile": {"type": "string"}}, "required": ["to_email", "subject", "body"]}}},
    {"type": "function", "function": {"name": "save_memory", "description": "Info/rule permanently database mein save karta hai.", "parameters": {"type": "object", "properties": {"category": {"type": "string"}, "content": {"type": "string"}}, "required": ["category", "content"]}}},
    {"type": "function", "function": {"name": "get_memories", "description": "Saved memories padhta hai.", "parameters": {"type": "object", "properties": {"category": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "add_reminder", "description": "Date/time reminder save karta hai.", "parameters": {"type": "object", "properties": {"task": {"type": "string"}, "due_info": {"type": "string"}}, "required": ["task", "due_info"]}}},
    {"type": "function", "function": {"name": "get_reminders", "description": "Saare pending reminders dikhata hai.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "complete_reminder", "description": "Reminder ko ID se done mark karta hai.", "parameters": {"type": "object", "properties": {"reminder_id": {"type": "integer"}}, "required": ["reminder_id"]}}},
    {"type": "function", "function": {"name": "set_timer", "description": "Live countdown timer lagata hai (minutes mein).", "parameters": {"type": "object", "properties": {"task": {"type": "string"}, "minutes": {"type": "number"}}, "required": ["task", "minutes"]}}},
    {"type": "function", "function": {"name": "check_timers", "description": "Active timers ka remaining time batata hai.", "parameters": {"type": "object", "properties": {}}}},
]


def _strip_thinking(text: str) -> str:
    """Reasoning models (Nemotron/Qwen) ke <think>...</think> blocks hata kar sirf final reply nikalta hai."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def _check_close_app_guard(app_name: str, user_text: str) -> str:
    """Hard Guard: Bina explicit app naam ke 'isko band kar' bolne par background app (Chrome etc.) ko kill hone se rokta hai."""
    target = (app_name or "").lower().strip()
    u_text = (user_text or "").lower()

    aliases = {
        "chrome": ["chrome", "google chrome", "browser", "क्रोम"],
        "google chrome": ["chrome", "google chrome", "browser", "क्रोम"],
        "brave": ["brave", "browser", "ब्रेव"],
        "edge": ["edge", "msedge", "browser"],
        "notepad": ["notepad", "नोटपैड"],
        "whatsapp": ["whatsapp", "wa", "व्हाट्सएप"],
        "spotify": ["spotify", "स्पॉटिफाई"],
        "calculator": ["calculator", "calc"],
        "calc": ["calculator", "calc"],
        "paint": ["paint", "mspaint"],
        "discord": ["discord"],
        "vlc": ["vlc"],
    }
    accepted_names = aliases.get(target, [target])
    explicitly_named = any(name and name in u_text for name in accepted_names)

    if not explicitly_named:
        active_win = get_active_window_title().lower()
        protected_sub = ["visual studio", "vs code", "vscode", "powershell", "terminal", "python", "cmd"]
        if any(p in active_win for p in protected_sub):
            print(f"[TARS Hard Guard]: '{app_name}' close blocked (Active Window protected hai aur naam nahi liya)!")
            return (
                f"HARD GUARD BLOCK: Boss ne '{app_name}' ka naam nahi liya aur Active Window abhi protected hai "
                f"('{get_active_window_title()}'). Koi app band nahi kiya gaya. Boss se poocho kaunsa specific app band karna hai."
            )
    return ""


def _enforce_profile_routing(fn_name: str, fn_args: dict, user_text: str) -> dict:
    """Hard Guard: Fallback model ki profile confusion ('Apni ID' vs 'Meri ID' ya fake 'active') ko rokta hai."""
    args = dict(fn_args or {})
    u_text = (user_text or "").lower()

    tars_cues = [
        "apni id", "apni profile", "teri id", "teri profile",
        "tars id", "tars profile", "tars par", "tars mein",
        "apne wale", "tere wale", "अपनी आईडी", "तेरी आईडी",
    ]
    personal_cues = [
        "meri id", "meri profile", "personal id", "personal profile",
        "ranchoo", "rancho", "mere wale", "मेरी आईडी", "पर्सनल",
    ]
    active_cues = [
        "yahan", "yaha", "is mein", "isme", "isi mein", "isime",
        "active window", "active tab", "current window", "current tab",
        "यहाँ", "इसमें",
    ]

    forced_profile = None
    if any(c in u_text for c in tars_cues):
        forced_profile = "TARS"
    elif any(c in u_text for c in personal_cues):
        forced_profile = "Ranchoo"
    elif any(c in u_text for c in active_cues):
        forced_profile = "active"
    else:
        current_prof = str(args.get("profile") or args.get("profile_name") or "").lower().strip()
        if current_prof in ["", "active"]:
            forced_profile = "TARS"

    if forced_profile:
        if fn_name == "open_chrome_profile":
            args["profile_name"] = forced_profile if forced_profile != "active" else "TARS"
        else:
            args["profile"] = forced_profile
        print(f"[TARS Profile Guard]: '{user_text}' -> Profile locked to '{forced_profile}'")

    return args


def _call_brain_with_fallback(chat_messages: list):
    """NVIDIA stack -> OpenRouter -> Groq models try karta hai; limit/error/timeout par auto-switch karta hai."""
    last_err = None
    fallback_triggers = [
        "429", "rate_limit", "rate limit", "404", "400", "401", "402", "403", "422",
        "500", "502", "503", "504", "tool_use_failed", "timeout", "timed out",
        "overloaded", "unavailable", "quota", "credit",
    ]

    for provider, model_name, api_client in BRAIN_CHAIN:
        try:
            kwargs = {
                "model": model_name,
                "messages": chat_messages,
                "tools": TOOLS,
                "tool_choice": "auto",
                "temperature": 0.3,
            }
            if provider == "groq" and "gpt-oss" in model_name:
                kwargs["reasoning_effort"] = "low"
            elif provider == "nvidia":
                kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
            elif provider == "openrouter":
                kwargs["extra_headers"] = {"X-Title": "TARS Desktop Assistant"}

            try:
                response = api_client.chat.completions.create(**kwargs)
            except Exception as inner_e:
                if provider == "nvidia" and "extra_body" in kwargs and any(c in str(inner_e) for c in ["400", "422"]):
                    kwargs.pop("extra_body", None)
                    response = api_client.chat.completions.create(**kwargs)
                else:
                    raise inner_e

            return response.choices[0].message, f"{provider}:{model_name}"
        except Exception as e:
            err_str = str(e)
            last_err = e
            if any(k in err_str.lower() for k in fallback_triggers):
                print(f"[TARS Brain Fallback]: {provider}:{model_name} skip ({err_str[:70]}...) -> agle model par switch!")
                continue
            raise e
    raise last_err


def _gemini_emergency_fallback(enriched_prompt: str, live_system_prompt: str) -> str:
    """Agar saare primary models fail/full hon toh Gemini backup brain se kaam chalata hai."""
    print("[TARS Brain Fallback]: Saare primary buckets full/failed -> Gemini backup brain active!")
    unique_tools = list(dict.fromkeys(TOOL_MAP.values()))
    res = gemini_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=enriched_prompt,
        config=types.GenerateContentConfig(
            system_instruction=live_system_prompt,
            tools=unique_tools,
            temperature=0.3,
        ),
    )
    return res.text or "Kaam ho gaya Boss."


messages = [{"role": "system", "content": build_system_prompt()}]


def process_command(user_input: str, voice_mode: bool = False, status_cb=None, stop_event=None) -> str:
    """User ke text ya voice command ko live prompts + brain + tools se execute karke reply return karta hai."""
    global messages
    live_system_prompt = build_system_prompt()
    messages[0]["content"] = live_system_prompt

    live_ctx = get_live_context()
    enriched_input = f"[LIVE CONTEXT: {live_ctx}]\nBoss: {user_input}"
    messages.append({"role": "user", "content": enriched_input})

    reply_text = ""
    last_used_brain = ""
    try:
        for _ in range(25):
            if stop_event and stop_event.is_set():
                return "Task rok diya Boss."

            if status_cb:
                status_cb("Thinking...")

            msg, used_model = _call_brain_with_fallback(messages)
            if used_model != last_used_brain:
                print(f"[TARS Brain]: {used_model}")
                last_used_brain = used_model

            clean_content = _strip_thinking(msg.content or "")
            assistant_msg = {"role": "assistant", "content": clean_content}
            if msg.tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ]
            messages.append(assistant_msg)

            if not msg.tool_calls:
                reply_text = clean_content
                break

            for tc in msg.tool_calls:
                if stop_event and stop_event.is_set():
                    return "Task rok diya Boss."

                fn_name = tc.function.name
                if status_cb:
                    pretty_name = fn_name.replace("_", " ")
                    status_cb(f"Running {pretty_name}...")

                try:
                    fn_args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    fn_args = {}

                fn = TOOL_MAP.get(fn_name)
                if fn:
                    try:
                        if fn_name == "close_app":
                            guard_msg = _check_close_app_guard(fn_args.get("app_name", ""), user_input)
                            if guard_msg:
                                result = guard_msg
                            else:
                                args_with_hint = dict(fn_args)
                                args_with_hint.setdefault("profile_hint", user_input)
                                result = str(fn(**args_with_hint))
                        elif fn_name in ["open_website", "open_chrome_profile", "draft_gmail"]:
                            safe_args = _enforce_profile_routing(fn_name, fn_args, user_input)
                            result = str(fn(**safe_args))
                        else:
                            result = str(fn(**fn_args))
                    except Exception as e:
                        result = f"Tool error in {fn_name}: {e}"
                else:
                    result = f"Unknown tool: {fn_name}"

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result[:1400],
                })

    except Exception as e:
        err_lower = str(e).lower()
        if any(k in err_lower for k in ["429", "rate_limit", "400", "404", "422", "timeout", "tool_use_failed"]):
            try:
                if status_cb:
                    status_cb("Switching to Gemini backup...")
                reply_text = _strip_thinking(_gemini_emergency_fallback(enriched_input, live_system_prompt))
                messages.append({"role": "assistant", "content": reply_text})
            except Exception as ge:
                print(f"\n[Error]: {ge}\n")
                reply_text = f"Error aaya Boss: {ge}"
        else:
            print(f"\n[Error]: {e}\n")
            reply_text = f"Error aaya Boss: {e}"

    if reply_text:
        print(f"\nTARS: {reply_text}\n")
        if voice_mode:
            speak(reply_text)

    if len(messages) > 12:
        tail = messages[-10:]
        while tail and tail[0].get("role") != "user":
            tail.pop(0)
        messages = [messages[0]] + tail

    return reply_text


def _is_wake_phrase(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in ["tars", "tarz", "taars", "टार्स"])


def _strip_wake_greeting(text: str) -> str:
    """Agar sirf 'Hey TARS' bola ho toh empty string, warna aage ka command nikalta hai."""
    cleaned = re.sub(
        r"\b(hey|hi|hello|ok|okay|yo|oye|suno|हे|हेलो|सुनो)?\s*(tars|tarz|taars|टार्स)\b[,.!?।]*",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned


if __name__ == "__main__":
    loaded_prompts = [f for f in PROMPT_FILES if _read_prompt_file(f)]
    active_chain_str = " -> ".join(f"{p}:{m}" for p, m, _ in BRAIN_CHAIN)
    print("=========================================")
    print("  TARS v2.4 Online! (Autonomous PA Multi-Turn Engine)")
    print(f"  Prompts: {', '.join(loaded_prompts) if loaded_prompts else 'DEFAULT FALLBACK'}")
    print(f"  Chain: {active_chain_str} -> gemini")
    print("=========================================")
    mode_choice = input("Mode choose karo -> [1] Voice Mode (Default)  [2] Text Mode: ").strip()
    VOICE_MODE = mode_choice != "2"

    if VOICE_MODE:
        calibrate_mic()
        print("\n[Voice Commands]: 'Bye TARS' = Standby | 'TARS' = Wake Up | 'Shutdown TARS' / Ctrl+C = Exit\n")
        greeting = "TARS online hai Boss. Bataiye, kya kaam shuru karein?"
        print(f"TARS: {greeting}\n")
        speak(greeting)

        standby = False
        try:
            while True:
                heard = listen(standby=standby)
                if not heard:
                    continue

                print(f"You: {heard}")
                low = heard.lower()

                if any(k in low for k in ["shutdown tars", "shut down tars", "exit tars", "quit tars", "शटडाउन"]):
                    bye_msg = "Shutting down Boss. Milte hain."
                    print(f"\nTARS: {bye_msg}\n")
                    speak(bye_msg)
                    break

                if standby:
                    if _is_wake_phrase(low):
                        standby = False
                        rem_cmd = _strip_wake_greeting(heard)
                        if len(rem_cmd) >= 3:
                            process_command(rem_cmd, voice_mode=True)
                        else:
                            wake_msg = "Ji Boss, sun raha hoon. Bataiye?"
                            print(f"\nTARS: {wake_msg}\n")
                            speak(wake_msg)
                    continue

                if any(k in low for k in ["bye tars", "goodbye tars", "standby mode", "so ja tars", "बाय टार्स"]):
                    standby = True
                    sleep_msg = "Thik hai Boss, standby mode mein ja raha hoon. Jab zaroorat ho bas TARS bol dena."
                    print(f"\nTARS: {sleep_msg}\n")
                    speak(sleep_msg)
                    continue

                process_command(heard, voice_mode=True)

        except KeyboardInterrupt:
            print("\nTARS: Offline ja raha hoon Boss.")
    else:
        print("\n[Text Mode Active]: Band karne ke liye 'bye tars' likho.\n")
        while True:
            user_input = input("You: ").strip()
            if not user_input:
                continue
            if "bye tars" in user_input.lower():
                print("\nTARS: Thik hai Boss, standby mode mein ja raha hoon. Jab zaroorat ho bula lena!")
                break
            process_command(user_input, voice_mode=False)