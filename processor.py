import io
import json
from pathlib import Path
import cairosvg
from PIL import Image, ImageOps, ImageEnhance, ImageFilter, ImageDraw

try:
    from inky.inky_e673 import SATURATED_PALETTE as INKY_SAT, DESATURATED_PALETTE as INKY_DESAT
except Exception:
    INKY_SAT = [
        (0, 0, 0),        # Black
        (255, 255, 255),  # White
        (255, 255, 0),    # Yellow
        (255, 0, 0),      # Red
        (0, 0, 255),      # Blue
        (0, 255, 0),      # Green
    ]
    INKY_DESAT = [
        (42, 42, 42),
        (255, 255, 255),
        (255, 245, 110),
        (235, 105, 105),
        (105, 135, 235),
        (110, 210, 125),
    ]

BASE_DIR = Path.home() / "pictureframe"
PHOTO_DIR = BASE_DIR / "photos"
SETTINGS_FILE = BASE_DIR / "settings.json"
WIDTH, HEIGHT = 800, 480
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".svg"}
VALID_ORIENTATIONS = {"horizontal", "horizontal_flipped", "vertical", "vertical_flipped"}

FALLBACK_SLIDESHOW = {
    "interval_seconds": 3600,
    "shuffle": True,
    "orientation": "horizontal",
}

FALLBACK_DEFAULTS = {
    "fit_mode": "crop",
    "centering": [0.5, 0.5],
    "rotate": 0,
    "flip_h": False,
    "flip_v": False,
    "saturation": 0.6,
    "brightness": 1.0,
    "color_boost": 1.25,
    "contrast": 1.08,
    "bg_color": [255, 255, 255],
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
        if slideshow.get("orientation") not in VALID_ORIENTATIONS:
            slideshow["orientation"] = "horizontal"
        return {
            "slideshow": slideshow,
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

def get_logical_size(orientation: str) -> tuple[int, int]:
    if orientation in ("vertical", "vertical_flipped"):
        return (HEIGHT, WIDTH)  # (480, 800)
    return (WIDTH, HEIGHT)      # (800, 480)

def rotate_for_display(img: Image.Image, orientation: str) -> Image.Image:
    """Rotate logical canvas back to physical 800x480 panel buffer."""
    if orientation == "horizontal_flipped":
        return img.rotate(180)
    if orientation == "vertical":
        return img.rotate(90, expand=True)
    if orientation == "vertical_flipped":
        return img.rotate(270, expand=True)
    return img

def get_photo_params(filename: str, settings: dict | None = None) -> dict:
    settings = settings or load_settings()
    override = settings["overrides"].get(filename, {})
    return {**settings["defaults"], **override}

def apply_image_transforms(img: Image.Image, params: dict) -> Image.Image:
    """Apply per-image clockwise rotation and horizontal/vertical flips."""
    deg = int(params.get("rotate", 0)) % 360
    if deg == 90:
        img = img.transpose(Image.Transpose.ROTATE_270)
    elif deg == 180:
        img = img.transpose(Image.Transpose.ROTATE_180)
    elif deg == 270:
        img = img.transpose(Image.Transpose.ROTATE_90)

    if bool(params.get("flip_h", False)):
        img = ImageOps.mirror(img)
    if bool(params.get("flip_v", False)):
        img = ImageOps.flip(img)
    return img

def _build_feathered_mask(fw: int, fh: int, target_w: int, target_h: int, feather: int = 16) -> Image.Image:
    mask = Image.new("L", (fw, fh), 255)
    draw = ImageDraw.Draw(mask)
    if fw < target_w:
        for i in range(feather):
            alpha = int(255 * ((i + 1) / feather))
            draw.line([(i, 0), (i, fh - 1)], fill=alpha)
            draw.line([(fw - 1 - i, 0), (fw - 1 - i, fh - 1)], fill=alpha)
    if fh < target_h:
        for i in range(feather):
            alpha = int(255 * ((i + 1) / feather))
            draw.line([(0, i), (fw - 1, i)], fill=alpha)
            draw.line([(0, fh - 1 - i), (fw - 1, fh - 1 - i)], fill=alpha)
    return mask

def _compose_blur_fill(img: Image.Image, target_size: tuple[int, int], centering: tuple[float, float]) -> Image.Image:
    target_w, target_h = target_size
    bg = ImageOps.fit(
        img,
        target_size,
        method=Image.Resampling.LANCZOS,
        centering=centering,
    )
    bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
    bg = ImageEnhance.Contrast(bg).enhance(0.88)

    fitted = ImageOps.contain(img, target_size, method=Image.Resampling.LANCZOS)
    x = (target_w - fitted.width) // 2
    y = (target_h - fitted.height) // 2

    mask = _build_feathered_mask(fitted.width, fitted.height, target_w, target_h, feather=16)
    bg.paste(fitted, (x, y), mask)
    return bg

def prepare_image(path: Path, params: dict, orientation: str = "horizontal") -> Image.Image:
    bg = tuple(int(c) for c in params.get("bg_color", [255, 255, 255])[:3])
    target_size = get_logical_size(orientation)
    target_w, target_h = target_size

    if path.suffix.lower() == ".svg":
        deg = int(params.get("rotate", 0)) % 360
        render_w, render_h = (target_h, target_w) if deg in (90, 270) else (target_w, target_h)
        png_bytes = cairosvg.svg2png(
            url=str(path),
            output_width=render_w,
            output_height=render_h,
        )
        with Image.open(io.BytesIO(png_bytes)) as rendered:
            rendered = apply_image_transforms(rendered.convert("RGBA"), params)
            canvas = Image.new("RGBA", target_size, (*bg, 255))
            x = (target_w - rendered.width) // 2
            y = (target_h - rendered.height) // 2
            canvas.paste(rendered, (x, y), rendered)
            return canvas.convert("RGB")

    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img = apply_image_transforms(img, params)

        mode = params.get("fit_mode", "crop")
        cx, cy = params.get("centering", [0.5, 0.5])[:2]
        centering = (float(cx), float(cy))

        if mode == "blur_fill":
            img = _compose_blur_fill(img, target_size, centering)
        elif mode == "contain":
            fitted = ImageOps.contain(img, target_size, method=Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", target_size, bg)
            x = (target_w - fitted.width) // 2
            y = (target_h - fitted.height) // 2
            canvas.paste(fitted, (x, y))
            img = canvas
        elif mode == "stretch":
            img = img.resize(target_size, resample=Image.Resampling.LANCZOS)
        else:
            img = ImageOps.fit(
                img,
                target_size,
                method=Image.Resampling.LANCZOS,
                centering=centering,
            )

        brightness = float(params.get("brightness", 1.0))
        color_boost = float(params.get("color_boost", 1.25))
        contrast = float(params.get("contrast", 1.08))
        if brightness != 1.0:
            img = ImageEnhance.Brightness(img).enhance(brightness)
        if color_boost != 1.0:
            img = ImageEnhance.Color(img).enhance(color_boost)
        if contrast != 1.0:
            img = ImageEnhance.Contrast(img).enhance(contrast)
        return img

def _build_quantize_palette(saturation: float) -> list[int]:
    sat = max(0.0, min(1.0, float(saturation)))
    colors = []
    for (r1, g1, b1), (r2, g2, b2) in zip(INKY_DESAT, INKY_SAT):
        r = int(r1 + (r2 - r1) * sat)
        g = int(g1 + (g2 - g1) * sat)
        b = int(b1 + (b2 - b1) * sat)
        colors.extend([r, g, b])
    colors.extend([255, 255, 255] * (256 - len(INKY_SAT)))
    return colors

def _reflective_display_palette() -> list[int]:
    physical_colors = [
        (38, 38, 36),      # Reflective charcoal black
        (244, 243, 238),   # Paper white
        (246, 224, 52),    # Spectra 6 Yellow
        (216, 62, 54),     # Spectra 6 Red
        (56, 98, 198),     # Spectra 6 Blue
        (68, 168, 92),     # Spectra 6 Green
    ]
    colors = []
    for r, g, b in physical_colors:
        colors.extend([r, g, b])
    colors.extend([244, 243, 238] * (256 - len(physical_colors)))
    return colors

def simulate_spectra6(prepared_img: Image.Image, saturation: float) -> Image.Image:
    quant_pal = Image.new("P", (1, 1))
    quant_pal.putpalette(_build_quantize_palette(saturation))
    dithered = prepared_img.quantize(palette=quant_pal, dither=Image.Dither.FLOYDSTEINBERG)

    dithered.putpalette(_reflective_display_palette())
    sim = dithered.convert("RGB")
    sim = ImageEnhance.Brightness(sim).enhance(1.06)
    return sim
