#!/usr/bin/env python3
import io
from pathlib import Path
from flask import (
    Flask,
    request,
    jsonify,
    send_from_directory,
    send_file,
    render_template_string,
    abort,
)
from werkzeug.utils import secure_filename
from PIL import Image, ImageOps
from processor import (
    BASE_DIR,
    PHOTO_DIR,
    VALID_EXTS,
    VALID_ORIENTATIONS,
    load_settings,
    save_settings,
    apply_image_transforms,
    prepare_image,
    simulate_spectra6,
)

TRIGGER_FILE = BASE_DIR / ".show_now"
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Inky Impression 7.3" Studio</title>
<style>
  :root { --bg: #121417; --panel: #1b1f24; --border: #2c323b; --text: #e6edf3; --muted: #8b949e; --accent: #3b82f6; --green: #22c55e; --red: #ef4444; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 1rem; padding: 0.9rem 1.4rem; background: var(--panel); border-bottom: 1px solid var(--border); }
  header h1 { margin: 0; font-size: 1.15rem; }
  .global-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem; font-size: 0.9rem; }
  input[type="number"], select, input[type="color"] { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 0.35rem 0.55rem; }
  button { background: var(--accent); color: #fff; border: none; border-radius: 6px; padding: 0.45rem 0.85rem; font-weight: 600; cursor: pointer; font-size: 0.88rem; }
  button:hover { filter: brightness(1.1); }
  button.secondary { background: #2c323b; }
  button.green { background: var(--green); color: #081c0f; }
  button.red { background: var(--red); }
  .layout { display: grid; grid-template-columns: 270px 1fr; min-height: calc(100vh - 60px); }
  @media (max-width: 900px) { .layout { grid-template-columns: 1fr; } }
  .sidebar { background: var(--panel); border-right: 1px solid var(--border); padding: 1rem; display: flex; flex-direction: column; gap: 0.8rem; }
  .upload-box { border: 1px dashed var(--border); border-radius: 8px; padding: 0.75rem; text-align: center; }
  .photo-list { display: flex; flex-direction: column; gap: 0.45rem; overflow-y: auto; max-height: 72vh; }
  .photo-item { display: flex; align-items: center; gap: 0.6rem; padding: 0.45rem; border-radius: 6px; cursor: pointer; border: 1px solid transparent; }
  .photo-item:hover { background: #232830; }
  .photo-item.active { background: #232c3d; border-color: var(--accent); }
  .photo-item img { width: 52px; height: 34px; object-fit: cover; border-radius: 4px; background: #000; }
  .photo-item span { font-size: 0.85rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .badge { font-size: 0.7rem; background: #2c323b; padding: 1px 5px; border-radius: 4px; color: var(--muted); margin-left: auto; }
  .main { padding: 1.25rem; display: flex; flex-direction: column; gap: 1.25rem; }
  .previews { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 1.25rem; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1rem; }
  .card h3 { margin: 0 0 0.75rem 0; font-size: 0.95rem; color: var(--muted); display: flex; justify-content: space-between; }
  .orig-wrap { position: relative; display: inline-block; max-width: 100%; background: #000; border-radius: 6px; overflow: hidden; }
  .orig-wrap img { display: block; max-width: 100%; max-height: 360px; }
  .crop-box { position: absolute; border: 2px dashed #facc15; box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.52); pointer-events: none; }
  .eink-img { max-width: 100%; max-height: 380px; border-radius: 6px; border: 4px solid #e5e7eb; background: #fff; display: block; margin: 0 auto; }
  .controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 1rem; }
  .control-group { display: flex; flex-direction: column; gap: 0.35rem; font-size: 0.86rem; }
  .control-group label { display: flex; justify-content: space-between; color: var(--muted); }
  .control-group label b { color: var(--text); }
  .flip-row { display: flex; gap: 0.9rem; align-items: center; padding-top: 0.25rem; }
  .flip-row label { color: var(--text); cursor: pointer; display: flex; align-items: center; gap: 0.35rem; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.65rem; margin-top: 1rem; padding-top: 1rem; border-top: 1px solid var(--border); }
  .toast { position: fixed; bottom: 1.2rem; right: 1.2rem; background: #1f2937; border: 1px solid var(--accent); padding: 0.65rem 1rem; border-radius: 8px; font-size: 0.88rem; display: none; z-index: 50; }
</style>
</head>
<body>
<header>
  <h1>Inky Impression 7.3" Studio (Spectra 6)</h1>
  <div class="global-bar">
    <label>Orientation
      <select id="orientationInput" onchange="onOrientationChange()">
        <option value="horizontal">Horizontal (800×480)</option>
        <option value="horizontal_flipped">Horizontal Flipped (180°)</option>
        <option value="vertical">Vertical (480×800)</option>
        <option value="vertical_flipped">Vertical Flipped (480×800)</option>
      </select>
    </label>
    <label>Change every <input type="number" id="intervalInput" min="5" style="width:80px"> sec</label>
    <label><input type="checkbox" id="shuffleInput"> Shuffle</label>
    <button class="secondary" onclick="saveGlobal()">Save Slideshow</button>
  </div>
</header>

<div class="layout">
  <aside class="sidebar">
    <div class="upload-box">
      <input type="file" id="fileUpload" multiple accept=".jpg,.jpeg,.png,.webp,.bmp,.svg" style="display:none" onchange="uploadFiles(this.files)">
      <button style="width:100%" onclick="document.getElementById('fileUpload').click()">+ Upload Photos / SVGs</button>
    </div>
    <div class="photo-list" id="photoList"></div>
  </aside>

  <main class="main" id="editorMain" style="display:none">
    <div class="previews">
      <div class="card">
        <h3><span>Source Image &amp; Crop Window</span><span id="origDims"></span></h3>
        <div style="text-align:center">
          <div class="orig-wrap" id="origWrap">
            <img id="origImg" onload="updateCropOverlay()">
            <div class="crop-box" id="cropBox"></div>
          </div>
        </div>
      </div>

      <div class="card">
        <h3><span>Simulated Spectra 6 E-Ink</span><span id="simDims">800×480</span></h3>
        <img class="eink-img" id="simImg">
      </div>
    </div>

    <div class="card">
      <h3><span>Per-Image Display Configuration: <strong id="activeFilename" style="color:var(--text)"></strong></span></h3>
      <div class="controls">
        <div class="control-group">
          <label><span>Scaling / Fit Mode</span></label>
          <select id="fitMode" onchange="onControlChange()">
            <option value="crop">Crop to Fill</option>
            <option value="blur_fill">Shrink to Fit (Blend Background)</option>
            <option value="contain">Shrink to Fit (Solid Letterbox)</option>
            <option value="stretch">Stretch to Fill</option>
          </select>
        </div>

        <div class="control-group">
          <label><span>Rotate Image</span></label>
          <select id="rotateDeg" onchange="onTransformChange()">
            <option value="0">0° (Normal)</option>
            <option value="90">90° Clockwise</option>
            <option value="180">180° Upside Down</option>
            <option value="270">270° Counter-Clockwise</option>
          </select>
        </div>

        <div class="control-group">
          <label><span>Flip / Mirror Image</span></label>
          <div class="flip-row">
            <label><input type="checkbox" id="flipH" onchange="onTransformChange()"> Flip Horizontal</label>
            <label><input type="checkbox" id="flipV" onchange="onTransformChange()"> Flip Vertical</label>
          </div>
        </div>

        <div class="control-group">
          <label><span>Horizontal Crop Center (X)</span><b id="cxVal">0.50</b></label>
          <input type="range" id="cx" min="0" max="1" step="0.05" value="0.5" oninput="onControlChange()">
        </div>

        <div class="control-group">
          <label><span>Vertical Crop Center (Y)</span><b id="cyVal">0.50</b></label>
          <input type="range" id="cy" min="0" max="1" step="0.05" value="0.5" oninput="onControlChange()">
        </div>

        <div class="control-group">
          <label><span>Pre-Dither Brightness</span><b id="brightVal">1.00</b></label>
          <input type="range" id="brightness" min="0.25" max="1.8" step="0.05" value="1.0" oninput="onControlChange()">
        </div>

        <div class="control-group">
          <label><span>E-Ink Dither Saturation</span><b id="satVal">0.60</b></label>
          <input type="range" id="saturation" min="0" max="1" step="0.05" value="0.6" oninput="onControlChange()">
        </div>

        <div class="control-group">
          <label><span>Pre-Dither Color Boost</span><b id="boostVal">1.25</b></label>
          <input type="range" id="colorBoost" min="0.5" max="2.0" step="0.05" value="1.25" oninput="onControlChange()">
        </div>

        <div class="control-group">
          <label><span>Contrast</span><b id="contrastVal">1.08</b></label>
          <input type="range" id="contrast" min="0.6" max="1.8" step="0.04" value="1.08" oninput="onControlChange()">
        </div>

        <div class="control-group">
          <label><span>Letterbox Mat Color</span></label>
          <input type="color" id="bgColor" value="#ffffff" onchange="onControlChange()">
        </div>
      </div>

      <div class="actions">
        <button onclick="saveCurrentPhoto()">Save Image Config</button>
        <button class="green" onclick="pushNow()">Display on Frame Now</button>
        <button class="secondary" onclick="resetCurrentPhoto()">Reset to Defaults</button>
        <a id="downloadLink" download style="text-decoration:none"><button type="button" class="secondary">Download Original</button></a>
        <button class="red" style="margin-left:auto" onclick="deleteCurrentPhoto()">Delete Photo</button>
      </div>
    </div>
  </main>
</div>

<div class="toast" id="toast"></div>

<script>
let state = { settings: null, photos: [], current: null, timer: null };

function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(el._t);
  el._t = setTimeout(() => el.style.display = 'none', 2600);
}

function rgbToHex(rgb) {
  return '#' + rgb.slice(0,3).map(v => Math.max(0, Math.min(255, v)).toString(16).padStart(2, '0')).join('');
}
function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function isVertical() {
  const o = document.getElementById('orientationInput').value;
  return o === 'vertical' || o === 'vertical_flipped';
}

async function init() {
  const res = await fetch('/api/state');
  const data = await res.json();
  state.settings = data.settings;
  state.photos = data.photos;
  document.getElementById('orientationInput').value = state.settings.slideshow.orientation || 'horizontal';
  document.getElementById('intervalInput').value = state.settings.slideshow.interval_seconds;
  document.getElementById('shuffleInput').checked = state.settings.slideshow.shuffle;
  document.getElementById('simDims').textContent = isVertical() ? '480×800' : '800×480';
  renderSidebar();
  if (state.photos.length > 0) {
    const keep = state.current && state.photos.includes(state.current) ? state.current : state.photos[0];
    selectPhoto(keep);
  } else {
    document.getElementById('editorMain').style.display = 'none';
  }
}

function renderSidebar() {
  const list = document.getElementById('photoList');
  list.innerHTML = '';
  for (const name of state.photos) {
    const div = document.createElement('div');
    div.className = 'photo-item' + (name === state.current ? ' active' : '');
    div.onclick = () => selectPhoto(name);
    const hasOverride = Boolean(state.settings.overrides && state.settings.overrides[name]);
    div.innerHTML = `
      <img src="/photos/${encodeURIComponent(name)}" loading="lazy">
      <span title="${name}">${name}</span>
      ${hasOverride ? '<span class="badge">custom</span>' : ''}
    `;
    list.appendChild(div);
  }
}

function selectPhoto(name) {
  state.current = name;
  renderSidebar();
  document.getElementById('editorMain').style.display = 'flex';
  document.getElementById('activeFilename').textContent = name;
  document.getElementById('downloadLink').href = `/download/${encodeURIComponent(name)}`;

  const params = { ...state.settings.defaults, ...(state.settings.overrides[name] || {}) };
  document.getElementById('fitMode').value = params.fit_mode;
  document.getElementById('rotateDeg').value = String(params.rotate ?? 0);
  document.getElementById('flipH').checked = Boolean(params.flip_h);
  document.getElementById('flipV').checked = Boolean(params.flip_v);
  document.getElementById('cx').value = params.centering[0];
  document.getElementById('cy').value = params.centering[1];
  document.getElementById('brightness').value = params.brightness ?? 1.0;
  document.getElementById('saturation').value = params.saturation;
  document.getElementById('colorBoost').value = params.color_boost;
  document.getElementById('contrast').value = params.contrast;
  document.getElementById('bgColor').value = rgbToHex(params.bg_color);

  syncLabels();
  refreshSourcePreview();
  refreshSimulation();
}

function syncLabels() {
  document.getElementById('cxVal').textContent = Number(document.getElementById('cx').value).toFixed(2);
  document.getElementById('cyVal').textContent = Number(document.getElementById('cy').value).toFixed(2);
  document.getElementById('brightVal').textContent = Number(document.getElementById('brightness').value).toFixed(2);
  document.getElementById('satVal').textContent = Number(document.getElementById('saturation').value).toFixed(2);
  document.getElementById('boostVal').textContent = Number(document.getElementById('colorBoost').value).toFixed(2);
  document.getElementById('contrastVal').textContent = Number(document.getElementById('contrast').value).toFixed(2);
}

function currentFormParams() {
  return {
    fit_mode: document.getElementById('fitMode').value,
    rotate: parseInt(document.getElementById('rotateDeg').value, 10) || 0,
    flip_h: document.getElementById('flipH').checked,
    flip_v: document.getElementById('flipV').checked,
    centering: [parseFloat(document.getElementById('cx').value), parseFloat(document.getElementById('cy').value)],
    brightness: parseFloat(document.getElementById('brightness').value),
    saturation: parseFloat(document.getElementById('saturation').value),
    color_boost: parseFloat(document.getElementById('colorBoost').value),
    contrast: parseFloat(document.getElementById('contrast').value),
    bg_color: hexToRgb(document.getElementById('bgColor').value)
  };
}

function refreshSourcePreview() {
  if (!state.current) return;
  const p = currentFormParams();
  const qs = new URLSearchParams({
    rotate: p.rotate,
    flip_h: p.flip_h ? '1' : '0',
    flip_v: p.flip_v ? '1' : '0',
    t: Date.now()
  });
  document.getElementById('origImg').src = `/photos/${encodeURIComponent(state.current)}?${qs}`;
}

function updateCropOverlay() {
  const img = document.getElementById('origImg');
  const box = document.getElementById('cropBox');
  const mode = document.getElementById('fitMode').value;
  if (!img.naturalWidth || !img.naturalHeight) return;

  document.getElementById('origDims').textContent = `${img.naturalWidth}×${img.naturalHeight}`;
  const dispW = img.clientWidth;
  const dispH = img.clientHeight;
  if (mode !== 'crop') {
    box.style.display = 'none';
    return;
  }
  box.style.display = 'block';
  const targetRatio = isVertical() ? (480 / 800) : (800 / 480);
  const imgRatio = img.naturalWidth / img.naturalHeight;
  let boxW, boxH;
  if (imgRatio > targetRatio) {
    boxH = dispH;
    boxW = dispH * targetRatio;
  } else {
    boxW = dispW;
    boxH = dispW / targetRatio;
  }
  const cx = parseFloat(document.getElementById('cx').value);
  const cy = parseFloat(document.getElementById('cy').value);
  box.style.width = `${boxW}px`;
  box.style.height = `${boxH}px`;
  box.style.left = `${(dispW - boxW) * cx}px`;
  box.style.top = `${(dispH - boxH) * cy}px`;
}

function onOrientationChange() {
  document.getElementById('simDims').textContent = isVertical() ? '480×800' : '800×480';
  updateCropOverlay();
  refreshSimulation();
}

function onTransformChange() {
  refreshSourcePreview();
  refreshSimulation();
}

function onControlChange() {
  syncLabels();
  updateCropOverlay();
  clearTimeout(state.timer);
  state.timer = setTimeout(refreshSimulation, 180);
}

function refreshSimulation() {
  if (!state.current) return;
  const p = currentFormParams();
  const qs = new URLSearchParams({
    orientation: document.getElementById('orientationInput').value,
    fit_mode: p.fit_mode,
    rotate: p.rotate,
    flip_h: p.flip_h ? '1' : '0',
    flip_v: p.flip_v ? '1' : '0',
    cx: p.centering[0],
    cy: p.centering[1],
    brightness: p.brightness,
    saturation: p.saturation,
    color_boost: p.color_boost,
    contrast: p.contrast,
    bg: p.bg_color.join(','),
    t: Date.now()
  });
  document.getElementById('simImg').src = `/api/simulate/${encodeURIComponent(state.current)}?${qs}`;
}

async function saveCurrentPhoto() {
  if (!state.current) return;
  const res = await fetch(`/api/photo/${encodeURIComponent(state.current)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(currentFormParams())
  });
  if (res.ok) {
    toast(`Saved settings for ${state.current}`);
    await init();
  }
}

async function resetCurrentPhoto() {
  if (!state.current) return;
  const res = await fetch(`/api/photo/${encodeURIComponent(state.current)}`, { method: 'DELETE' });
  if (res.ok) {
    toast(`Reset ${state.current} to defaults`);
    await init();
  }
}

async function pushNow() {
  if (!state.current) return;
  await saveGlobal(true);
  await saveCurrentPhoto();
  const res = await fetch(`/api/show/${encodeURIComponent(state.current)}`, { method: 'POST' });
  if (res.ok) toast(`Displaying ${state.current} on e-ink screen (~25s)...`);
}

async function saveGlobal(silent = false) {
  const interval = Math.max(5, parseInt(document.getElementById('intervalInput').value || '3600', 10));
  const shuffle = document.getElementById('shuffleInput').checked;
  const orientation = document.getElementById('orientationInput').value;
  const res = await fetch('/api/slideshow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ interval_seconds: interval, shuffle, orientation })
  });
  if (res.ok && !silent) toast(`Saved slideshow settings (${orientation}, ${interval}s)`);
}

async function uploadFiles(files) {
  if (!files.length) return;
  const form = new FormData();
  for (const f of files) form.append('files', f);
  toast('Uploading...');
  const res = await fetch('/api/upload', { method: 'POST', body: form });
  if (res.ok) {
    const out = await res.json();
    toast(`Uploaded ${out.uploaded.length} file(s)`);
    if (out.uploaded.length) state.current = out.uploaded[0];
    await init();
  }
}

async function deleteCurrentPhoto() {
  if (!state.current || !confirm(`Delete ${state.current} permanently?`)) return;
  const res = await fetch(`/api/delete/${encodeURIComponent(state.current)}`, { method: 'DELETE' });
  if (res.ok) {
    toast(`Deleted ${state.current}`);
    state.current = null;
    await init();
  }
}

window.addEventListener('resize', updateCropOverlay);
init();
</script>
</body>
</html>
"""

def safe_photo_path(filename: str) -> Path:
    clean = Path(filename).name
    target = (PHOTO_DIR / clean).resolve()
    if target.parent != PHOTO_DIR.resolve() or not target.is_file():
        abort(404)
    return target

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)

@app.route("/api/state")
def api_state():
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    photos = [
        p.name for p in sorted(PHOTO_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in VALID_EXTS
    ]
    return jsonify({"settings": load_settings(), "photos": photos})

@app.route("/photos/<path:filename>")
def serve_photo(filename):
    path = safe_photo_path(filename)
    transform = {
        "rotate": int(request.args.get("rotate", 0)),
        "flip_h": request.args.get("flip_h", "0") == "1",
        "flip_v": request.args.get("flip_v", "0") == "1",
    }
    if path.suffix.lower() != ".svg":
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img = apply_image_transforms(img, transform)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=88)
            buf.seek(0)
            return send_file(buf, mimetype="image/jpeg")
    if transform["rotate"] == 0 and not transform["flip_h"] and not transform["flip_v"]:
        return send_from_directory(PHOTO_DIR, path.name)
    # Render transformed SVG preview when rotation/flip is active
    rendered = prepare_image(path, {**transform, "bg_color": [255, 255, 255]})
    buf = io.BytesIO()
    rendered.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")

@app.route("/download/<path:filename>")
def download_photo(filename):
    path = safe_photo_path(filename)
    return send_from_directory(PHOTO_DIR, path.name, as_attachment=True)

@app.route("/api/simulate/<path:filename>")
def api_simulate(filename):
    path = safe_photo_path(filename)
    bg_raw = request.args.get("bg", "255,255,255").split(",")
    bg_color = [int(x) for x in bg_raw[:3]] if len(bg_raw) >= 3 else [255, 255, 255]
    orientation = request.args.get("orientation", "horizontal")
    if orientation not in VALID_ORIENTATIONS:
        orientation = "horizontal"
    params = {
        "fit_mode": request.args.get("fit_mode", "crop"),
        "rotate": int(request.args.get("rotate", 0)),
        "flip_h": request.args.get("flip_h", "0") == "1",
        "flip_v": request.args.get("flip_v", "0") == "1",
        "centering": [float(request.args.get("cx", 0.5)), float(request.args.get("cy", 0.5))],
        "brightness": float(request.args.get("brightness", 1.0)),
        "saturation": float(request.args.get("saturation", 0.6)),
        "color_boost": float(request.args.get("color_boost", 1.25)),
        "contrast": float(request.args.get("contrast", 1.08)),
        "bg_color": bg_color,
    }
    prepared = prepare_image(path, params, orientation=orientation)
    simulated = simulate_spectra6(prepared, params["saturation"])
    buf = io.BytesIO()
    simulated.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")

@app.route("/api/photo/<path:filename>", methods=["POST", "DELETE"])
def api_photo_config(filename):
    path = safe_photo_path(filename)
    settings = load_settings()
    if request.method == "DELETE":
        settings["overrides"].pop(path.name, None)
        save_settings(settings)
        return jsonify({"ok": True})

    body = request.get_json(force=True)
    settings["overrides"][path.name] = {
        "fit_mode": body.get("fit_mode", "crop"),
        "rotate": int(body.get("rotate", 0)) % 360,
        "flip_h": bool(body.get("flip_h", False)),
        "flip_v": bool(body.get("flip_v", False)),
        "centering": [float(body["centering"][0]), float(body["centering"][1])],
        "brightness": float(body.get("brightness", 1.0)),
        "saturation": float(body.get("saturation", 0.6)),
        "color_boost": float(body.get("color_boost", 1.25)),
        "contrast": float(body.get("contrast", 1.08)),
        "bg_color": [int(c) for c in body.get("bg_color", [255, 255, 255])[:3]],
    }
    save_settings(settings)
    return jsonify({"ok": True})

@app.route("/api/slideshow", methods=["POST"])
def api_slideshow():
    body = request.get_json(force=True)
    settings = load_settings()
    settings["slideshow"]["interval_seconds"] = max(5, int(body.get("interval_seconds", 3600)))
    settings["slideshow"]["shuffle"] = bool(body.get("shuffle", True))
    orientation = body.get("orientation", "horizontal")
    if orientation in VALID_ORIENTATIONS:
        settings["slideshow"]["orientation"] = orientation
    save_settings(settings)
    return jsonify({"ok": True})

@app.route("/api/upload", methods=["POST"])
def api_upload():
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    uploaded = []
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        safe_name = secure_filename(f.filename)
        if Path(safe_name).suffix.lower() in VALID_EXTS:
            f.save(PHOTO_DIR / safe_name)
            uploaded.append(safe_name)
    return jsonify({"uploaded": uploaded})

@app.route("/api/delete/<path:filename>", methods=["DELETE"])
def api_delete(filename):
    path = safe_photo_path(filename)
    path.unlink(missing_ok=True)
    settings = load_settings()
    settings["overrides"].pop(path.name, None)
    save_settings(settings)
    return jsonify({"ok": True})

@app.route("/api/show/<path:filename>", methods=["POST"])
def api_show_now(filename):
    path = safe_photo_path(filename)
    TRIGGER_FILE.write_text(path.name, encoding="utf-8")
    return jsonify({"ok": True})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=True)
