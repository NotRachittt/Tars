import ctypes
import io
import json
import math
import os
import re
import subprocess
import time
from ctypes import wintypes
from urllib.parse import quote

import pyautogui
from PIL import Image, ImageDraw
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pycaw.pycaw import AudioUtilities

from ui_engine import (
    capture_som_screenshot,
    close_window_reliably,
    grab_raw_screenshot,
    image_to_jpeg_bytes,
    is_foreground_elevated,
    perform_mouse_action,
    screen_changed,
    smooth_move,
)

load_dotenv()
vision_client = genai.Client()

LAST_ACTIONS = []
CHROME_HWND_PROFILES = {}  # {hwnd: "tars" | "ranchoo" | "1 personal" | "lewis"}


def _log_action(desc: str):
    LAST_ACTIONS.append(desc)
    if len(LAST_ACTIONS) > 3:
        LAST_ACTIONS.pop(0)


def _grab_fast_screenshot():
    """DPI-locked screen capture karke (PIL Image, Gemini JPEG Part) return karta hai."""
    img = grab_raw_screenshot()
    jpeg_bytes = image_to_jpeg_bytes(img, max_width=1366, quality=82)
    img_part = types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
    return img, img_part


def _smooth_move(target_x: int, target_y: int, duration: float = None):
    smooth_move(target_x, target_y, duration=duration)


def _paste_text_cleanly(text: str):
    """Long text/prompts ko clipboard se clean paste karta hai taaki newlines ya symbols drop na hon."""
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
            input=text,
            text=True,
            check=True,
        )
        time.sleep(0.08)
        pyautogui.hotkey("ctrl", "v")
    except Exception:
        pyautogui.write(text, interval=0.01)


def _get_all_open_windows() -> list:
    """Windows par abhi khuli hui saari visible windows ki list [(hwnd, title), ...] laata hai."""
    windows = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, lParam):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value.strip()
                ignore = ["Program Manager", "Windows Input Experience"]
                if title and title not in ignore:
                    windows.append((hwnd, title))
        return True

    ctypes.windll.user32.EnumWindows(EnumWindowsProc(_callback), 0)
    return windows


def _focus_hwnd(hwnd) -> bool:
    """Kisi bhi window handle (hwnd) ko restore karke front/focus mein laata hai."""
    try:
        if ctypes.windll.user32.IsIconic(hwnd):
            ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        time.sleep(0.25)
        return True
    except Exception:
        return False


def get_active_window_title() -> str:
    """Abhi Windows par jo window/app focus mein hai uska title nikalta hai."""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buff = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
        return buff.value or "Desktop"
    except Exception:
        return "Unknown"


def get_live_context() -> str:
    """Har user message ke saath TARS ko current window, saari open windows, aur recent actions deta hai."""
    active_win = get_active_window_title()
    open_titles = [title for _, title in _get_all_open_windows()[:8]]
    open_str = ", ".join(open_titles) if open_titles else "None"
    recent = " -> ".join(LAST_ACTIONS) if LAST_ACTIONS else "None"
    return f"Active Window: '{active_win}' | Open Windows: [{open_str}] | Recent Actions: {recent}"


def _get_chrome_exe() -> str:
    """System par installed Chrome.exe ka exact path dhoondhta hai."""
    paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for p in paths:
        if os.path.exists(p):
            return p
    return ""


def _resolve_chrome_profile_dir(profile_name: str) -> str:
    """Chrome ke Local State JSON se profile display name ('TARS', 'Ranchoo', '1 Personal', 'Lewis') ka exact folder nikalta hai."""
    try:
        local_state = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Local State")
        if not os.path.exists(local_state):
            return ""
        with open(local_state, "r", encoding="utf-8") as f:
            data = json.load(f)
        info_cache = data.get("profile", {}).get("info_cache", {})
        target = profile_name.lower().strip()

        if target in ["personal", "meri", "meri profile", "main"]:
            target = "ranchoo"

        for folder, meta in info_cache.items():
            name = str(meta.get("name", "")).lower().strip()
            gaia = str(meta.get("gaia_name", "")).lower().strip()
            if target == name or target == gaia:
                return folder

        for folder, meta in info_cache.items():
            name = str(meta.get("name", "")).lower().strip()
            gaia = str(meta.get("gaia_name", "")).lower().strip()
            if target in name or target in gaia:
                return folder
    except Exception:
        pass
    return ""


def _normalize_chrome_profile(text: str) -> str:
    """Profile hint/naam ko standard key ('tars', 'ranchoo', '1 personal', 'lewis') mein normalize karta hai."""
    t = (text or "").lower().strip()
    if "1 personal" in t:
        return "1 personal"
    if any(k in t for k in ["tars", "teri", "apni", "research", "assistant"]):
        return "tars"
    if any(k in t for k in ["ranchoo", "rancho", "meri", "personal", "main"]):
        return "ranchoo"
    if "lewis" in t:
        return "lewis"
    return t


def _close_single_hwnd_only(hwnd) -> bool:
    """Sirf ek specific browser window ko polite WM_CLOSE se band karta hai (KABHI taskkill/PID kill nahi karta)."""
    try:
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        for _ in range(10):
            time.sleep(0.12)
            if not ctypes.windll.user32.IsWindow(hwnd) or not ctypes.windll.user32.IsWindowVisible(hwnd):
                CHROME_HWND_PROFILES.pop(hwnd, None)
                return True
    except Exception:
        pass
    return False


def _locate_element_hybrid(target_description: str, verify: bool = False):
    """
    Hybrid Precision Locator:
    1. Pehle Windows UI Tree + Set-of-Mark numbered badges [id] se exact coordinates nikalta hai.
    2. Agar element UI Tree mein na ho, toh DPI-locked Vision bounding box (+ optional crosshair verify) use karta hai.
    """
    screen_w, screen_h = pyautogui.size()
    raw_img, som_bytes, elements, catalog = capture_som_screenshot(max_elements=65)
    som_part = types.Part.from_bytes(data=som_bytes, mime_type="image/jpeg")

    prompt = (
        f"Screen resolution is {screen_w}x{screen_h}. Find the exact UI element: '{target_description}'.\n"
        f"Detected numbered UI elements (yellow badges on screenshot):\n{catalog}\n\n"
        "Return ONLY valid JSON (no markdown):\n"
        '{"element_id": <integer or null>, "box": [ymin, xmin, ymax, xmax] or null}\n'
        "RULES:\n"
        "- If the target matches one of the numbered badges [id] in the image/list, set element_id to that integer and box to null.\n"
        "- Otherwise (if not tagged with a badge), set element_id to null and provide tight box [ymin, xmin, ymax, xmax] on a 0-1000 scale.\n"
        "- If target is NOT visible anywhere on screen, set both element_id and box to null."
    )

    try:
        res = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[som_part, prompt],
        )
        raw = (res.text or "").strip()
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return None, None, raw_img, "NotFound"

        data = json.loads(match.group(0))
        el_id = data.get("element_id")
        if isinstance(el_id, int) and 1 <= el_id <= len(elements):
            el = elements[el_id - 1]
            return el["cx"], el["cy"], raw_img, f"UI-Tree[{el_id}]"

        box = data.get("box")
        if isinstance(box, list) and len(box) >= 4:
            ymin, xmin, ymax, xmax = map(int, box[:4])
            x = max(5, min(screen_w - 5, int(((xmin + xmax) / 2.0 / 1000.0) * screen_w)))
            y = max(5, min(screen_h - 5, int(((ymin + ymax) / 2.0 / 1000.0) * screen_h)))

            if verify:
                check_img = raw_img.copy()
                draw = ImageDraw.Draw(check_img)
                r = 16
                draw.ellipse((x - r, y - r, x + r, y + r), outline="red", width=4)
                draw.line((x - 24, y, x + 24, y), fill="red", width=3)
                draw.line((x, y - 24, x, y + 24), fill="red", width=3)
                check_part = types.Part.from_bytes(
                    data=image_to_jpeg_bytes(check_img, max_width=1366, quality=82),
                    mime_type="image/jpeg",
                )
                v_prompt = (
                    f"Look at the RED CROSSHAIR. Is its center on '{target_description}'? "
                    "If YES, reply ONLY: YES. "
                    "If NO, reply ONLY with corrected box [ymin, xmin, ymax, xmax] on 0-1000 scale."
                )
                v_res = vision_client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=[check_part, v_prompt],
                )
                v_ans = (v_res.text or "").strip()
                if not v_ans.upper().startswith("YES"):
                    nums = re.findall(r"\d+", v_ans)
                    if len(nums) >= 4:
                        ymin2, xmin2, ymax2, xmax2 = map(int, nums[:4])
                        x = max(5, min(screen_w - 5, int(((xmin2 + xmax2) / 2.0 / 1000.0) * screen_w)))
                        y = max(5, min(screen_h - 5, int(((ymin2 + ymax2) / 2.0 / 1000.0) * screen_h)))

            return x, y, raw_img, "Vision"
    except Exception as e:
        print(f"[TARS Locator Error]: {e}")

    return None, None, raw_img, "NotFound"


def open_chrome_profile(profile_name: str = "TARS", url: str = "") -> str:
    """Chrome ko specific profile mein kholta hai aur us window ka HWND track karta hai taaki close safe rahe."""
    try:
        chrome_exe = _get_chrome_exe()
        profile_dir = _resolve_chrome_profile_dir(profile_name)
        prof_key = _normalize_chrome_profile(profile_name)

        if url and not url.startswith("http"):
            url = "https://" + url

        before_hwnds = {
            h for h, t in _get_all_open_windows()
            if "google chrome" in t.lower() and "who's using" not in t.lower()
        }

        if chrome_exe and profile_dir:
            cmd = [chrome_exe, f"--profile-directory={profile_dir}"]
            if url:
                cmd.append(url)
            print(f"[TARS Action]: Chrome ({profile_name} -> {profile_dir}) open kar raha hoon -> {url or 'New Window'}")
            subprocess.Popen(cmd)
            time.sleep(2.4 if url else 1.5)

            after_chrome = [
                (h, t) for h, t in _get_all_open_windows()
                if "google chrome" in t.lower() and "who's using" not in t.lower()
            ]
            new_hwnds = [h for h, _ in after_chrome if h not in before_hwnds]
            if new_hwnds:
                for h in new_hwnds:
                    CHROME_HWND_PROFILES[h] = prof_key
            else:
                fg = ctypes.windll.user32.GetForegroundWindow()
                if any(h == fg for h, _ in after_chrome):
                    CHROME_HWND_PROFILES[fg] = prof_key

            _log_action(f"Opened Chrome profile '{profile_name}'")
            return f"Chrome '{profile_name}' profile mein khol diya hai Boss. Active Window ab: '{get_active_window_title()}'"

        if chrome_exe:
            subprocess.Popen([chrome_exe])
            time.sleep(1.5)
        x, y, _, _ = _locate_element_hybrid(f"{profile_name} profile card in Who's using Chrome", verify=False)
        if x and y:
            perform_mouse_action(x, y, "left")
            time.sleep(1.2)
            fg = ctypes.windll.user32.GetForegroundWindow()
            CHROME_HWND_PROFILES[fg] = prof_key
            if url:
                pyautogui.hotkey("ctrl", "l")
                time.sleep(0.2)
                pyautogui.write(url, interval=0.015)
                pyautogui.press("enter")
                time.sleep(2.0)
            _log_action(f"Selected Chrome profile '{profile_name}'")
            return f"Chrome '{profile_name}' profile select kar liya hai Boss."

        return f"Chrome '{profile_name}' profile open nahi ho paya."
    except Exception as e:
        return f"Chrome profile open error: {e}"


def play_spotify_liked() -> str:
    """Brave check/launch karke Spotify Liked Songs kholta hai aur Play click karta hai."""
    try:
        liked_url = "https://open.spotify.com/collection/tracks"
        brave_hwnd = None
        for hwnd, title in _get_all_open_windows():
            if "brave" in title.lower():
                brave_hwnd = hwnd
                break

        if brave_hwnd:
            print("[TARS Action]: Brave pehle se khula hai, switch karke Spotify tab check kar raha hoon...")
            _focus_hwnd(brave_hwnd)
            pyautogui.hotkey("ctrl", "shift", "a")
            time.sleep(0.35)
            pyautogui.write("Spotify", interval=0.015)
            time.sleep(0.35)
            pyautogui.press("enter")
            time.sleep(0.45)

            active_title = get_active_window_title().lower()
            if "liked songs" in active_title:
                print("[TARS Action]: Liked Songs tab pehle se khula hai!")
            elif "spotify" in active_title:
                print("[TARS Action]: Spotify tab mila, usi tab mein Liked Songs khol raha hoon...")
                pyautogui.hotkey("ctrl", "l")
                time.sleep(0.2)
                pyautogui.write(liked_url, interval=0.01)
                pyautogui.press("enter")
                time.sleep(2.8)
            else:
                print("[TARS Action]: Spotify tab nahi tha, Brave mein Liked Songs open kar raha hoon...")
                pyautogui.press("esc")
                time.sleep(0.15)
                pyautogui.hotkey("ctrl", "t")
                time.sleep(0.25)
                pyautogui.write(liked_url, interval=0.01)
                pyautogui.press("enter")
                time.sleep(3.2)
        else:
            print("[TARS Action]: Brave band tha, Brave mein Spotify Liked Songs launch kar raha hoon...")
            open_website(liked_url, browser="brave")
            time.sleep(1.8)

        print("[TARS Action]: Spotify Liked Songs ka green Play button dhoondh raha hoon...")
        x, y, _, src = _locate_element_hybrid(
            "large green circular Play button below Liked Songs header on Spotify",
            verify=True,
        )
        if x and y:
            perform_mouse_action(x, y, "left")
            time.sleep(0.3)
            _log_action("Played Spotify Liked Songs in Brave")
            return f"Brave mein Spotify Liked Songs open karke Play kar diya hai Boss ({x}, {y} via {src})."

        return "Brave mein Spotify Liked Songs khol diya hai, par green Play button screen par nahi dikha."
    except Exception as e:
        return f"Spotify Liked Songs play karne mein error aaya: {e}"


def check_whatsapp_unread() -> str:
    """WhatsApp open/focus karke load hone ka wait karta hai, 'Unread' filter click karta hai aur exact list deta hai."""
    try:
        wa_hwnd = None
        for hwnd, title in _get_all_open_windows():
            if "whatsapp" in title.lower():
                wa_hwnd = hwnd
                break

        if wa_hwnd:
            print("[TARS Action]: WhatsApp pehle se khula hai, focus kar raha hoon...")
            _focus_hwnd(wa_hwnd)
            time.sleep(0.4)
        else:
            print("[TARS Action]: WhatsApp open kar raha hoon (load hone ka wait kar raha hoon)...")
            os.startfile("whatsapp:")
            for _ in range(20):
                time.sleep(0.5)
                for hwnd, title in _get_all_open_windows():
                    if "whatsapp" in title.lower():
                        wa_hwnd = hwnd
                        break
                if wa_hwnd:
                    break
            if wa_hwnd:
                _focus_hwnd(wa_hwnd)
            time.sleep(2.5)

        screen_w, screen_h = pyautogui.size()
        filtered_img_part = None

        for attempt in range(2):
            _, img_part = _grab_fast_screenshot()
            check_prompt = (
                f"Screen resolution is {screen_w}x{screen_h}. Look at the WhatsApp Desktop left sidebar, "
                "right below the 'Search or start a new chat' bar where filter pills ('All', 'Unread', 'Favourites') appear. "
                "Return ONLY valid JSON (no markdown):\n"
                '{"loading": true/false, "already_selected": true/false, "box": [ymin, xmin, ymax, xmax]}\n'
                "- loading: true if WhatsApp is still on a loading/splash/sync screen and chat list is not visible yet.\n"
                "- already_selected: true ONLY if the 'Unread' pill currently has a green highlighted active background.\n"
                "- box: tight bounding box [ymin, xmin, ymax, xmax] on a 0-1000 scale for the 'Unread' pill button. If not visible, null."
            )
            res = vision_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[img_part, check_prompt],
            )
            raw = (res.text or "").strip()
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            loading = False
            already_selected = False
            box = None
            if match:
                data = json.loads(match.group(0))
                loading = bool(data.get("loading", False))
                already_selected = bool(data.get("already_selected", False))
                box = data.get("box")

            if loading and attempt == 0:
                print("[TARS Action]: WhatsApp abhi load ho raha hai, 3 sec aur wait kar raha hoon...")
                time.sleep(3.0)
                continue

            if already_selected:
                print("[TARS Action]: WhatsApp mein 'Unread' filter pehle se selected hai, list padh raha hoon...")
                filtered_img_part = img_part
                break

            if isinstance(box, list) and len(box) >= 4:
                ymin, xmin, ymax, xmax = map(int, box[:4])
                cx = max(5, min(screen_w - 5, int(((xmin + xmax) / 2.0 / 1000.0) * screen_w)))
                cy = max(5, min(screen_h - 5, int(((ymin + ymax) / 2.0 / 1000.0) * screen_h)))
                print(f"[TARS Action]: WhatsApp 'Unread' filter par click kar raha hoon ({cx}, {cy})...")
                perform_mouse_action(cx, cy, "left")
                time.sleep(0.6)
                _, filtered_img_part = _grab_fast_screenshot()
                break

            x, y, _, src = _locate_element_hybrid("Unread filter pill button below Search bar in WhatsApp", verify=False)
            if x and y:
                print(f"[TARS Action]: WhatsApp 'Unread' filter par click kar raha hoon ({x}, {y} via {src})...")
                perform_mouse_action(x, y, "left")
                time.sleep(0.6)
                _, filtered_img_part = _grab_fast_screenshot()
                break

            if attempt == 0:
                time.sleep(2.5)

        if not filtered_img_part:
            return "WhatsApp khula hai lekin 'Unread' filter button screen par nahi mila Boss."

        read_prompt = (
            "Tum TARS ho. WhatsApp Desktop par abhi 'Unread' filter active hai. "
            "Left sidebar ki chat list dhyan se padho:\n"
            "- Agar 'No unread chats' likha hai ya koi unread chat nahi dikh rahi, toh seedha likho: 'Koi bhi unread message nahi hai.'\n"
            "- Agar unread chats hain, toh har ek chat/group ka exact naam, kitne unread messages hain (badge count), aur jo preview text dikh raha hai woh sab clear Roman Hinglish mein batao. Ek bhi unread chat miss mat karna."
        )
        read_res = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[filtered_img_part, read_prompt],
        )
        _log_action("Checked WhatsApp unread chats via Unread filter")
        return read_res.text.strip()
    except Exception as e:
        return f"WhatsApp unread check karne mein error aaya: {e}"


def switch_to_window(window_name: str) -> str:
    """Agar koi app ya window PC mein pehle se khuli hai, toh naya kholne ke bajaye seedha us par switch karta hai."""
    target = window_name.lower().strip()
    for hwnd, title in _get_all_open_windows():
        if target in title.lower():
            print(f"[TARS Action]: Existing window par switch kar raha hoon -> {title}")
            _focus_hwnd(hwnd)
            _log_action(f"Switched to window '{title}'")
            return f"'{title}' pehle se khula tha, us par switch kar diya hai Boss."
    return f"'{window_name}' naam ki koi window abhi open nahi hai."


def switch_browser_tab(tab_name: str, browser: str = "chrome") -> str:
    """Chrome ya Brave mein pehle se khule kisi tab par seedha switch karta hai bina naya tab khole."""
    try:
        b = browser.lower().strip()
        browser_hwnd = None
        browser_title = ""
        for hwnd, title in _get_all_open_windows():
            if b in title.lower() and "who's using" not in title.lower():
                browser_hwnd = hwnd
                browser_title = title
                break

        if not browser_hwnd:
            return f"{browser} abhi khula nahi hai Boss."

        print(f"[TARS Action]: {browser_title} mein '{tab_name}' tab par switch kar raha hoon...")
        _focus_hwnd(browser_hwnd)
        pyautogui.hotkey("ctrl", "shift", "a")
        time.sleep(0.35)
        pyautogui.write(tab_name, interval=0.015)
        time.sleep(0.35)
        pyautogui.press("enter")
        time.sleep(0.3)

        _log_action(f"Switched to '{tab_name}' tab in {browser}")
        return f"{browser} mein '{tab_name}' tab par switch kar diya hai Boss. Active Window ab: '{get_active_window_title()}'"
    except Exception as e:
        return f"Tab switch karne mein error aaya: {e}"


def media_control(action: str) -> str:
    """SIRF tab use karo jab gaana/video pehle se chal raha ho aur use pause, stop, resume, next ya previous karna ho."""
    try:
        act = action.lower().strip()
        key_map = {
            "play": "playpause",
            "pause": "playpause",
            "stop": "playpause",
            "playpause": "playpause",
            "resume": "playpause",
            "next": "nexttrack",
            "skip": "nexttrack",
            "previous": "prevtrack",
            "prev": "prevtrack",
            "back": "prevtrack",
        }
        key = key_map.get(act, "playpause")
        print(f"[TARS Action]: Media control -> {act} ({key})")
        pyautogui.press(key)
        _log_action(f"Media {act}")
        return f"Media '{act}' kar diya hai Boss."
    except Exception as e:
        return f"Media control error: {e}"


def set_brightness(level: int) -> str:
    """Laptop ki screen brightness 0 se 100 ke beech exact set karta hai."""
    try:
        level = max(0, min(100, int(level)))
        print(f"[TARS Action]: Brightness {level}% set kar raha hoon...")
        cmd = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {level})"
        result = subprocess.run(["powershell", "-Command", cmd], capture_output=True, text=True)
        if result.returncode == 0:
            _log_action(f"Brightness set to {level}%")
            return f"Brightness exact {level}% set kar di hai Boss."
        return f"Brightness set nahi ho payi. Error: {result.stderr.strip()}"
    except Exception as e:
        return f"Brightness error: {e}"


def set_volume(level: int) -> str:
    """PC ka master volume exact 0 se 100 ke beech set karta hai."""
    try:
        level = max(0, min(100, int(level)))
        print(f"[TARS Action]: Volume exact {level}% set kar raha hoon...")
        devices = AudioUtilities.GetSpeakers()
        volume = devices.EndpointVolume
        volume.SetMasterVolumeLevelScalar(level / 100.0, None)
        _log_action(f"Volume set to {level}%")
        return f"Volume exact {level}% set kar diya hai Boss."
    except Exception as e:
        return f"Volume set karne mein error aaya: {e}"


def mute_volume() -> str:
    """PC ka volume mute ya unmute (toggle) karta hai."""
    try:
        print("[TARS Action]: Volume mute/unmute toggle kar raha hoon...")
        pyautogui.press("volumemute")
        _log_action("Volume mute/unmute toggled")
        return "Volume mute/unmute kar diya hai Boss."
    except Exception as e:
        return f"Mute karne mein error aaya: {e}"


def wait_seconds(seconds: float) -> str:
    """Agar koi app ya webpage load ho raha ho toh kuch seconds wait karta hai."""
    secs = min(float(seconds), 15.0)
    print(f"[TARS Action]: {secs} sec wait kar raha hoon...")
    time.sleep(secs)
    return f"{secs} seconds wait kar liya hai. Ab screen dubara check karo."


def open_app(app_name: str) -> str:
    """Pehle check karta hai ki app pehle se open hai ya nahi. Chrome band ho toh seedha 'TARS' profile mein kholta hai."""
    try:
        target = app_name.lower().strip()
        for hwnd, title in _get_all_open_windows():
            if target in title.lower() and "who's using" not in title.lower():
                print(f"[TARS Action]: '{app_name}' pehle se khula hai ({title}), switch kar raha hoon...")
                _focus_hwnd(hwnd)
                _log_action(f"Switched to already open '{app_name}'")
                return f"{app_name} pehle se khula tha, us par switch kar diya hai Boss. Active Window ab: '{get_active_window_title()}'"

        if target in ["chrome", "google chrome"]:
            return open_chrome_profile("TARS")

        print(f"[TARS Action]: Naya app open kar raha hoon -> {app_name}")
        pyautogui.press("win")
        time.sleep(0.35)
        pyautogui.write(app_name, interval=0.025)
        time.sleep(0.6)
        pyautogui.press("enter")
        time.sleep(1.5)
        _log_action(f"Opened app '{app_name}'")
        return f"{app_name} app open kar diya hai Boss. Active Window ab: '{get_active_window_title()}'"
    except Exception as e:
        return f"{app_name} open nahi ho paya. Error: {e}"


def _close_specific_chrome_profile(profile_hint: str) -> str:
    """Sirf target Chrome profile ki window ko WM_CLOSE se band karta hai—main/doosre Chrome ko kabhi touch nahi karta."""
    target_key = _normalize_chrome_profile(profile_hint)
    target_tokens = {
        "tars": ["TARS"],
        "ranchoo": ["RANCHO", "RANCHOO"],
        "1 personal": ["PERSONAL", "1 PERSONAL"],
        "lewis": ["LEWIS"],
    }.get(target_key, [target_key.upper()] if target_key else [])

    chrome_windows = [
        (hwnd, title)
        for hwnd, title in _get_all_open_windows()
        if "google chrome" in title.lower() and "who's using" not in title.lower()
    ]
    if not chrome_windows:
        return "Koi open Chrome window nahi mili Boss."

    tracked_matches = [
        (hwnd, title)
        for hwnd, title in chrome_windows
        if CHROME_HWND_PROFILES.get(hwnd) == target_key
    ]
    if tracked_matches:
        closed_titles = []
        for hwnd, title in tracked_matches:
            if _close_single_hwnd_only(hwnd):
                closed_titles.append(title)
        if closed_titles:
            _log_action(f"Closed tracked Chrome '{target_key}' window")
            return f"Sirf '{target_key.upper()}' profile wali Chrome window ({closed_titles[0]}) band kar di hai Boss, baaki Chrome windows safe hain."

    for hwnd, title in chrome_windows:
        known_prof = CHROME_HWND_PROFILES.get(hwnd)
        if known_prof and known_prof != target_key:
            continue
        _focus_hwnd(hwnd)
        time.sleep(0.25)
        _, img_part = _grab_fast_screenshot()
        prompt = (
            "Look at the top-right profile avatar/badge or active page on this focused Google Chrome window. "
            "Which profile is this? Reply with ONLY ONE word if visible: TARS, RANCHO, PERSONAL, LEWIS, or UNKNOWN."
        )
        res = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[img_part, prompt],
        )
        detected = (res.text or "").strip().upper()
        if any(tok in detected for tok in target_tokens):
            if _close_single_hwnd_only(hwnd):
                _log_action(f"Closed Chrome profile '{target_key}' window")
                return f"Sirf '{target_key.upper()}' wali Chrome window band kar di hai Boss, baaki profiles safe hain."

    return (
        f"'{profile_hint}' wali specific Chrome window pakki identify nahi ho payi—safety ke liye "
        "koi Chrome window band nahi ki hai Boss."
    )


def close_app(app_name: str, profile: str = "", profile_hint: str = "") -> str:
    """App/browser ko safely band karta hai. Chrome par kabhi blind taskkill nahi chalata taaki baaki profiles safe rahein."""
    try:
        app = (app_name or "").lower().strip()
        protected_exact = {"code", "code.exe", "cmd", "cmd.exe", "wt", "wt.exe"}
        protected_sub = ["visual studio", "vs code", "vscode", "python", "powershell", "terminal"]
        if app in protected_exact or any(p in app for p in protected_sub):
            print(f"[TARS Safety Block]: '{app_name}' ko close karne se rok diya!")
            return f"SAFETY BLOCK: '{app_name}' protected app hai, isko auto-close nahi kar sakte Boss."

        if app in ["chrome", "google chrome"]:
            prof_clean = (profile or "").strip()
            hint_l = (profile_hint or "").lower()

            want_all = prof_clean.lower() == "all" or any(
                k in hint_l for k in ["saare chrome", "sare chrome", "all chrome", "sab chrome", "poora chrome", "pura chrome"]
            )
            chrome_windows = [
                (hwnd, title)
                for hwnd, title in _get_all_open_windows()
                if "google chrome" in title.lower() and "who's using" not in title.lower()
            ]
            if not chrome_windows:
                return "Koi Chrome window abhi khuli nahi hai Boss."

            if want_all:
                closed_cnt = sum(1 for h, _ in chrome_windows if _close_single_hwnd_only(h))
                _log_action(f"Closed all {closed_cnt} Chrome windows")
                return f"Saari {closed_cnt} Chrome windows cleanly band kar di hain Boss."

            profile_cues = ["tars", "teri", "apni", "ranchoo", "rancho", "meri", "personal", "lewis", "profile"]
            if prof_clean or any(k in hint_l for k in profile_cues):
                return _close_specific_chrome_profile(prof_clean or profile_hint)

            if len(chrome_windows) == 1:
                hwnd, title = chrome_windows[0]
                if _close_single_hwnd_only(hwnd):
                    _log_action(f"Closed single Chrome window '{title}'")
                    return f"Chrome window ('{title}') band kar di hai Boss."
                return "Chrome window band nahi ho payi Boss."

            fg = ctypes.windll.user32.GetForegroundWindow()
            for hwnd, title in chrome_windows:
                if hwnd == fg:
                    if _close_single_hwnd_only(hwnd):
                        _log_action(f"Closed active Chrome window '{title}'")
                        return f"Sirf active Chrome window ('{title}') band kar di hai Boss, baaki Chrome windows safe hain."

            return (
                f"Abhi {len(chrome_windows)} alag Chrome windows khuli hain Boss. "
                "Safety ke liye sab band nahi karunga—batao 'TARS' wala band karun ya 'Ranchoo' wala?"
            )

        process_map = {
            "brave": ["brave.exe"],
            "edge": ["msedge.exe"],
            "opera": ["opera.exe"],
            "opera gx": ["opera.exe"],
            "whatsapp": ["WhatsApp.exe", "WhatsApp.Root.exe"],
            "spotify": ["Spotify.exe"],
            "notepad": ["notepad.exe"],
            "calculator": ["CalculatorApp.exe"],
            "calc": ["CalculatorApp.exe"],
            "paint": ["mspaint.exe"],
            "phone link": ["PhoneExperienceHost.exe"],
            "phonelink": ["PhoneExperienceHost.exe"],
            "discord": ["Discord.exe"],
            "vlc": ["vlc.exe"],
        }

        print(f"[TARS Action]: '{app_name}' ko reliably band kar raha hoon...")

        matched_windows = [
            (hwnd, title)
            for hwnd, title in _get_all_open_windows()
            if app in title.lower()
            and not any(p in title.lower() for p in protected_sub)
        ]
        closed_any = False
        for hwnd, title in matched_windows:
            if close_window_reliably(hwnd, title):
                closed_any = True

        exe_list = process_map.get(app, [f"{app}.exe"])
        for exe_name in exe_list:
            res = subprocess.run(["taskkill", "/F", "/T", "/IM", exe_name], capture_output=True, text=True)
            if res.returncode == 0:
                closed_any = True

        time.sleep(0.35)

        still_open = [
            title
            for _, title in _get_all_open_windows()
            if app in title.lower()
            and not any(p in title.lower() for p in protected_sub)
        ]
        if still_open:
            return (
                f"'{app_name}' abhi bhi open dikh raha hai ({still_open[0]}). "
                "Shayad Administrator permission chahiye ya app ne close block kiya hai—main jhooth nahi bolunga Boss."
            )

        if closed_any or matched_windows:
            _log_action(f"Closed app '{app_name}' (verified)")
            return f"{app_name} band kar diya hai Boss (verified)."

        return f"{app_name} abhi khula hua nahi mila Boss."
    except Exception as e:
        return f"{app_name} band karne mein error aaya: {e}"


def open_website(url: str, browser: str = "chrome", profile: str = "TARS") -> str:
    """Spotify -> Brave, baaki saari websites -> Chrome (profile='TARS'/'Ranchoo'/'active')."""
    if not url.startswith("http"):
        url = "https://" + url

    if "spotify.com" in url.lower():
        print(f"[TARS Action]: Brave mein Spotify open kar raha hoon -> {url}")
        brave_paths = [
            r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        ]
        for path in brave_paths:
            if os.path.exists(path):
                subprocess.Popen([path, url])
                time.sleep(2.5)
                _log_action(f"Opened '{url}' in Brave")
                return f"Brave mein {url} khol diya hai Boss. Active Window ab: '{get_active_window_title()}'"
        subprocess.Popen(f'start brave "{url}"', shell=True)
        time.sleep(2.5)
        return f"Brave mein {url} khol diya hai Boss."

    prof = (profile or "TARS").strip()
    if prof.lower() == "active":
        for hwnd, title in _get_all_open_windows():
            if "google chrome" in title.lower() and "who's using" not in title.lower():
                print(f"[TARS Action]: Active Chrome window ({title}) mein tab open kar raha hoon -> {url}")
                _focus_hwnd(hwnd)
                pyautogui.hotkey("ctrl", "t")
                time.sleep(0.3)
                pyautogui.write(url, interval=0.015)
                pyautogui.press("enter")
                time.sleep(2.2)
                _log_action(f"Opened '{url}' in active Chrome")
                return f"Active Chrome window mein {url} khol diya hai Boss."
        prof = "TARS"

    return open_chrome_profile(profile_name=prof, url=url)


def send_whatsapp_message(contact_name: str, message: str) -> str:
    """WhatsApp Desktop app mein kisi contact ko search karke message bhejta hai."""
    try:
        print(f"[TARS Action]: WhatsApp message -> {contact_name}: {message}")
        wa_hwnd = None
        for hwnd, title in _get_all_open_windows():
            if "whatsapp" in title.lower():
                wa_hwnd = hwnd
                break
        if wa_hwnd:
            _focus_hwnd(wa_hwnd)
            time.sleep(0.3)
        else:
            os.startfile("whatsapp:")
            time.sleep(2.2)

        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.35)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        pyautogui.write(contact_name, interval=0.03)
        time.sleep(0.8)

        pyautogui.press("down")
        time.sleep(0.25)
        pyautogui.press("enter")
        time.sleep(0.4)

        _paste_text_cleanly(message)
        time.sleep(0.2)
        pyautogui.press("enter")

        _log_action(f"Sent WhatsApp message to '{contact_name}'")
        return f"WhatsApp Desktop par {contact_name} ko '{message}' bhej diya hai Boss."
    except Exception as e:
        return f"Message bhejne mein error aaya: {e}"


def draft_gmail(to_email: str, subject: str, body: str, profile: str = "Ranchoo") -> str:
    """Chrome mein seedha Gmail compose window kholta hai (default personal 'Ranchoo' profile mein)."""
    print(f"[TARS Action]: Gmail draft open kar raha hoon ({profile}) -> {to_email}")
    url = (
        f"https://mail.google.com/mail/?view=cm&fs=1"
        f"&to={quote(to_email)}&su={quote(subject)}&body={quote(body)}"
    )
    open_chrome_profile(profile_name=profile, url=url)
    _log_action(f"Drafted Gmail to '{to_email}'")
    return f"Chrome ({profile} profile) mein {to_email} ke liye Gmail draft open kar diya hai Boss."


def see_screen(question: str = "Is screen par kya dikh raha hai? Short aur Roman Hinglish mein batao.") -> str:
    """PC ki current screen ka fast screenshot lekar dekhta hai aur user ke sawal ka jawab deta hai."""
    try:
        print("[TARS Action]: Screen dekh raha hoon...")
        _, img_part = _grab_fast_screenshot()
        response = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[
                img_part,
                f"Tum TARS ho. User ne apni screen ke baare mein yeh poocha hai: {question}. Short, clear aur Roman Hinglish mein jawab do.",
            ],
        )
        return response.text.strip()
    except Exception as e:
        return f"Screen dekhne mein error aaya: {e}"


def scroll_screen(direction: str = "down", clicks: int = 5, region: str = "center") -> str:
    """Screen, webpage, ya kisi sidebar/list (jaise WhatsApp left chat list) ko upar ya neeche scroll karta hai."""
    try:
        screen_w, screen_h = pyautogui.size()
        reg = region.lower().strip()
        if reg == "left":
            target_x, target_y = int(screen_w * 0.20), int(screen_h * 0.50)
        elif reg == "right":
            target_x, target_y = int(screen_w * 0.68), int(screen_h * 0.50)
        else:
            target_x, target_y = int(screen_w * 0.50), int(screen_h * 0.50)

        print(f"[TARS Action]: Scrolling {direction} ({clicks} steps) in '{reg}' region...")
        smooth_move(target_x, target_y)
        time.sleep(0.08)

        step_units = -120 if direction.lower().strip() == "down" else 120
        for _ in range(max(1, min(20, int(clicks)))):
            pyautogui.scroll(step_units)
            time.sleep(0.03)

        time.sleep(0.2)
        _log_action(f"Scrolled {direction} in {reg}")
        return f"Screen ({reg}) ko {direction} scroll kar diya hai Boss."
    except Exception as e:
        return f"Scroll karne mein error aaya: {e}"


def click_on_screen(target_description: str, verify: bool = True, button: str = "left") -> str:
    """Hybrid UI-Tree + Vision clicker: left, right, ya double click karta hai aur real screen-change verify karta hai."""
    try:
        if is_foreground_elevated():
            return (
                f"ADMIN BLOCK: Active window ('{get_active_window_title()}') Administrator mode mein hai. "
                "Windows security normal script ke clicks block karti hai, isliye click nahi kiya."
            )

        btn = (button or "left").lower().strip()
        desc_clean = target_description.strip()
        desc_low = desc_clean.lower()

        if btn == "left":
            if "right click" in desc_low or "right-click" in desc_low:
                btn = "right"
                desc_clean = re.sub(r"\bright[\s-]?click\b", "", desc_clean, flags=re.IGNORECASE).strip()
            elif "double click" in desc_low or "double-click" in desc_low:
                btn = "double"
                desc_clean = re.sub(r"\bdouble[\s-]?click\b", "", desc_clean, flags=re.IGNORECASE).strip()

        print(f"[TARS Action]: '{desc_clean}' par {btn}-click kar raha hoon...")
        x, y, before_img, src = _locate_element_hybrid(desc_clean, verify=verify)
        if not x or not y:
            return f"Screen par '{desc_clean}' nahi mila Boss."

        perform_mouse_action(x, y, action=btn)
        time.sleep(0.35)
        after_img = grab_raw_screenshot()
        changed, pct = screen_changed(before_img, after_img)

        _log_action(f"{btn}-clicked '{desc_clean}' via {src}")
        if changed:
            return f"'{desc_clean}' par {btn}-click kar diya ({x}, {y} via {src}, screen changed {pct}%)."
        return (
            f"'{desc_clean}' par {btn}-click try kiya ({x}, {y} via {src}), lekin screen mein koi change nahi dikha ({pct}%). "
            "Check karo ki element sahi click hua ya nahi."
        )
    except Exception as e:
        return f"Click karne mein error aaya: {e}"


def click_and_read(target_description: str, question: str = "Is khule hue chat/content mein kya likha hai? Short Roman Hinglish mein batao.") -> str:
    """Target (jaise WhatsApp chat ya email) par click karke turant screen padhta hai."""
    try:
        if is_foreground_elevated():
            return f"ADMIN BLOCK: '{get_active_window_title()}' elevated window hai, click allowed nahi hai."

        print(f"[TARS Action]: '{target_description}' khol kar padh raha hoon...")
        x, y, before_img, src = _locate_element_hybrid(target_description, verify=False)
        if not x or not y:
            return f"Screen par '{target_description}' nahi mila Boss."

        perform_mouse_action(x, y, action="left")
        time.sleep(0.45)
        after_img, img_part = _grab_fast_screenshot()
        changed, pct = screen_changed(before_img, after_img)

        res = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[
                img_part,
                f"Tum TARS ho. Maine abhi '{target_description}' par click kiya (screen changed: {changed}, {pct}%). "
                f"User ka sawal: {question}. Agar click se naya content nahi khula toh honestly batao. Short Roman Hinglish mein jawab do.",
            ],
        )
        _log_action(f"Clicked & read '{target_description}' via {src}")
        return res.text.strip()
    except Exception as e:
        return f"Click and read error: {e}"


def _wait_for_ai_response_completion(max_wait_sec: float = 35.0):
    """ChatGPT/AI jab tak reply stream kar raha hai tab tak screen pixel-diff se wait karta hai."""
    time.sleep(3.5)
    prev_img = grab_raw_screenshot()
    stable_streak = 0
    elapsed = 3.5

    while elapsed < max_wait_sec:
        time.sleep(2.5)
        elapsed += 2.5
        curr_img = grab_raw_screenshot()
        changed, pct = screen_changed(prev_img, curr_img, threshold_pct=0.18)
        prev_img = curr_img
        if not changed:
            stable_streak += 1
            if stable_streak >= 2:
                return
        else:
            stable_streak = 0


def converse_with_web_ai(goal: str, max_turns: int = 4) -> str:
    """
    AUTONOMOUS PA CONVERSATION LOOP:
    Khuli hui ChatGPT/web AI window par Boss ke behalf par multi-turn baat karta hai:
    1. Pehla detailed prompt bhejta hai
    2. Response generate hone ka poora wait karta hai
    3. Reply padh kar smart follow-up sawaal poochta hai (max_turns tak)
    4. Poori research ka crisp summary return karta hai.
    """
    screen_w, screen_h = pyautogui.size()
    turns = max(1, min(6, int(max_turns)))
    convo_notes = []
    print(f"[TARS PA Chat]: Autonomous conversation shuru (max {turns} turns) -> '{goal}'")

    for turn in range(1, turns + 1):
        try:
            _, img_part = _grab_fast_screenshot()
            notes_text = "\n".join(f"  Turn {i+1}: {n}" for i, n in enumerate(convo_notes)) or "  None yet"

            plan_prompt = f"""You are TARS, acting as Boss's smart personal assistant inside a web AI chat (like ChatGPT/Claude/Gemini).
OVERALL RESEARCH GOAL: "{goal}"
CURRENT TURN: {turn} of {turns}
WHAT WE HAVE COLLECTED SO FAR:
{notes_text}

Look at the current browser screenshot carefully and return ONLY valid JSON (no markdown):
{{
  "login_required": true/false,
  "still_generating": true/false,
  "done": true/false,
  "input_box": [ymin, xmin, ymax, xmax] or null,
  "next_message": "Exact prompt/follow-up question to type and send in the chat box",
  "captured_summary": "Detailed Roman Hinglish summary of all useful technical facts, components, wiring, code, or answers currently visible on screen"
}}

RULES:
1. If a Login / Sign-up wall is blocking the chat, set login_required=true and done=true.
2. If the AI is currently mid-sentence / streaming / showing a Stop button, set still_generating=true.
3. On Turn 1: If no answer is on screen yet, write a sharp, comprehensive opening prompt in 'next_message' and locate the main chat input box [ymin, xmin, ymax, xmax] (0-1000 scale).
4. On Turn 2+: Read the AI's reply carefully! Put everything useful into 'captured_summary'. If any practical engineering detail is missing (e.g., exact pinout, 5V relay vs pump external power, dry-run protection, sensor calibration values, or clean copy-pasteable code), set done=false and ask a targeted follow-up question in 'next_message' so Boss gets a complete, ready-to-build answer.
5. Set done=true ONLY when you have gathered a thorough, complete answer across all aspects of the goal (or on the final turn)."""

            res = vision_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[img_part, plan_prompt],
            )
            raw = (res.text or "").strip()
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not match:
                continue

            data = json.loads(match.group(0))
            if data.get("login_required"):
                return "Boss, web AI login maang raha hai. Ek baar login kar do, phir main poori conversation handle kar lunga."

            if data.get("still_generating"):
                print(f"[TARS PA Chat Turn {turn}]: AI abhi reply likh raha hai, complete hone ka wait kar raha hoon...")
                _wait_for_ai_response_completion(max_wait_sec=25.0)
                _, img_part = _grab_fast_screenshot()
                res = vision_client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=[img_part, plan_prompt],
                )
                match = re.search(r"\{.*\}", (res.text or "").strip(), re.DOTALL)
                if match:
                    data = json.loads(match.group(0))

            captured = str(data.get("captured_summary", "")).strip()
            if captured:
                convo_notes.append(captured)

            if data.get("done") and turn > 1:
                print(f"[TARS PA Chat]: Conversation complete! Poori details mil gayi hain.")
                break

            next_msg = str(data.get("next_message", "")).strip()
            if not next_msg:
                break

            # Locate chat input box
            box = data.get("input_box")
            if isinstance(box, list) and len(box) >= 4:
                ymin, xmin, ymax, xmax = map(int, box[:4])
                cx = max(10, min(screen_w - 10, int(((xmin + xmax) / 2.0 / 1000.0) * screen_w)))
                cy = max(10, min(screen_h - 10, int(((ymin + ymax) / 2.0 / 1000.0) * screen_h)))
            else:
                cx, cy, _, _ = _locate_element_hybrid("Ask ChatGPT or message input text box at bottom/center", verify=False)

            if not cx or not cy:
                return f"Chat input box screen par nahi mila Boss. Ab tak ki info: {captured}"

            print(f"[TARS PA Chat Turn {turn}/{turns}]: Sending -> '{next_msg[:90]}...'")
            perform_mouse_action(cx, cy, action="left")
            time.sleep(0.25)
            _paste_text_cleanly(next_msg)
            time.sleep(0.25)
            pyautogui.press("enter")

            print(f"[TARS PA Chat Turn {turn}/{turns}]: Response generate hone ka wait kar raha hoon...")
            _wait_for_ai_response_completion(max_wait_sec=35.0)

        except Exception as e:
            print(f"[TARS PA Chat Error Turn {turn}]: {e}")
            break

    # Final read of the latest screen response
    try:
        _, final_img_part = _grab_fast_screenshot()
        final_res = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[
                final_img_part,
                f"Tum TARS ho. Tumne Boss ke liye '{goal}' par ChatGPT se multi-turn baat ki hai.\n"
                f"Pichle turns ke notes:\n{chr(10).join(convo_notes)}\n\n"
                "Ab screen par dikh rahe latest reply aur pichle notes ko mila kar Boss ke liye ek crisp, complete, "
                "practical Roman Hinglish summary banao (components, wiring, code logic, calibration tips). "
                "Yeh bhi batao ki poora code aur details ChatGPT tab mein ready khule hain.",
            ],
        )
        _log_action(f"Completed multi-turn web AI research on '{goal[:35]}'")
        return final_res.text.strip()
    except Exception:
        return convo_notes[-1] if convo_notes else "Conversation chalayi gayi Boss, screen par reply check kar lo."


def autonomous_ui_agent(goal: str, max_steps: int = 7) -> str:
    """Hybrid Set-of-Mark + Vision Autopilot: anti-repeat click guard, right/double click, aur pixel-diff verification."""
    screen_w, screen_h = pyautogui.size()
    history = []
    blocked_coords = []
    no_change_streak = 0
    print(f"[TARS Auto-Pilot]: Goal shuru -> '{goal}'")

    for step in range(1, max_steps + 1):
        try:
            if is_foreground_elevated():
                win = get_active_window_title()
                print(f"[TARS Auto-Pilot Stopped]: '{win}' Administrator window hai!")
                return (
                    f"ADMIN BLOCK: Active window '{win}' Administrator mode mein hai, isliye mouse/keyboard clicks Windows block kar raha hai. "
                    "App band karne ke liye Task Manager mat kholo—seedha close_app() use karo ya Boss ko bolo."
                )

            raw_img, som_bytes, elements, catalog = capture_som_screenshot(max_elements=65)
            som_part = types.Part.from_bytes(data=som_bytes, mime_type="image/jpeg")
            hist_text = "\n".join(f"  - {h}" for h in history[-5:]) if history else "  None yet"
            blocked_text = ", ".join(f"({bx},{by})" for bx, by in blocked_coords) if blocked_coords else "None"

            prompt = f"""You are TARS's precision Windows UI automation agent.
USER GOAL: "{goal}"
ACTIVE WINDOW: "{get_active_window_title()}"
STEP: {step} of {max_steps}
BLOCKED COORDINATES (DO NOT CLICK NEAR THESE): {blocked_text}
PREVIOUS STEPS & VERIFIED RESULTS:
{hist_text}

DETECTED INTERACTIVE UI ELEMENTS (numbered yellow badges on screenshot):
{catalog}

Return ONLY valid JSON (no markdown):
{{
  "status": "CONTINUE" | "DONE" | "NEED_USER",
  "action": "click" | "right_click" | "double_click" | "type" | "press" | "scroll" | "wait" | "none",
  "element_id": <int or null>,
  "box": [ymin, xmin, ymax, xmax] or null,
  "text": "text to type if action is type",
  "press_enter": true,
  "key": "key or shortcut like enter, esc, ctrl+f",
  "direction": "down",
  "message": "Short Roman Hinglish summary of current step or final verified result"
}}

STRICT RULES:
1. PREFER element_id over box whenever the target has a yellow numbered badge [id] on screen! Only use box [ymin, xmin, ymax, xmax] (0-1000 scale) when the element has NO badge.
2. NEVER click on or near BLOCKED COORDINATES. Pick a completely different element or action.
3. For context menus (e.g. Mark as read, Copy, Delete), use action="right_click" — NEVER use left click expecting a context menu!
4. Set status="DONE", action="none" ONLY when visual proof on the current screenshot confirms the USER GOAL is completely achieved.
5. Set status="NEED_USER" if login, OTP, captcha, payment, or Admin permission blocks progress."""

            res = vision_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[som_part, prompt],
            )
            raw = (res.text or "").strip()
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not match:
                history.append(f"Step {step}: invalid JSON from vision")
                continue

            plan = json.loads(match.group(0))
            status = str(plan.get("status", "CONTINUE")).upper()
            action = str(plan.get("action", "none")).lower()
            message = str(plan.get("message", "")).strip()

            if status == "DONE":
                print(f"[TARS Auto-Pilot]: Goal Done! -> {message}")
                _log_action(f"Autopilot completed: {goal[:40]}")
                return message or f"Goal '{goal}' pura kar diya hai Boss."

            if status == "NEED_USER":
                print(f"[TARS Auto-Pilot]: Boss ki madad chahiye -> {message}")
                return f"Boss, yahan aapka input chahiye: {message}"

            cx, cy, src_tag = None, None, ""
            el_id = plan.get("element_id")
            if isinstance(el_id, int) and 1 <= el_id <= len(elements):
                el = elements[el_id - 1]
                cx, cy = el["cx"], el["cy"]
                src_tag = f"UI[{el_id}]"
            else:
                box = plan.get("box")
                if isinstance(box, list) and len(box) >= 4:
                    ymin, xmin, ymax, xmax = map(int, box[:4])
                    cx = max(5, min(screen_w - 5, int(((xmin + xmax) / 2.0 / 1000.0) * screen_w)))
                    cy = max(5, min(screen_h - 5, int(((ymin + ymax) / 2.0 / 1000.0) * screen_h)))
                    src_tag = "VisionBox"

            if action in ("click", "right_click", "double_click"):
                if cx is None or cy is None:
                    history.append(f"Step {step}: {action} skipped (no element_id/box)")
                    continue
                if any(math.hypot(cx - bx, cy - by) < 22 for bx, by in blocked_coords):
                    print(f"[TARS Auto-Pilot Guard]: Blocked repeat click near ({cx}, {cy})!")
                    history.append(f"Step {step}: BLOCKED repeat click at ({cx},{cy}) — choose a completely different element!")
                    continue

                btn_mode = "right" if action == "right_click" else ("double" if action == "double_click" else "left")
                print(f"[TARS Auto-Pilot Step {step}]: {btn_mode.upper()} Click ({cx}, {cy}) [{src_tag}] - {message}")
                perform_mouse_action(cx, cy, action=btn_mode)
                time.sleep(0.45)
                after_img = grab_raw_screenshot()
                changed, pct = screen_changed(raw_img, after_img)
                if changed:
                    no_change_streak = 0
                    history.append(f"Step {step}: {btn_mode}_click({cx},{cy}) [{src_tag}] -> OK (screen changed {pct}%)")
                else:
                    no_change_streak += 1
                    blocked_coords.append((cx, cy))
                    print(f"[TARS Auto-Pilot Warning]: Step {step} had NO SCREEN CHANGE ({pct}%)!")
                    history.append(f"Step {step}: {btn_mode}_click({cx},{cy}) [{src_tag}] -> NO SCREEN CHANGE ({pct}%). Coordinate ({cx},{cy}) is now blocked.")
                    if no_change_streak >= 3:
                        return f"Autopilot stopped: lagatar 3 clicks se screen par koi response nahi aaya. Last state: {message}"

            elif action == "type":
                text_to_type = str(plan.get("text", ""))
                press_ent = bool(plan.get("press_enter", True))
                if cx is not None and cy is not None:
                    perform_mouse_action(cx, cy, action="left")
                    time.sleep(0.18)
                    pyautogui.hotkey("ctrl", "a")
                    pyautogui.press("backspace")
                print(f"[TARS Auto-Pilot Step {step}]: Type '{text_to_type[:60]}' (Enter={press_ent})")
                _paste_text_cleanly(text_to_type)
                if press_ent:
                    pyautogui.press("enter")
                time.sleep(0.6)
                after_img = grab_raw_screenshot()
                changed, pct = screen_changed(raw_img, after_img)
                no_change_streak = 0 if changed else no_change_streak + 1
                history.append(f"Step {step}: typed '{text_to_type[:40]}' -> changed={changed} ({pct}%)")

            elif action == "press":
                key_str = str(plan.get("key", "enter")).lower().strip()
                if key_str.replace(" ", "") in ["alt+f4", "win+d"]:
                    history.append(f"Step {step}: blocked unsafe key '{key_str}'")
                    continue
                print(f"[TARS Auto-Pilot Step {step}]: Press '{key_str}'")
                if "+" in key_str:
                    pyautogui.hotkey(*[k.strip() for k in key_str.split("+")])
                else:
                    pyautogui.press(key_str)
                time.sleep(0.45)
                history.append(f"Step {step}: pressed '{key_str}'")

            elif action == "scroll":
                direction = str(plan.get("direction", "down")).lower()
                if cx is not None and cy is not None:
                    smooth_move(cx, cy)
                step_units = -120 if direction == "down" else 120
                print(f"[TARS Auto-Pilot Step {step}]: Scroll {direction}")
                for _ in range(5):
                    pyautogui.scroll(step_units)
                    time.sleep(0.03)
                time.sleep(0.35)
                history.append(f"Step {step}: scrolled {direction}")

            elif action == "wait":
                print(f"[TARS Auto-Pilot Step {step}]: Waiting 2.0s...")
                time.sleep(2.0)
                history.append(f"Step {step}: waited 2.0s")

            else:
                history.append(f"Step {step}: no-op ({message})")

        except Exception as e:
            print(f"[TARS Auto-Pilot Error Step {step}]: {e}")
            history.append(f"Step {step}: error {e}")

    return f"Autopilot {max_steps} steps tak chala, par goal 100% confirm nahi hua Boss. Last step: {history[-1] if history else 'None'}"


def type_text(text: str, press_enter: bool = False) -> str:
    """Jahan abhi cursor/focus hai wahan text type/paste karta hai."""
    try:
        print(f"[TARS Action]: Type kar raha hoon -> {text[:80]}")
        _paste_text_cleanly(text)
        if press_enter:
            pyautogui.press("enter")
        _log_action(f"Typed '{text[:30]}'")
        return f"Text type kar diya: '{text[:60]}'"
    except Exception as e:
        return f"Type karne mein error aaya: {e}"


def press_key(key: str) -> str:
    """Koi bhi single key ya shortcut dabata hai."""
    try:
        clean_key = key.lower().replace(" ", "")
        blocked = ["alt+f4", "win+d"]
        if clean_key in blocked:
            print(f"[TARS Safety Block]: '{key}' blocked!")
            return (
                f"SAFETY BLOCK: '{key}' allowed nahi hai. "
                "Kisi app ko band karne ke liye hamesha close_app(app_name) tool use karo."
            )

        print(f"[TARS Action]: Key press -> {key}")
        if "+" in key:
            keys = [k.strip().lower() for k in key.split("+")]
            pyautogui.hotkey(*keys)
        else:
            pyautogui.press(key.lower())
        time.sleep(0.25)
        _log_action(f"Pressed '{key}'")
        return f"Key '{key}' press kar di."
    except Exception as e:
        return f"Key press error: {e}"


def whatsapp_auto_roast_loop(
    contact_name: str,
    roast_style: str = "funny friendly savage Hinglish troll",
    max_replies: int = 10,
    timeout_minutes: float = 15.0,
    start_first: bool = True,
) -> str:
    """
    WhatsApp par contact ka chat khol kar pehle upar scroll karke purani chat ka context padhta hai,
    wapas niche aata hai, aur sirf dost ka GENUINE naya reply aane par context-based roast bhejta hai.
    Rokne ke liye top-right red 'STOP TARS (F9)' button click karo ya F9 dabao.
    """
    import difflib
    import threading

    stop_event = threading.Event()

    def _start_stop_overlay():
        """Screen ke top-right par clickable red STOP button + 50ms F9 watcher chalata hai."""
        try:
            import tkinter as tk

            root = tk.Tk()
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.configure(bg="#D92027")
            sw = root.winfo_screenwidth()
            root.geometry(f"175x38+{sw - 195}+14")

            btn = tk.Button(
                root,
                text="STOP TARS (F9)",
                command=stop_event.set,
                bg="#D92027",
                fg="white",
                activebackground="#A5141A",
                activeforeground="white",
                font=("Segoe UI", 10, "bold"),
                relief="flat",
                cursor="hand2",
            )
            btn.pack(fill="both", expand=True)

            def _poll():
                if ctypes.windll.user32.GetAsyncKeyState(0x78) & 0x8000:  # F9
                    stop_event.set()
                if stop_event.is_set():
                    try:
                        root.destroy()
                    except Exception:
                        pass
                    return
                root.after(50, _poll)

            root.after(50, _poll)
            root.mainloop()
        except Exception:
            while not stop_event.is_set():
                if ctypes.windll.user32.GetAsyncKeyState(0x78) & 0x8000:
                    stop_event.set()
                    break
                time.sleep(0.05)

    def _sleep_ok(seconds: float) -> bool:
        """Har 50ms stop_event check karta hai—F9 ya STOP button dabate hi turant False return karta hai."""
        end = time.time() + seconds
        while time.time() < end:
            if stop_event.is_set():
                return False
            time.sleep(0.05)
        return not stop_event.is_set()

    def _norm(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", (text or "").lower())

    def _is_similar(a: str, b: str, ratio: float = 0.80) -> bool:
        na, nb = _norm(a), _norm(b)
        if not na or not nb:
            return False
        if na == nb:
            return True
        if len(na) >= 8 and len(nb) >= 8 and (na in nb or nb in na):
            return True
        return difflib.SequenceMatcher(None, na, nb).ratio() >= ratio

    def _crop_messages_pane(img: Image.Image) -> Image.Image:
        """Sirf right-side chat messages area crop karta hai (sidebar, header, taskbar, input box exclude)."""
        w, h = img.size
        return img.crop((int(w * 0.34), int(h * 0.13), int(w * 0.98), int(h * 0.88)))

    def _img_to_part(img: Image.Image):
        return types.Part.from_bytes(
            data=image_to_jpeg_bytes(img, max_width=1280, quality=84),
            mime_type="image/jpeg",
        )

    watcher = threading.Thread(target=_start_stop_overlay, daemon=True)
    watcher.start()
    time.sleep(0.25)

    try:
        print(f"[TARS Troll Loop]: '{contact_name}' ka chat open kar raha hoon (Red STOP button ya F9 = Instant Stop)...")
        wa_hwnd = None
        for hwnd, title in _get_all_open_windows():
            if "whatsapp" in title.lower():
                wa_hwnd = hwnd
                break

        if wa_hwnd:
            _focus_hwnd(wa_hwnd)
            if not _sleep_ok(0.4):
                return "Monitoring shuru hone se pehle hi rok diya Boss."
        else:
            os.startfile("whatsapp:")
            for _ in range(20):
                if not _sleep_ok(0.5):
                    return "Monitoring rok diya Boss."
                for hwnd, title in _get_all_open_windows():
                    if "whatsapp" in title.lower():
                        wa_hwnd = hwnd
                        break
                if wa_hwnd:
                    break
            if wa_hwnd:
                _focus_hwnd(wa_hwnd)
            if not _sleep_ok(2.5):
                return "Monitoring rok diya Boss."

        # Contact search karke chat kholo
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.35)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        _paste_text_cleanly(contact_name)
        if not _sleep_ok(0.9):
            return "Monitoring rok diya Boss."
        pyautogui.press("down")
        time.sleep(0.25)
        pyautogui.press("enter")
        if not _sleep_ok(0.9):
            return "Monitoring rok diya Boss."

        screen_w, screen_h = pyautogui.size()
        chat_cx, chat_cy = int(screen_w * 0.66), int(screen_h * 0.50)

        # STEP 1: Upar scroll karke purani chat ka context padho, phir wapas bilkul niche aao
        print("[TARS Troll Loop]: Purani chat scroll karke context padh raha hoon...")
        smooth_move(chat_cx, chat_cy)
        time.sleep(0.15)

        for _ in range(8):
            pyautogui.scroll(120)
            time.sleep(0.03)
        if not _sleep_ok(0.45):
            return "Monitoring rok diya Boss."
        mid_img = grab_raw_screenshot()

        for _ in range(8):
            pyautogui.scroll(120)
            time.sleep(0.03)
        if not _sleep_ok(0.45):
            return "Monitoring rok diya Boss."
        top_img = grab_raw_screenshot()

        # Wapas bilkul niche scroll karo
        for _ in range(24):
            pyautogui.scroll(-120)
            time.sleep(0.025)
        if not _sleep_ok(0.6):
            return "Monitoring rok diya Boss."

        latest_bottom_img = grab_raw_screenshot()

        ctx_prompt = f"""You are reading 3 screenshots of a WhatsApp chat with '{contact_name}' (from older messages at top to latest messages at bottom).
In WhatsApp Desktop: LEFT bubbles are from '{contact_name}' (FRIEND), RIGHT green bubbles are from ME.

Return ONLY valid JSON (no markdown):
{{
  "chat_context": "3-4 line Roman Hinglish summary of what we were talking about, inside jokes, vibe, and exact topic",
  "latest_friend_msg": "exact text of the lowest/latest LEFT-aligned message from '{contact_name}' visible in the 3rd screenshot (empty if none)",
  "opening_roast": "one sharp, natural, context-aware 1-line Roman Hinglish roast/tease based on the actual chat context (max 18 words, no quotes, no emojis)"
}}"""

        ctx_res = vision_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[
                _img_to_part(_crop_messages_pane(top_img)),
                _img_to_part(_crop_messages_pane(mid_img)),
                _img_to_part(_crop_messages_pane(latest_bottom_img)),
                ctx_prompt,
            ],
        )
        chat_context = "Normal dosti banter chal raha hai."
        seen_friend_msgs = []
        opening_roast = "Bhai itni der se kya soch raha hai, koi kaam dhandha nahi hai kya?"

        ctx_match = re.search(r"\{.*\}", (ctx_res.text or "").strip(), re.DOTALL)
        if ctx_match:
            ctx_data = json.loads(ctx_match.group(0))
            chat_context = str(ctx_data.get("chat_context") or chat_context).strip()
            base_fmsg = str(ctx_data.get("latest_friend_msg") or "").strip()
            if base_fmsg:
                seen_friend_msgs.append(base_fmsg)
            if ctx_data.get("opening_roast"):
                opening_roast = str(ctx_data["opening_roast"]).strip().strip('"')

        print(f"[TARS Context]: {chat_context}")

        in_x, in_y, _, _ = _locate_element_hybrid(
            "Type a message input box at the bottom of WhatsApp chat", verify=False
        )
        if not in_x or not in_y:
            in_x, in_y = int(screen_w * 0.62), int(screen_h * 0.94)

        def _send_wa_line(msg_text: str):
            if wa_hwnd:
                _focus_hwnd(wa_hwnd)
            perform_mouse_action(in_x, in_y, action="left")
            time.sleep(0.15)
            _paste_text_cleanly(msg_text)
            time.sleep(0.15)
            pyautogui.press("enter")

        replies_sent = 0
        past_roasts = []
        last_sent_msg = ""
        max_r = max(1, min(30, int(max_replies)))
        end_time = time.time() + max(1.0, min(60.0, float(timeout_minutes))) * 60.0

        if start_first and not stop_event.is_set():
            print(f"[TARS Troll Loop]: Context-based opener -> '{opening_roast}'")
            _send_wa_line(opening_roast)
            past_roasts.append(opening_roast)
            last_sent_msg = opening_roast
            replies_sent += 1
            if not _sleep_ok(2.0):
                return f"Monitoring BAND ho gaya (STOP pressed). '{contact_name}' ko total {replies_sent} message bheja."

        # Baseline cropped chat pane save karo
        prev_crop = _crop_messages_pane(grab_raw_screenshot())
        paused_notice = False
        force_check = False
        last_vision_check = time.time()

        print(f"[TARS Troll Loop]: Monitoring LIVE for '{contact_name}'... (STOP button ya F9 dabao rokne ke liye)")

        while replies_sent < max_r and time.time() < end_time and not stop_event.is_set():
            if not _sleep_ok(1.2):
                break

            if "whatsapp" not in get_active_window_title().lower():
                if not paused_notice:
                    print("[TARS Troll Loop]: WhatsApp background mein hai—monitoring paused jab tak WhatsApp wapas focus na ho...")
                    paused_notice = True
                continue

            # WhatsApp background se wapas aaya -> baseline overwrite mat karo, turant check karo!
            if paused_notice:
                paused_notice = False
                force_check = True
                print("[TARS Troll Loop]: WhatsApp wapas focus mein hai -> turant naya reply check kar raha hoon...")

            curr_crop = _crop_messages_pane(grab_raw_screenshot())
            changed, pct = screen_changed(prev_crop, curr_crop, threshold_pct=0.04)
            periodic_due = (time.time() - last_vision_check) >= 8.0

            if not (changed or force_check or periodic_due):
                continue

            trigger_reason = "resume" if force_check else (f"diff {pct}%" if changed else "8s heartbeat")
            force_check = False

            if changed:
                if not _sleep_ok(1.0):
                    break
                if "whatsapp" not in get_active_window_title().lower():
                    continue
                fresh_crop = _crop_messages_pane(grab_raw_screenshot())
            else:
                fresh_crop = curr_crop

            prev_crop = fresh_crop
            last_vision_check = time.time()

            used_lines = " | ".join(past_roasts[-6:]) if past_roasts else "None"
            already_seen = " | ".join(seen_friend_msgs[-4:]) if seen_friend_msgs else "None"

            check_prompt = f"""Look at the VERY BOTTOM of this cropped WhatsApp Desktop chat pane with '{contact_name}'.

CHAT CONTEXT: {chat_context}
MY LAST SENT MESSAGE (RIGHT green bubble): "{last_sent_msg}"
OLD FRIEND MESSAGES ALREADY REPLIED TO: {already_seen}

In WhatsApp Desktop:
- Incoming messages from '{contact_name}' (FRIEND) are LEFT-aligned grey/dark bubbles.
- Outgoing messages from ME are RIGHT-aligned green bubbles.

Return ONLY valid JSON (no markdown):
{{
  "bottom_sender": "FRIEND" | "ME",
  "friend_message": "exact text of the very bottom-most LEFT-aligned message(s) from '{contact_name}' (combine if they sent 2-3 quick lines at the bottom; empty string if the very bottom bubble is green/ME)",
  "roast_reply": "one sharp, funny, playful Roman Hinglish roast/banter reply (1 short sentence, max 18 words) reacting directly to friend_message using our chat context"
}}

RULES:
1. Set bottom_sender="FRIEND" ONLY if the VERY LOWEST message bubble on screen is LEFT-aligned (from '{contact_name}'). If the lowest bubble is RIGHT-aligned green (mine), set bottom_sender="ME" and friend_message="".
2. Style: {roast_style}. Keep it witty, natural dosti banter. No quotes, no emojis, no markdown.
3. NEVER repeat these already sent replies: {used_lines}"""

            res = vision_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[_img_to_part(fresh_crop), check_prompt],
            )
            raw = (res.text or "").strip()
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not match:
                continue

            data = json.loads(match.group(0))
            bottom_sender = str(data.get("bottom_sender", "ME")).upper()
            f_msg = str(data.get("friend_message", "")).strip()
            reply = str(data.get("roast_reply", "")).strip().strip('"')

            if bottom_sender != "FRIEND" or not f_msg or not reply:
                if trigger_reason != "8s heartbeat":
                    print(f"[TARS Monitor]: Checked ({trigger_reason}) -> abhi bottom bubble mera hi hai, wait kar raha hoon...")
                continue

            # Guard: apne hi bheje message ya already replied message par dubara mat bhejo
            if last_sent_msg and _is_similar(f_msg, last_sent_msg, ratio=0.75):
                continue
            if any(_is_similar(f_msg, old, ratio=0.80) for old in seen_friend_msgs):
                if trigger_reason != "8s heartbeat":
                    print(f"[TARS Monitor]: Checked ({trigger_reason}) -> purana msg hi dikha ('{f_msg[:30]}'), wait kar raha hoon...")
                continue

            if stop_event.is_set():
                break

            print(f"[TARS Troll Loop]: {contact_name} ka naya msg ({trigger_reason}) -> '{f_msg}'")
            print(f"[TARS Troll Loop]: Reply ({replies_sent + 1}/{max_r}) -> '{reply}'")
            _send_wa_line(reply)
            seen_friend_msgs.append(f_msg)
            past_roasts.append(reply)
            last_sent_msg = reply
            replies_sent += 1

            if not _sleep_ok(2.0):
                break
            prev_crop = _crop_messages_pane(grab_raw_screenshot())
            last_vision_check = time.time()

        reason = "STOP dabakar rok diya" if stop_event.is_set() else ("max replies poore ho gaye" if replies_sent >= max_r else "timeout complete")
        _log_action(f"WhatsApp roast loop stopped on '{contact_name}' ({replies_sent} msgs)")
        return f"Troll loop ab BAND ho gaya Boss ({reason}). '{contact_name}' ko total {replies_sent} messages bheje. Monitoring ab active nahi hai."
    except Exception as e:
        return f"WhatsApp roast loop mein error aaya: {e}"
    finally:
        stop_event.set()