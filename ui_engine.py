import ctypes
import io
import math
import subprocess
import time
from ctypes import wintypes

import mss
import numpy as np
import pyautogui
import uiautomation as auto
from PIL import Image, ImageDraw, ImageFont

# 1. DPI Scaling Lock: screenshot pixels aur mouse coordinates 100% match honge
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-monitor DPI aware
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

pyautogui.FAILSAFE = True
pyautogui.MINIMUM_DURATION = 0.04
pyautogui.MINIMUM_SLEEP = 0.005
pyautogui.PAUSE = 0.02

INTERACTIVE_TYPES = {
    "ButtonControl",
    "ListItemControl",
    "MenuItemControl",
    "TabItemControl",
    "EditControl",
    "HyperlinkControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "ComboBoxControl",
    "TreeItemControl",
    "DataItemControl",
    "SplitButtonControl",
    "SliderControl",
}


def smooth_move(target_x: int, target_y: int, duration: float = None):
    """Cursor ko human-like easeInOutCubic curve se smoothly target tak le jata hai."""
    screen_w, screen_h = pyautogui.size()
    tx = max(2, min(screen_w - 2, int(target_x)))
    ty = max(2, min(screen_h - 2, int(target_y)))
    cur_x, cur_y = pyautogui.position()
    dist = math.hypot(tx - cur_x, ty - cur_y)
    if dist < 3:
        return
    if duration is None:
        duration = max(0.14, min(0.30, dist / 3600.0))
    pyautogui.moveTo(tx, ty, duration=duration, tween=pyautogui.easeInOutCubic)


def perform_mouse_action(x: int, y: int, action: str = "left"):
    """Smooth glide karke left, right, double click ya hover execute karta hai."""
    smooth_move(x, y)
    time.sleep(0.06)
    act = (action or "left").lower().strip()
    if act in ("right", "right_click", "rightclick"):
        pyautogui.rightClick()
    elif act in ("double", "double_click", "doubleclick"):
        pyautogui.doubleClick()
    elif act == "hover":
        return
    else:
        pyautogui.click()


def grab_raw_screenshot() -> Image.Image:
    """Primary monitor ka exact full-res PIL screenshot leta hai."""
    with mss.mss() as sct:
        monitor = sct.monitors[1]
        sct_img = sct.grab(monitor)
        return Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")


def image_to_jpeg_bytes(img: Image.Image, max_width: int = 1440, quality: int = 84) -> bytes:
    """PIL image ko fast, legible JPEG bytes mein convert karta hai."""
    w, h = img.size
    if w > max_width:
        new_h = int(h * (max_width / w))
        out = img.resize((max_width, new_h), Image.Resampling.BILINEAR)
    else:
        out = img
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def screen_changed(before_img: Image.Image, after_img: Image.Image, threshold_pct: float = 0.15):
    """Do screenshots ke beech real pixel difference calculate karta hai."""
    try:
        a = np.asarray(before_img.resize((320, 180)).convert("L"), dtype=np.int16)
        b = np.asarray(after_img.resize((320, 180)).convert("L"), dtype=np.int16)
        diff = np.abs(a - b)
        changed_pct = float(np.mean(diff > 12) * 100.0)
        return (changed_pct >= threshold_pct), round(changed_pct, 2)
    except Exception:
        return True, 1.0


def is_foreground_elevated() -> bool:
    """Check karta hai ki active window Admin (elevated) mode mein hai kya (jaise Task Manager)."""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return False
        # PROCESS_QUERY_INFORMATION (0x0400) non-admin script ke liye elevated process par fail hota hai
        handle = ctypes.windll.kernel32.OpenProcess(0x0400, False, pid.value)
        if not handle:
            err = ctypes.windll.kernel32.GetLastError()
            return err == 5  # ERROR_ACCESS_DENIED
        ctypes.windll.kernel32.CloseHandle(handle)
        return False
    except Exception:
        return False


def collect_ui_elements(max_elements: int = 65, time_budget: float = 0.85) -> list:
    """Windows UI Automation Tree se active window ke clickable elements aur exact coordinates nikalta hai."""
    screen_w, screen_h = pyautogui.size()
    elements = []
    seen_centers = []
    start_t = time.perf_counter()

    try:
        with auto.UIAutomationInitializerInThread():
            root = auto.GetForegroundControl()
            if not root:
                return []

            queue = [(root, 0)]
            visited = 0

            while queue and len(elements) < max_elements:
                if time.perf_counter() - start_t > time_budget or visited > 650:
                    break

                ctrl, depth = queue.pop(0)
                visited += 1

                try:
                    ctype = ctrl.ControlTypeName
                    if ctype in INTERACTIVE_TYPES and not ctrl.IsOffscreen:
                        rect = ctrl.BoundingRectangle
                        if rect and rect.width() >= 10 and rect.height() >= 10:
                            l, t, r, b = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                            if (
                                0 <= l < r <= screen_w
                                and 0 <= t < b <= screen_h
                                and (r - l) < screen_w * 0.92
                                and (b - t) < screen_h * 0.85
                            ):
                                cx, cy = (l + r) // 2, (t + b) // 2
                                if not any(abs(cx - sx) < 12 and abs(cy - sy) < 12 for sx, sy in seen_centers):
                                    name = (ctrl.Name or "").replace("\n", " ").replace("\r", " ").strip()
                                    short_type = ctype.replace("Control", "")
                                    elements.append({
                                        "id": len(elements) + 1,
                                        "name": name[:60],
                                        "type": short_type,
                                        "rect": (l, t, r, b),
                                        "cx": cx,
                                        "cy": cy,
                                    })
                                    seen_centers.append((cx, cy))
                except Exception:
                    pass

                if depth < 10:
                    try:
                        children = ctrl.GetChildren()
                        for ch in children[:45]:
                            queue.append((ch, depth + 1))
                    except Exception:
                        pass
    except Exception:
        pass

    return elements


def capture_som_screenshot(max_elements: int = 65):
    """
    Set-of-Mark (SoM) screenshot + exact UI elements list banata hai.
    Returns: (raw_img, som_jpeg_bytes, elements, element_catalog_text)
    """
    raw_img = grab_raw_screenshot()
    elements = collect_ui_elements(max_elements=max_elements)

    annotated = raw_img.copy()
    draw = ImageDraw.Draw(annotated)
    try:
        font = ImageFont.truetype("arial.ttf", 14)
    except Exception:
        font = ImageFont.load_default()

    palette = ["#FF3B30", "#00C7BE", "#FF9500", "#34C759", "#AF52DE", "#007AFF"]
    catalog_lines = []

    for el in elements:
        eid = el["id"]
        l, t, r, b = el["rect"]
        color = palette[(eid - 1) % len(palette)]

        # Element ka thin outline
        draw.rectangle((l, t, r, b), outline=color, width=2)

        # Compact numbered badge [id]
        label = str(eid)
        bx1 = max(0, l)
        by1 = max(0, t - 16 if t >= 16 else t)
        bx2 = bx1 + (18 if eid < 10 else 26)
        by2 = by1 + 16
        draw.rectangle((bx1, by1, bx2, by2), fill="#111111", outline=color, width=1)
        draw.text((bx1 + 3, by1 + 1), label, fill="#FFE600", font=font)

        label_text = el["name"] if el["name"] else "(icon/unlabeled)"
        catalog_lines.append(f"[{eid}] {el['type']}: {label_text}")

    som_bytes = image_to_jpeg_bytes(annotated, max_width=1440, quality=85)
    catalog_text = "\n".join(catalog_lines) if catalog_lines else "No native UI elements detected."
    return raw_img, som_bytes, elements, catalog_text


def _get_real_pid_for_hwnd(hwnd) -> int:
    """UWP apps (WhatsApp, Calculator) mein ApplicationFrameHost ke andar ka asli app PID nikalta hai."""
    parent_pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(parent_pid))
    found_child_pid = [0]

    EnumChildProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _child_cb(child_hwnd, lParam):
        cpid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(child_hwnd, ctypes.byref(cpid))
        if cpid.value and cpid.value != parent_pid.value:
            found_child_pid[0] = cpid.value
            return False
        return True

    ctypes.windll.user32.EnumChildWindows(hwnd, EnumChildProc(_child_cb), 0)
    return found_child_pid[0] or parent_pid.value


def close_window_reliably(hwnd, title: str = "") -> bool:
    """Pehle polite WM_CLOSE bhejta hai, warna asli PID + child process tree (/F /T) kill karta hai."""
    try:
        # Step 1: Polite WM_CLOSE (WhatsApp, UWP, aur normal apps sab par chalta hai)
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        for _ in range(8):
            time.sleep(0.12)
            if not ctypes.windll.user32.IsWindow(hwnd) or not ctypes.windll.user32.IsWindowVisible(hwnd):
                return True

        # Step 2: Real PID nikal kar process tree kill karo (explorer/ApplicationFrameHost ko chhod kar)
        real_pid = _get_real_pid_for_hwnd(hwnd)
        if real_pid:
            pname = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {real_pid} -ErrorAction SilentlyContinue).ProcessName"],
                capture_output=True,
                text=True,
            ).stdout.strip().lower()
            if pname and pname not in ("explorer", "applicationframehost", "code", "powershell", "pwsh", "windowsterminal", "python"):
                res = subprocess.run(["taskkill", "/F", "/T", "/PID", str(real_pid)], capture_output=True, text=True)
                if res.returncode == 0:
                    time.sleep(0.25)
                    return True
    except Exception:
        pass
    return False


if __name__ == "__main__":
    raw, som_bytes, els, catalog = capture_som_screenshot()
    print(f"Screen: {raw.size} | Admin Window: {is_foreground_elevated()} | UI Elements Found: {len(els)}")
    for line in catalog.splitlines()[:12]:
        print(" ", line)