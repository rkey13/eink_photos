#!/usr/bin/env python3
import json
import os
import time
import random
import threading
from datetime import datetime
from pathlib import Path
from PIL import Image
from inky.auto import auto
import gpiod
from gpiod.line import Direction, Edge
from processor import (
    BASE_DIR,
    PHOTO_DIR,
    ALL_PHOTOS_KEY,
    load_settings,
    is_quiet_hours,
    resolve_active_slideshow,
    get_slideshow_photos,
    get_photo_params,
    prepare_image,
    rotate_for_display,
    simulate_spectra6,
)

TRIGGER_FILE = BASE_DIR / ".show_now"
STATE_FILE = BASE_DIR / "current_state.json"
PREVIEW_FILE = BASE_DIR / "current_preview.png"

BUTTONS = {
    5: "A",   # Next photo
    6: "B",   # Previous photo
    16: "C",  # Stop / Pause / Resume slideshow
    24: "D",  # Clear screen to white & pause
}

display = auto()
WIDTH, HEIGHT = display.resolution

state = {
    "paused": False,
    "action": "next",
    "target_file": None,
    "lock": threading.Lock(),
    "event": threading.Event(),
}

def write_atomic_json(path: Path, payload: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)

def record_current_state(
    filename: str | None,
    slideshow: str,
    reason: str,
    orientation: str,
    status: str = "playing",
    logical_img: Image.Image | None = None,
    saturation: float = 0.6,
    description: str | None = None,
):
    if logical_img is not None:
        sim = simulate_spectra6(logical_img, saturation)
        tmp_png = PREVIEW_FILE.with_suffix(".tmp.png")
        sim.save(tmp_png, format="PNG")
        os.replace(tmp_png, PREVIEW_FILE)

    existing = {}
    if STATE_FILE.exists():
        try:
            existing = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    now_ts = time.time()
    try:
        interval_sec = max(5, int(load_settings().get("slideshow", {}).get("interval_seconds", 60)))
    except Exception:
        interval_sec = 60

    payload = {
        "filename": filename if filename is not None else existing.get("filename"),
        "description": description if description is not None else existing.get("description", ""),
        "slideshow": slideshow,
        "reason": reason,
        "orientation": orientation,
        "status": status,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "updated_ts": now_ts,
        "interval_seconds": interval_sec,
        "next_update_ts": now_ts + interval_sec,
    }
    if status == "cleared":
        payload["filename"] = None
        payload["description"] = ""
    write_atomic_json(STATE_FILE, payload)

def build_queue(settings: dict, slideshow_name: str) -> list[Path]:
    files = get_slideshow_photos(settings, slideshow_name)
    if bool(settings["slideshow"].get("shuffle", True)):
        random.shuffle(files)
    return files

def show_image(img: Image.Image, saturation: float):
    try:
        display.set_image(img, saturation=float(saturation))
    except TypeError:
        display.set_image(img)
    err: list[BaseException] = []
    def _worker() -> None:
        try:
            display.show()
        except BaseException as exc:
            err.append(exc)
    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(60.0)
    if t.is_alive():
        print("[Watchdog] display.show() hung for >60s; exiting for systemd recovery.", flush=True)
        os._exit(1)
    if err:
        raise err[0]

def watch_web_triggers():
    while True:
        if TRIGGER_FILE.exists():
            try:
                raw = TRIGGER_FILE.read_text(encoding="utf-8").strip()
                TRIGGER_FILE.unlink(missing_ok=True)
                with state["lock"]:
                    if raw == "cmd:next":
                        state["action"] = "next"
                    elif raw == "cmd:prev":
                        state["action"] = "prev"
                    elif raw == "cmd:pause_toggle":
                        state["paused"] = not state["paused"]
                        state["action"] = "pause_toggle"
                    elif raw == "cmd:clear":
                        state["action"] = "clear"
                    elif raw:
                        state["target_file"] = raw
                        state["action"] = "jump"
                    else:
                        state["action"] = "switch_show"
                    state["event"].set()
            except Exception as exc:
                print(f"[Web Trigger Error] {exc}")
        time.sleep(0.35)

def button_listener():
    config = {
        pin: gpiod.LineSettings(
            direction=Direction.INPUT,
            edge_detection=Edge.FALLING,
            bias=gpiod.line.Bias.PULL_UP,
        )
        for pin in BUTTONS
    }
    last_press = {pin: 0.0 for pin in BUTTONS}

    with gpiod.request_lines(
        "/dev/gpiochip0",
        consumer="inky-picture-frame",
        config=config,
    ) as request:
        while True:
            for event in request.read_edge_events():
                now = time.monotonic()
                pin = event.line_offset
                if now - last_press[pin] < 0.4:
                    continue
                last_press[pin] = now
                btn = BUTTONS.get(pin)
                with state["lock"]:
                    if btn == "A":
                        print("[Button A] Next photo")
                        state["action"] = "next"
                        state["event"].set()
                    elif btn == "B":
                        print("[Button B] Previous photo")
                        state["action"] = "prev"
                        state["event"].set()
                    elif btn == "C":
                        state["paused"] = not state["paused"]
                        status = "STOPPED (paused)" if state["paused"] else "RESUMED"
                        print(f"[Button C] Slideshow {status}")
                        state["action"] = "pause_toggle"
                        state["event"].set()
                    elif btn == "D":
                        print("[Button D] Clearing screen to white & pausing")
                        state["action"] = "clear"
                        state["event"].set()

def main():
    threading.Thread(target=button_listener, daemon=True).start()
    threading.Thread(target=watch_web_triggers, daemon=True).start()

    settings = load_settings()
    active_show, reason = resolve_active_slideshow(settings)
    photos = build_queue(settings, active_show)
    idx = 0
    was_quiet = False

    while True:
        settings = load_settings()
        new_show, reason = resolve_active_slideshow(settings)
        if new_show != active_show:
            print(f"Switching slideshow: '{active_show}' -> '{new_show}' ({reason})")
            active_show = new_show
            photos = build_queue(settings, active_show)
            idx = 0

        if not photos:
            print(f"Slideshow '{active_show}' has no photos. Checking again in 15s...")
            state["event"].wait(timeout=15)
            with state["lock"]:
                state["event"].clear()
            photos = build_queue(settings, active_show)
            continue

        current_photo = photos[idx % len(photos)]
        params = get_photo_params(current_photo.name, settings)
        interval = max(5, int(settings["slideshow"]["interval_seconds"]))
        orientation = settings["slideshow"].get("orientation", "horizontal")
        quiet_now = is_quiet_hours(settings)

        with state["lock"]:
            if state["paused"]:
                cur_status = "paused"
            elif quiet_now:
                cur_status = "quiet_hours"
            else:
                cur_status = "playing"

        print(
            f"[{active_show} | {reason}] Displaying [{idx % len(photos) + 1}/{len(photos)}]: "
            f"{current_photo.name} (orient={orientation}, interval={interval}s, fit={params['fit_mode']})"
        )
        img = prepare_image(current_photo, params, orientation=orientation)
        record_current_state(
            filename=current_photo.name,
            slideshow=active_show,
            reason=reason,
            orientation=orientation,
            status=cur_status,
            logical_img=img,
            saturation=params["saturation"],
            description=params.get("description", ""),
        )
        physical_img = rotate_for_display(img, orientation)
        show_image(physical_img, params["saturation"])

        elapsed = 0.0
        while True:
            settings = load_settings()
            interval = max(5, int(settings["slideshow"]["interval_seconds"]))
            step = min(15.0, max(1.0, interval - elapsed))
            triggered = state["event"].wait(timeout=step)

            with state["lock"]:
                state["event"].clear()
                action = state["action"]
                target_file = state["target_file"]
                state["action"] = "next"
                state["target_file"] = None
                paused = state["paused"]

            if triggered:
                if action == "clear":
                    blank = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
                    show_image(blank, 0.5)
                    with state["lock"]:
                        state["paused"] = True
                    orientation = settings["slideshow"].get("orientation", "horizontal")
                    record_current_state(
                        filename=None,
                        slideshow=active_show,
                        reason=reason,
                        orientation=orientation,
                        status="cleared",
                        logical_img=blank,
                    )
                    continue
                elif action == "pause_toggle":
                    orientation = settings["slideshow"].get("orientation", "horizontal")
                    q_now = is_quiet_hours(settings)
                    new_stat = "paused" if paused else ("quiet_hours" if q_now else "playing")
                    record_current_state(
                        filename=current_photo.name,
                        slideshow=active_show,
                        reason=reason,
                        orientation=orientation,
                        status=new_stat,
                    )
                    if not paused:
                        elapsed = 0.0
                    continue
                elif action == "switch_show":
                    active_show, reason = resolve_active_slideshow(settings)
                    photos = build_queue(settings, active_show)
                    idx = 0
                    break
                elif action == "jump" and target_file:
                    target_path = PHOTO_DIR / target_file
                    if target_path.is_file():
                        photos = build_queue(settings, active_show)
                        matches = [i for i, p in enumerate(photos) if p.name == target_file]
                        if matches:
                            idx = matches[0]
                        else:
                            photos.insert(0, target_path)
                            idx = 0
                    break
                elif action == "prev":
                    idx = (idx - 1) % len(photos)
                    break
                else:
                    idx = (idx + 1) % len(photos)
                    break
            else:
                quiet_now = is_quiet_hours(settings)
                orientation = settings["slideshow"].get("orientation", "horizontal")

                if quiet_now and not was_quiet:
                    was_quiet = True
                    print("[Quiet Hours] Entered quiet hours — pausing automatic refreshes")
                    if settings["slideshow"].get("quiet_clear_screen"):
                        blank = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
                        show_image(blank, 0.5)
                        record_current_state(
                            filename=None,
                            slideshow=active_show,
                            reason=reason,
                            orientation=orientation,
                            status="quiet_hours",
                            logical_img=blank,
                        )
                    elif not paused:
                        record_current_state(
                            filename=current_photo.name,
                            slideshow=active_show,
                            reason=reason,
                            orientation=orientation,
                            status="quiet_hours",
                        )
                elif not quiet_now and was_quiet:
                    was_quiet = False
                    print("[Quiet Hours] Quiet hours ended — resuming normal slideshow")
                    if not paused:
                        break

                if quiet_now:
                    continue

                scheduled_show, _ = resolve_active_slideshow(settings)
                if scheduled_show != active_show:
                    break

                if not paused:
                    elapsed += step
                    if elapsed >= interval:
                        idx += 1
                        if idx >= len(photos):
                            photos = build_queue(settings, active_show)
                            idx = 0
                        break

if __name__ == "__main__":
    main()
