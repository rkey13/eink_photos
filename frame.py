#!/usr/bin/env python3
import io
import json
import time
import random
import threading
from pathlib import Path
import cairosvg
from PIL import Image, ImageOps, ImageEnhance
from inky.auto import auto
import gpiod
from gpiod.line import Direction, Edge

# Paths & Fixed Hardware Constants
BASE_DIR = Path.home() / "pictureframe"
PHOTO_DIR = BASE_DIR / "photos"
SETTINGS_FILE = BASE_DIR / "settings.json"
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".svg"}

FALLBACK_SLIDESHOW = {
    "interval_seconds": 3600,  # Time between photo changes (seconds)
    "shuffle": True,
}

FALLBACK_DEFAULTS = {
    "fit_mode": "crop",           # "crop", "contain", or "stretch"
    "centering": [0.5, 0.5],      # [x, y] focal point for "crop" (0.0 to 1.0)
    "saturation": 0.6,            # Inky Spectra 6 dithering saturation (0.0 - 1.0)
    "color_boost": 1.25,          # Pre-dither color vibrancy multiplier
    "contrast": 1.08,             # Pre-dither contrast multiplier
    "bg_color": [255, 255, 255],  # Border fill for "contain" and SVGs
}

BUTTONS = {
    5: "A",   # Next photo
    6: "B",   # Previous photo
    16: "C",  # Stop / Pause / Resume slideshow
    24: "D",  # Clear screen to white & pause
}

display = auto()
WIDTH, HEIGHT = display.resolution  # (800, 480)

state = {
    "paused": False,
    "action": "next",
    "lock": threading.Lock(),
    "event": threading.Event(),
}

def load_settings() -> dict:
    if not SETTINGS_FILE.exists():
        return {
            "slideshow": dict(FALLBACK_SLIDESHOW),
            "defaults": dict(FALLBACK_DEFAULTS),
            "overrides": {},
        }
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        slideshow = {**FALLBACK_SLIDESHOW, **data.get("slideshow", {})}
        defaults = {**FALLBACK_DEFAULTS, **data.get("defaults", {})}
        return {
            "slideshow": slideshow,
            "defaults": defaults,
            "overrides": data.get("overrides", {}),
        }
    except Exception as exc:
        print(f"[Warning] Failed to parse settings.json ({exc}); using fallback defaults.")
        return {
            "slideshow": dict(FALLBACK_SLIDESHOW),
            "defaults": dict(FALLBACK_DEFAULTS),
            "overrides": {},
        }

def get_photo_params(filename: str, settings: dict) -> dict:
    override = settings["overrides"].get(filename, {})
    return {**settings["defaults"], **override}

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

def prepare_image(path: Path, params: dict) -> Image.Image:
    bg = tuple(params["bg_color"][:3])

    if path.suffix.lower() == ".svg":
        png_bytes = cairosvg.svg2png(
            url=str(path),
            output_width=WIDTH,
            output_height=HEIGHT,
        )
        with Image.open(io.BytesIO(png_bytes)) as rendered:
            rendered = rendered.convert("RGBA")
            canvas = Image.new("RGBA", (WIDTH, HEIGHT), (*bg, 255))
            x = (WIDTH - rendered.width) // 2
            y = (HEIGHT - rendered.height) // 2
            canvas.paste(rendered, (x, y), rendered)
            return canvas.convert("RGB")

    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        mode = params["fit_mode"]

        if mode == "contain":
            fitted = ImageOps.contain(img, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (WIDTH, HEIGHT), bg)
            x = (WIDTH - fitted.width) // 2
            y = (HEIGHT - fitted.height) // 2
            canvas.paste(fitted, (x, y))
            img = canvas
        elif mode == "stretch":
            img = img.resize((WIDTH, HEIGHT), resample=Image.Resampling.LANCZOS)
        else:
            cx, cy = params["centering"][:2]
            img = ImageOps.fit(
                img,
                (WIDTH, HEIGHT),
                method=Image.Resampling.LANCZOS,
                centering=(float(cx), float(cy)),
            )

        if params["color_boost"] != 1.0:
            img = ImageEnhance.Color(img).enhance(float(params["color_boost"]))
        if params["contrast"] != 1.0:
            img = ImageEnhance.Contrast(img).enhance(float(params["contrast"]))
        return img

def show_image(img: Image.Image, saturation: float):
    try:
        display.set_image(img, saturation=float(saturation))
    except TypeError:
        display.set_image(img)
    display.show()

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
                            # Wake the wait loop so updated interval_seconds applies immediately
                            state["action"] = "resume"
                            state["event"].set()
                    elif btn == "D":
                        print("[Button D] Clearing screen to white & pausing")
                        state["action"] = "clear"
                        state["event"].set()

def main():
    threading.Thread(target=button_listener, daemon=True).start()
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

        print(
            f"Displaying [{idx % len(photos) + 1}/{len(photos)}]: {current_photo.name} "
            f"(interval={interval}s, fit={params['fit_mode']}, sat={params['saturation']}, "
            f"boost={params['color_boost']}, contrast={params['contrast']})"
        )
        img = prepare_image(current_photo, params)
        show_image(img, params["saturation"])

        while True:
            settings = load_settings()
            interval = max(5, int(settings["slideshow"]["interval_seconds"]))
            triggered = state["event"].wait(timeout=interval)

            with state["lock"]:
                state["event"].clear()
                action = state["action"]
                state["action"] = "next"
                paused = state["paused"]

            if triggered:
                if action == "clear":
                    blank = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
                    show_image(blank, 0.5)
                    with state["lock"]:
                        state["paused"] = True
                    continue
                elif action == "resume":
                    # Stay on current photo and restart timer with current interval
                    continue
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
