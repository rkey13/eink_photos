import numpy as np
#!/usr/bin/env python3
import io
import json
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

BASE_DIR = Path.home() / "pictureframe"
PHOTO_DIR = BASE_DIR / "photos"
SETTINGS_FILE = BASE_DIR / "settings.json"

WIDTH, HEIGHT = 800, 480
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".svg"}
VALID_ORIENTATIONS = {"horizontal", "horizontal_flipped", "vertical", "vertical_flipped"}
ALL_PHOTOS_KEY = "__all__"

SPECTRA6_PALETTE = [
    (22, 22, 24),       # Black
    (242, 242, 238),    # White
    (230, 195, 25),     # Yellow
    (185, 32, 32),      # Red
    (24, 62, 168),      # Blue
    (28, 128, 56),      # Green
]

DEFAULT_SETTINGS = {
    "slideshow": {
        "interval_seconds": 3600,
        "shuffle": True,
        "orientation": "horizontal",
        "active_slideshow": "Default",
        "schedule_enabled": False,
        "quiet_hours_enabled": False,
        "quiet_start": "23:00",
        "quiet_end": "07:00",
        "quiet_clear_screen": False,
    },
    "slideshows": {
        "Default": []
    },
    "schedules": [],
    "defaults": {
        "description": "",
        "fit_mode": "crop",
        "centering": [0.5, 0.5],
        "rotate": 0,
        "flip_h": False,
        "flip_v": False,
        "brightness": 0.97,
        "saturation": 0.85,
        "color_boost": 1.35,
        "pigments": {"red": 1.0, "yellow": 1.0, "green": 1.0, "blue": 1.0, "black": 1.0, "white": 1.0},
        "contrast": 1.08,
        "bg_color": [255, 255, 255],
        "pigments": {"red": 1.0, "yellow": 1.0, "green": 1.0, "blue": 1.0, "black": 1.0, "white": 1.0},
    },
    "overrides": {},
}

def list_all_library_photos() -> list[str]:
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(
        p.name for p in PHOTO_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in VALID_EXTS
    )

def load_settings() -> dict:
    if not SETTINGS_FILE.exists():
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["slideshows"]["Default"] = list_all_library_photos()
        save_settings(data)
        return data
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return json.loads(json.dumps(DEFAULT_SETTINGS))

    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    merged["slideshow"].update(data.get("slideshow", {}))
    if merged["slideshow"].get("orientation") not in VALID_ORIENTATIONS:
        merged["slideshow"]["orientation"] = "horizontal"
    merged["defaults"].update(data.get("defaults", {}))
    merged["overrides"] = data.get("overrides", {})
    merged["schedules"] = data.get("schedules", [])

    if isinstance(data.get("slideshows"), dict) and data["slideshows"]:
        merged["slideshows"] = data["slideshows"]
    else:
        merged["slideshows"] = {"Default": list_all_library_photos()}

    active = merged["slideshow"].get("active_slideshow", "Default")
    if active != ALL_PHOTOS_KEY and active not in merged["slideshows"]:
        merged["slideshow"]["active_slideshow"] = next(iter(merged["slideshows"].keys()))
    return merged

def save_settings(data: dict):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)

def _parse_hhmm(val: str) -> int | None:
    try:
        h, m = map(int, val.strip().split(":"))
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except Exception:
        pass
    return None

def is_quiet_hours(settings: dict, now: datetime | None = None) -> bool:
    s = settings.get("slideshow", {})
    if not s.get("quiet_hours_enabled"):
        return False
    now = now or datetime.now()
    cur_min = now.hour * 60 + now.minute
    start_min = _parse_hhmm(s.get("quiet_start", "23:00"))
    end_min = _parse_hhmm(s.get("quiet_end", "07:00"))
    if start_min is None or end_min is None or start_min == end_min:
        return False
    if start_min < end_min:
        return start_min <= cur_min < end_min
    return cur_min >= start_min or cur_min < end_min

def resolve_active_slideshow(settings: dict, now: datetime | None = None) -> tuple[str, str]:
    now = now or datetime.now()
    if settings["slideshow"].get("schedule_enabled"):
        weekday = now.weekday()
        cur_min = now.hour * 60 + now.minute
        for rule in settings.get("schedules", []):
            if not rule.get("enabled", True):
                continue
            days = rule.get("days", [0, 1, 2, 3, 4, 5, 6])
            if weekday not in days:
                continue
            start_min = _parse_hhmm(rule.get("start", ""))
            end_min = _parse_hhmm(rule.get("end", ""))
            if start_min is None or end_min is None:
                continue
            in_window = (
                (start_min <= cur_min < end_min)
                if start_min <= end_min
                else (cur_min >= start_min or cur_min < end_min)
            )
            target = rule.get("slideshow", "")
            if in_window and (target == ALL_PHOTOS_KEY or target in settings["slideshows"]):
                return target, f"scheduled ({rule.get('start')}-{rule.get('end')})"
    return settings["slideshow"].get("active_slideshow", "Default"), "manual"

def get_slideshow_photos(settings: dict, slideshow_name: str) -> list[Path]:
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    if slideshow_name == ALL_PHOTOS_KEY:
        return sorted(
            p for p in PHOTO_DIR.iterdir()
            if p.is_file() and p.suffix.lower() in VALID_EXTS
        )
    names = settings.get("slideshows", {}).get(slideshow_name, [])
    result = []
    for name in names:
        p = PHOTO_DIR / Path(name).name
        if p.is_file() and p.suffix.lower() in VALID_EXTS:
            result.append(p)
    return result

def get_photo_params(filename: str, settings: dict | None = None) -> dict:
    settings = settings or load_settings()
    params = dict(settings["defaults"])
    params.update(settings.get("overrides", {}).get(filename, {}))
    return params

def target_canvas_size(orientation: str) -> tuple[int, int]:
    if orientation in ("vertical", "vertical_flipped"):
        return (HEIGHT, WIDTH)  # 480 x 800
    return (WIDTH, HEIGHT)      # 800 x 480

def rotate_for_display(img: Image.Image, orientation: str) -> Image.Image:
    if orientation == "horizontal_flipped":
        return img.rotate(180)
    if orientation == "vertical":
        return img.rotate(270, expand=True)
    if orientation == "vertical_flipped":
        return img.rotate(90, expand=True)
    return img

def apply_image_transforms(img: Image.Image, params: dict) -> Image.Image:
    if params.get("flip_h"):
        img = ImageOps.mirror(img)
    if params.get("flip_v"):
        img = ImageOps.flip(img)
    deg = int(params.get("rotate", 0)) % 360
    if deg == 90:
        img = img.rotate(270, expand=True)
    elif deg == 180:
        img = img.rotate(180)
    elif deg == 270:
        img = img.rotate(90, expand=True)
    return img

def _composite_alpha_to_rgb(img: Image.Image, bg_color: tuple[int, int, int]) -> Image.Image:
    if img.mode in ("RGBA", "LA") or ("transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (*bg_color, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return img.convert("RGB")

def rasterize_svg(path: Path, target_w: int, target_h: int, bg_color: tuple[int, int, int]) -> Image.Image:
    bg_hex = "#{:02x}{:02x}{:02x}".format(*bg_color)
    cache_dir = BASE_DIR / ".thumbs"
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_bg = bg_hex.lstrip("#")
    cached_png = cache_dir / f"svg_{path.stem}_{target_w}x{target_h}_{safe_bg}.png"

    if not cached_png.exists() or cached_png.stat().st_mtime < path.stat().st_mtime:
        tmp_path = cached_png.with_suffix(".tmp.png")
        try:
            subprocess.run(
                [
                    "rsvg-convert",
                    "-w", str(target_w),
                    "-h", str(target_h),
                    "--keep-aspect-ratio",
                    "--background-color", bg_hex,
                    str(path),
                    "-o", str(tmp_path),
                ],
                check=True,
                timeout=30,
            )
            os.replace(tmp_path, cached_png)
        except Exception as exc:
            print(f"[SVG Rasterize Error] {path.name}: {exc}")
            fallback = Image.new("RGB", (target_w, target_h), bg_color)
            return fallback
        finally:
            tmp_path.unlink(missing_ok=True)

    with Image.open(cached_png) as rendered:
        return rendered.convert("RGB")

def load_source_image(path: Path, target_w: int, target_h: int, bg_color: tuple[int, int, int]) -> Image.Image:
    if path.suffix.lower() == ".svg":
        return rasterize_svg(path, target_w, target_h, bg_color)
    with Image.open(path) as img:
        if img.format == "JPEG":
            img.draft("RGB", (max(target_w, target_h) * 2, max(target_w, target_h) * 2))
        img = ImageOps.exif_transpose(img)
        img = _composite_alpha_to_rgb(img, bg_color)
        if max(img.size) > 1600:
            img.thumbnail((1600, 1600), Image.Resampling.BILINEAR)
        return img

def fit_blur_background(img: Image.Image, target_w: int, target_h: int, centering: tuple[float, float]) -> Image.Image:
    bg = ImageOps.fit(img, (target_w, target_h), Image.Resampling.LANCZOS, centering=centering)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=24))
    fg = ImageOps.contain(img, (target_w, target_h), Image.Resampling.LANCZOS)
    x = (target_w - fg.width) // 2
    y = (target_h - fg.height) // 2
    bg.paste(fg, (x, y))
    return bg


PIGMENT_KEYS = ("red", "yellow", "green", "blue", "black", "white")
PIGMENT_TARGETS = {
    "red": np.array([185.0, 32.0, 32.0], dtype=np.float32),
    "yellow": np.array([230.0, 195.0, 25.0], dtype=np.float32),
    "green": np.array([28.0, 128.0, 56.0], dtype=np.float32),
    "blue": np.array([24.0, 62.0, 168.0], dtype=np.float32),
    "black": np.array([22.0, 22.0, 24.0], dtype=np.float32),
    "white": np.array([242.0, 242.0, 238.0], dtype=np.float32),
}


def lift_pastel_chroma(img: Image.Image, strength: float = 0.42) -> Image.Image:
    """Deepen bright, low-to-mid saturation tints (like light blue skies/water)
    so Floyd-Steinberg dithering places dense ink dots instead of sparse speckles."""
    if strength <= 0.0:
        return img
    arr = np.asarray(img, dtype=np.float32) / 255.0
    cmax = arr.max(axis=-1, keepdims=True)
    cmin = arr.min(axis=-1, keepdims=True)
    chroma = cmax - cmin

    # Target bright pixels (cmax > 0.55) that have noticeable color (chroma > 0.04)
    # Neutral whites/grays (chroma <= 0.04) stay clean white.
    bright_mask = np.clip((cmax - 0.50) / 0.50, 0.0, 1.0)
    color_mask = np.clip((chroma - 0.04) / 0.25, 0.0, 1.0)
    mask = bright_mask * color_mask * strength

    # Pull non-dominant channels down slightly and deepen highlight luminance
    # so pale blue/cyan/pink shifts into a richer ink-dithering zone.
    lum = arr.mean(axis=-1, keepdims=True)
    boosted = lum + (arr - lum) * (1.0 + 0.85 * mask)
    boosted -= mask * 0.14 * cmax
    return Image.fromarray(np.clip(boosted * 255.0, 0.0, 255.0).astype(np.uint8), mode="RGB")

def apply_pigment_adjustments(img: Image.Image, params: dict) -> Image.Image:
    pigments = params.get("pigments") or {}
    gains = {k: float(pigments.get(k, params.get(f"pigment_{k}", 1.0))) for k in PIGMENT_KEYS}
    if all(abs(g - 1.0) < 1e-3 for g in gains.values()):
        return img

    arr = np.asarray(img, dtype=np.float32)
    out = arr.copy()
    max_dist = 441.67294  # sqrt(255^2 * 3)

    for key, gain in gains.items():
        if abs(gain - 1.0) < 1e-3:
            continue
        target = PIGMENT_TARGETS[key]
        dist = np.linalg.norm(arr - target, axis=-1, keepdims=True)
        weight = np.clip(1.0 - (dist / max_dist), 0.0, 1.0) ** 1.5
        strength = (gain - 1.0) * 0.65
        out += (target - arr) * weight * strength

    return Image.fromarray(np.clip(out, 0.0, 255.0).astype(np.uint8), mode="RGB")

def prepare_image(path: Path, params: dict | None = None, orientation: str = "horizontal") -> Image.Image:
    params = params or get_photo_params(path.name)
    target_w, target_h = target_canvas_size(orientation)
    mode = params.get("fit_mode", "crop")
    centering = tuple(params.get("centering", [0.5, 0.5]))
    bg_color = tuple(params.get("bg_color", [255, 255, 255]))

    img = load_source_image(path, target_w, target_h, bg_color)
    img = apply_image_transforms(img, params)

    if mode == "contain":
        canvas = ImageOps.pad(img, (target_w, target_h), Image.Resampling.LANCZOS, color=bg_color, centering=centering)
    elif mode == "blur_fill":
        canvas = fit_blur_background(img, target_w, target_h, centering)
    elif mode == "stretch":
        canvas = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    else:
        canvas = ImageOps.fit(img, (target_w, target_h), Image.Resampling.LANCZOS, centering=centering)

    brightness = float(params.get("brightness", 1.0))
    if brightness != 1.0:
        canvas = ImageEnhance.Brightness(canvas).enhance(brightness)

    color_boost = float(params.get("color_boost", 1.25))
    if color_boost != 1.0:
        canvas = ImageEnhance.Color(canvas).enhance(color_boost)

    contrast = float(params.get("contrast", 1.08))
    if contrast != 1.0:
        canvas = ImageEnhance.Contrast(canvas).enhance(contrast)

    pastel_lift = float(params.get("pastel_lift", 0.42))
    canvas = lift_pastel_chroma(canvas, pastel_lift)

    canvas = apply_pigment_adjustments(canvas, params)
    return canvas

def simulate_spectra6(img: Image.Image, saturation: float = 0.6) -> Image.Image:
    pal_img = Image.new("P", (1, 1))
    flat_pal = []
    for r, g, b in SPECTRA6_PALETTE:
        flat_pal.extend([r, g, b])
    flat_pal.extend([0, 0, 0] * (256 - len(SPECTRA6_PALETTE)))
    pal_img.putpalette(flat_pal)

    sat = max(0.0, min(1.5, float(saturation)))
    if abs(sat - 1.0) > 1e-3:
        img = ImageEnhance.Color(img).enhance(0.75 + 0.35 * sat)

    return img.quantize(palette=pal_img, dither=Image.Dither.FLOYDSTEINBERG).convert("RGB")
