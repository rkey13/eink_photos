import io
import json
from pathlib import Path
import cairosvg
from PIL import Image, ImageOps, ImageEnhance

BASE_DIR = Path.home() / "pictureframe"
PHOTO_DIR = BASE_DIR / "photos"
SETTINGS_FILE = BASE_DIR / "settings.json"
WIDTH, HEIGHT = 800, 480
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".svg"}

FALLBACK_SLIDESHOW = {
    "interval_seconds": 3600,
    "shuffle": True,
}

FALLBACK_DEFAULTS = {
    "fit_mode": "crop",
    "centering": [0.5, 0.5],
    "saturation": 0.6,
    "color_boost": 1.25,
    "contrast": 1.08,
    "bg_color": [255, 255, 255],
}

# Spectra 6 native pigments (saturated & desaturated white-mixed endpoints)
SPECTRA6_SAT = [
    (0, 0, 0),        # Black
    (255, 255, 255),  # White
    (210, 30, 30),    # Red
    (30, 150, 55),    # Green
    (30, 65, 190),    # Blue
    (240, 215, 25),   # Yellow
]
SPECTRA6_DESAT = [
    (60, 60, 60),
    (255, 255, 255),
    (225, 145, 145),
    (150, 200, 160),
    (150, 165, 220),
    (245, 235, 150),
]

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
        return {
            "slideshow": {**FALLBACK_SLIDESHOW, **data.get("slideshow", {})},
            "defaults": {**FALLBACK_DEFAULTS, **data.get("defaults", {})},
            "overrides": data.get("overrides", {}),
        }
    except Exception:
        return {
            "slideshow": dict(FALLBACK_SLIDESHOW),
            "defaults": dict(FALLBACK_DEFAULTS),
            "overrides": {},
        }

def save_settings(data: dict):
    ordered = {
        "slideshow": data.get("slideshow", dict(FALLBACK_SLIDESHOW)),
        "defaults": data.get("defaults", dict(FALLBACK_DEFAULTS)),
        "overrides": data.get("overrides", {}),
    }
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(ordered, f, indent=2)

def get_photo_params(filename: str, settings: dict | None = None) -> dict:
    settings = settings or load_settings()
    override = settings["overrides"].get(filename, {})
    return {**settings["defaults"], **override}

def prepare_image(path: Path, params: dict) -> Image.Image:
    bg = tuple(int(c) for c in params.get("bg_color", [255, 255, 255])[:3])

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
        mode = params.get("fit_mode", "crop")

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
            cx, cy = params.get("centering", [0.5, 0.5])[:2]
            img = ImageOps.fit(
                img,
                (WIDTH, HEIGHT),
                method=Image.Resampling.LANCZOS,
                centering=(float(cx), float(cy)),
            )

        color_boost = float(params.get("color_boost", 1.25))
        contrast = float(params.get("contrast", 1.08))
        if color_boost != 1.0:
            img = ImageEnhance.Color(img).enhance(color_boost)
        if contrast != 1.0:
            img = ImageEnhance.Contrast(img).enhance(contrast)
        return img

def simulate_spectra6(prepared_img: Image.Image, saturation: float) -> Image.Image:
    sat = max(0.0, min(1.0, float(saturation)))
    palette_colors = []
    for (r1, g1, b1), (r2, g2, b2) in zip(SPECTRA6_DESAT, SPECTRA6_SAT):
        r = int(r1 + (r2 - r1) * sat)
        g = int(g1 + (g2 - g1) * sat)
        b = int(b1 + (b2 - b1) * sat)
        palette_colors.extend([r, g, b])

    # Pad palette to 256 RGB entries (768 ints) required by Pillow
    palette_colors.extend([255, 255, 255] * (256 - len(SPECTRA6_SAT)))
    pal_img = Image.new("P", (1, 1))
    pal_img.putpalette(palette_colors)

    dithered = prepared_img.quantize(palette=pal_img, dither=Image.Dither.FLOYDSTEINBERG)
    return dithered.convert("RGB")
