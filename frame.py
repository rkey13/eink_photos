#!/usr/bin/env python3
import io
import os
import time
import random
import threading
from pathlib import Path
import cairosvg
from PIL import Image, ImageOps, ImageEnhance
from inky.auto import auto
import gpiod
from gpiod.line import Direction, Edge

# Configuration
PHOTO_DIR = Path.home() / "pictureframe" / "photos"
INTERVAL_SECONDS = 3600       # Change photo every 1 hour (3600s)
SATURATION = 0.6              # Spectra 6 dithering saturation (0.5 - 0.8 works best)
COLOR_BOOST = 1.25            # Pre-boost saturation slightly for e-ink pigments
SHUFFLE = True
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".svg"}

# Inky Impression rear buttons (BCM pin numbers)
BUTTONS = {
    5: "A",   # Next
    6: "B",   # Previous
    16: "C",  # Pause / Resume
    24: "D",  # Clear to white
}

display = auto()
WIDTH, HEIGHT = display.resolution  # (800, 480)

state = {
    "index": 0,
    "paused": False,
    "action": "next",
    "lock": threading.Lock(),
    "event": threading.Event(),
}

def get_photos():
    if not PHOTO_DIR.exists():
        return []
    files = [
        p for p in sorted(PHOTO_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in VALID_EXTS
    ]
    if SHUFFLE:
        random.shuffle(files)
    return files

def prepare_image(path: Path) -> Image.Image:
    if path.suffix.lower() == ".svg":
        # Render SVG at native display resolution with transparent background
        png_bytes = cairosvg.svg2png(
            url=str(path),
            output_width=WIDTH,
            output_height=HEIGHT,
        )
        with Image.open(io.BytesIO(png_bytes)) as rendered:
            rendered = rendered.convert("RGBA")
            # Composite onto a crisp white canvas in case SVG has transparency
            canvas = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, 255))
            # Center if SVG aspect ratio differs from 5:3
            x = (WIDTH - rendered.width) // 2
            y = (HEIGHT - rendered.height) // 2
            canvas.paste(rendered, (x, y), rendered)
            return canvas.convert("RGB")

    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img = ImageOps.fit(img, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        img = ImageEnhance.Color(img).enhance(COLOR_BOOST)
        img = ImageEnhance.Contrast(img).enhance(1.08)
        return img

def show_image(img: Image.Image):
    try:
        display.set_image(img, saturation=SATURATION)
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
                        print(f"[Button C] Paused = {state['paused']}")
                    elif btn == "D":
                        print("[Button D] Clearing screen to white")
                        state["action"] = "clear"
                        state["event"].set()

def main():
    threading.Thread(target=button_listener, daemon=True).start()
    photos = get_photos()
    idx = 0

    while True:
        if not photos:
            print(f"No photos found in {PHOTO_DIR}. Waiting 30s...")
            time.sleep(30)
            photos = get_photos()
            continue

        current_photo = photos[idx % len(photos)]
        print(f"Displaying [{idx % len(photos) + 1}/{len(photos)}]: {current_photo.name}")
        img = prepare_image(current_photo)
        show_image(img)

        while True:
            triggered = state["event"].wait(timeout=INTERVAL_SECONDS)
            with state["lock"]:
                state["event"].clear()
                action = state["action"]
                state["action"] = "next"
                paused = state["paused"]

            if triggered:
                if action == "clear":
                    blank = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
                    show_image(blank)
                    state["paused"] = True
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
                        photos = get_photos()
                        idx = 0
                    break

if __name__ == "__main__":
    main()
