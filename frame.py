#!/usr/bin/env python3
import time
import random
import threading
from pathlib import Path
from PIL import Image
from inky.auto import auto
import gpiod
from gpiod.line import Direction, Edge
from processor import (
    BASE_DIR,
    PHOTO_DIR,
    VALID_EXTS,
    load_settings,
    get_photo_params,
    prepare_image,
    rotate_for_display,
)

TRIGGER_FILE = BASE_DIR / ".show_now"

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

def get_photos(shuffle: bool):
    if not PHOTO_DIR.exists():
        return []
    files = [
        p for p in sorted(PHOTO_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in VALID_EXTS
    ]
    if shuffle:
        random.shuffle(files)
    return files

def show_image(img: Image.Image, saturation: float):
    try:
        display.set_image(img, saturation=float(saturation))
    except TypeError:
        display.set_image(img)
    display.show()

def watch_web_triggers():
    while True:
        if TRIGGER_FILE.exists():
            try:
                target = TRIGGER_FILE.read_text(encoding="utf-8").strip()
                TRIGGER_FILE.unlink(missing_ok=True)
                with state["lock"]:
                    state["target_file"] = target
                    state["action"] = "jump"
                    state["event"].set()
            except Exception as exc:
                print(f"[Web Trigger Error] {exc}")
        time.sleep(0.5)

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
                        if not state["paused"]:
                            state["action"] = "resume"
                            state["event"].set()
                    elif btn == "D":
                        print("[Button D] Clearing screen to white & pausing")
                        state["action"] = "clear"
                        state["event"].set()

def main():
    threading.Thread(target=button_listener, daemon=True).start()
    threading.Thread(target=watch_web_triggers, daemon=True).start()

    settings = load_settings()
    photos = get_photos(bool(settings["slideshow"]["shuffle"]))
    idx = 0

    while True:
        settings = load_settings()
        if not photos:
            print(f"No photos found in {PHOTO_DIR}. Waiting 30s...")
            time.sleep(30)
            photos = get_photos(bool(settings["slideshow"]["shuffle"]))
            continue

        current_photo = photos[idx % len(photos)]
        params = get_photo_params(current_photo.name, settings)
        interval = max(5, int(settings["slideshow"]["interval_seconds"]))
        orientation = settings["slideshow"].get("orientation", "horizontal")

        print(
            f"Displaying [{idx % len(photos) + 1}/{len(photos)}]: {current_photo.name} "
            f"(orient={orientation}, interval={interval}s, fit={params['fit_mode']}, sat={params['saturation']})"
        )
        img = prepare_image(current_photo, params, orientation=orientation)
        physical_img = rotate_for_display(img, orientation)
        show_image(physical_img, params["saturation"])

        while True:
            settings = load_settings()
            interval = max(5, int(settings["slideshow"]["interval_seconds"]))
            triggered = state["event"].wait(timeout=interval)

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
                    continue
                elif action == "resume":
                    continue
                elif action == "jump" and target_file:
                    photos = get_photos(False)
                    matches = [i for i, p in enumerate(photos) if p.name == target_file]
                    if matches:
                        idx = matches[0]
                    break
                elif action == "prev":
                    idx = (idx - 1) % len(photos)
                    break
                else:
                    idx = (idx + 1) % len(photos)
                    break
            else:
                if not paused:
                    idx += 1
                    if idx >= len(photos):
                        photos = get_photos(bool(settings["slideshow"]["shuffle"]))
                        idx = 0
                    break

if __name__ == "__main__":
    main()
