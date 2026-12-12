import sqlite3
from datetime import datetime

DB_PATH = "tars_memory.db"


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT,
            content TEXT,
            created_at TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task TEXT,
            due_info TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT
        )
    """)
    conn.commit()
    conn.close()


def save_memory(category: str, content: str) -> str:
    """User ki personal info, preferences, ya kisi project ka status permanently save karta hai.
    category examples: 'personal', 'project', 'note'
    """
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    c.execute(
        "INSERT INTO memories (category, content, created_at) VALUES (?, ?, ?)",
        (category.lower(), content, now),
    )
    conn.commit()
    conn.close()
    return f"Memory saved under '{category}': {content}"


def get_memories(category: str = "") -> str:
    """Saved memories ya project history wapas padhta hai. Agar category khali ho toh saari memories laata hai."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if category:
        c.execute(
            "SELECT category, content, created_at FROM memories WHERE category = ? ORDER BY id DESC LIMIT 20",
            (category.lower(),),
        )
    else:
        c.execute(
            "SELECT category, content, created_at FROM memories ORDER BY id DESC LIMIT 20"
        )
    rows = c.fetchall()
    conn.close()
    if not rows:
        return "Koi saved memory nahi mili."
    return "\n".join([f"[{r[0]} | {r[2]}] {r[1]}" for r in rows])


def add_reminder(task: str, due_info: str) -> str:
    """User ka koi bhi reminder ya deadline save karta hai. Jaise task='Rent bharna hai', due_info='10 tarikh'."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    c.execute(
        "INSERT INTO reminders (task, due_info, status, created_at) VALUES (?, ?, 'pending', ?)",
        (task, due_info, now),
    )
    conn.commit()
    conn.close()
    return f"Reminder set: '{task}' for '{due_info}'."


def get_reminders() -> str:
    """Saare pending reminders dikhata hai."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "SELECT id, task, due_info FROM reminders WHERE status = 'pending' ORDER BY id DESC"
    )
    rows = c.fetchall()
    conn.close()
    if not rows:
        return "Abhi koi pending reminder nahi hai."
    return "\n".join([f"ID {r[0]}: {r[1]} (Time/Date: {r[2]})" for r in rows])


def complete_reminder(reminder_id: int) -> str:
    """Kisi reminder ko ID ke through completed mark karta hai."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE reminders SET status = 'done' WHERE id = ?", (reminder_id,))
    conn.commit()
    conn.close()
    return f"Reminder ID {reminder_id} complete mark kar diya gaya hai."


init_db()

import threading
import time
import winsound

ACTIVE_TIMERS = []


def set_timer(task: str, minutes: float) -> str:
    """Kisi task ke liye live countdown timer lagata hai (jaise 5 min baad pani peena)."""
    seconds = int(minutes * 60)
    end_time = time.time() + seconds
    timer_entry = {"task": task, "end_time": end_time}
    ACTIVE_TIMERS.append(timer_entry)

    def _ring():
        if timer_entry in ACTIVE_TIMERS:
            ACTIVE_TIMERS.remove(timer_entry)
        winsound.Beep(1000, 700)
        print(f"\n\n⏰ [TARS REMINDER]: Boss! Time ho gaya — {task}\nYou: ", end="", flush=True)

    timer = threading.Timer(seconds, _ring)
    timer.daemon = True
    timer.start()
    return f"Live timer set: '{task}' ke liye {minutes} minute ({seconds} seconds)."


def check_timers() -> str:
    """Batata hai ki chal rahe timers mein exact kitne minutes aur seconds bache hain."""
    now = time.time()
    lines = []
    for t in list(ACTIVE_TIMERS):
        rem = int(t["end_time"] - now)
        if rem > 0:
            mins, secs = divmod(rem, 60)
            lines.append(f"{t['task']}: {mins} min {secs} sec baki hain")
        else:
            ACTIVE_TIMERS.remove(t)
    if not lines:
        return "Abhi koi active timer nahi chal raha."
    return "\n".join(lines)