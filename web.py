#!/usr/bin/env python3
import io
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
import markdown
import qrcode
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
    ALL_PHOTOS_KEY,
    list_all_library_photos,
    load_settings,
    save_settings,
    resolve_active_slideshow,
    apply_image_transforms,
    prepare_image,
    simulate_spectra6,
)

TRIGGER_FILE = BASE_DIR / ".show_now"
STATE_FILE = BASE_DIR / "current_state.json"
PREVIEW_FILE = BASE_DIR / "current_preview.png"
DOCS_DIR = BASE_DIR / "docs"

DOC_PAGES = [
    ("readme", "Overview & Setup", BASE_DIR / "README.md"),
    ("setup-and-dependencies", "Setup & Dependencies", DOCS_DIR / "setup-and-dependencies.md"),
    ("web-studio", "Web Studio & Now Playing", DOCS_DIR / "web-studio.md"),
    ("slideshows-schedules", "Slideshows & Schedules", DOCS_DIR / "slideshows-schedules.md"),
    ("hardware-buttons", "Hardware & Rear Buttons", DOCS_DIR / "hardware-buttons.md"),
]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024

DROP_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>Send Photos to Frame — Inky Impression 7.3"</title>
<style>
  :root { --bg: #121417; --panel: #1b1f24; --border: #2c323b; --text: #e6edf3; --muted: #8b949e; --accent: #3b82f6; --green: #22c55e; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; display: flex; flex-direction: column; }
  header { padding: 1rem 1.2rem; background: var(--panel); border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
  header h1 { margin: 0; font-size: 1.08rem; }
  header a { color: #93c5fd; text-decoration: none; font-size: 0.86rem; font-weight: 600; }
  .wrap { width: 100%; max-width: 520px; margin: 0 auto; padding: 1.25rem; display: flex; flex-direction: column; gap: 1.1rem; flex: 1; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 1.2rem; display: flex; flex-direction: column; gap: 1rem; }
  .drop-zone { border: 2px dashed #3b82f6; background: rgba(59, 130, 246, 0.08); border-radius: 12px; padding: 1.8rem 1rem; text-align: center; cursor: pointer; }
  .drop-zone strong { display: block; font-size: 1.08rem; margin-bottom: 0.35rem; }
  .drop-zone span { font-size: 0.84rem; color: var(--muted); }
  .thumb-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.5rem; }
  .thumb-grid img { width: 100%; aspect-ratio: 1 / 1; object-fit: cover; border-radius: 8px; border: 1px solid var(--border); background: #000; }
  label.field { display: flex; flex-direction: column; gap: 0.35rem; font-size: 0.88rem; color: var(--muted); }
  select { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 0.65rem 0.75rem; font-size: 0.96rem; }
  label.check-row { display: flex; align-items: center; gap: 0.6rem; font-size: 0.92rem; cursor: pointer; padding: 0.3rem 0; }
  label.check-row input { width: 18px; height: 18px; }
  button.send-btn { background: var(--green); color: #062110; border: none; border-radius: 10px; padding: 0.9rem 1rem; font-size: 1.02rem; font-weight: 700; cursor: pointer; width: 100%; }
  button.send-btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .status-box { padding: 0.85rem 1rem; border-radius: 10px; font-size: 0.9rem; display: none; }
  .status-box.ok { display: block; background: rgba(34,197,94,0.16); border: 1px solid rgba(34,197,94,0.45); color: #86efac; }
  .status-box.err { display: block; background: rgba(239,68,68,0.16); border: 1px solid rgba(239,68,68,0.45); color: #fca5a5; }
</style>
</head>
<body>
<header>
  <h1>Send Photos to Picture Frame</h1>
  <a href="/now">Now Playing &rarr;</a>
</header>

<div class="wrap">
  <div class="card">
    <input type="file" id="mobileFiles" multiple accept="image/*,.svg" style="display:none" onchange="onFilesPicked(this.files)">
    <div class="drop-zone" onclick="document.getElementById('mobileFiles').click()">
      <strong>Tap to Choose Photos</strong>
      <span>Pick one or more photos from your camera roll</span>
    </div>

    <div class="thumb-grid" id="thumbGrid" style="display:none"></div>

    <label class="field">
      <span>Add to Slideshow</span>
      <select id="dropShowSelect">
        {% for name in show_names %}
          <option value="{{ name }}" {{ 'selected' if name == default_show else '' }}>{{ name }}</option>
        {% endfor %}
        <option value="">Library Only (Unassigned)</option>
      </select>
    </label>

    <label class="check-row">
      <input type="checkbox" id="showNowCheck" checked>
      <span>Display first photo on frame right away</span>
    </label>

    <button class="send-btn" id="uploadBtn" disabled onclick="sendPhotos()">Select Photos First</button>
    <div class="status-box" id="statusBox"></div>
  </div>
</div>

<script>
let pickedFiles = [];

function onFilesPicked(fileList) {
  pickedFiles = [...fileList];
  const grid = document.getElementById('thumbGrid');
  const btn = document.getElementById('uploadBtn');
  grid.innerHTML = '';

  if (!pickedFiles.length) {
    grid.style.display = 'none';
    btn.disabled = true;
    btn.textContent = 'Select Photos First';
    return;
  }

  grid.style.display = 'grid';
  for (const f of pickedFiles.slice(0, 9)) {
    const img = document.createElement('img');
    img.src = URL.createObjectURL(f);
    grid.appendChild(img);
  }
  btn.disabled = false;
  btn.textContent = `Send ${pickedFiles.length} Photo${pickedFiles.length > 1 ? 's' : ''} to Frame`;
}

async function sendPhotos() {
  if (!pickedFiles.length) return;
  const btn = document.getElementById('uploadBtn');
  const box = document.getElementById('statusBox');
  btn.disabled = true;
  btn.textContent = 'Uploading...';
  box.className = 'status-box';

  const form = new FormData();
  for (const f of pickedFiles) form.append('files', f);
  const targetShow = document.getElementById('dropShowSelect').value;
  if (targetShow) form.append('target_slideshow', targetShow);
  if (document.getElementById('showNowCheck').checked) form.append('show_now', '1');

  try {
    const res = await fetch('/api/upload', { method: 'POST', body: form });
    if (!res.ok) throw new Error('Upload failed');
    const data = await res.json();
    box.className = 'status-box ok';
    box.textContent = `Sent ${data.uploaded.length} photo(s) to the frame!${data.shown_now ? ' Refreshing e-ink display (~25s)...' : ''}`;
    pickedFiles = [];
    document.getElementById('mobileFiles').value = '';
    document.getElementById('thumbGrid').style.display = 'none';
    btn.textContent = 'Select More Photos';
  } catch (err) {
    box.className = 'status-box err';
    box.textContent = 'Could not upload photos. Check Wi-Fi connection and try again.';
    btn.disabled = false;
    btn.textContent = 'Retry Upload';
  }
}
</script>
</body>
</html>
"""

DOCS_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ page_title }} — Docs | Inky Impression 7.3"</title>
<style>
  :root { --bg: #121417; --panel: #1b1f24; --border: #2c323b; --text: #e6edf3; --muted: #8b949e; --accent: #3b82f6; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); line-height: 1.6; }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.9rem; padding: 0.9rem 1.4rem; background: var(--panel); border-bottom: 1px solid var(--border); }
  header h1 { margin: 0; font-size: 1.15rem; }
  .nav-links { display: flex; gap: 0.65rem; align-items: center; }
  a.btn { background: var(--accent); color: #fff; text-decoration: none; border-radius: 6px; padding: 0.45rem 0.85rem; font-weight: 600; font-size: 0.86rem; display: inline-block; }
  a.btn.secondary { background: #2c323b; }
  .layout { display: grid; grid-template-columns: 250px 1fr; min-height: calc(100vh - 60px); }
  @media (max-width: 820px) { .layout { grid-template-columns: 1fr; } }
  .sidebar { background: var(--panel); border-right: 1px solid var(--border); padding: 1rem; display: flex; flex-direction: column; gap: 0.4rem; }
  .sidebar small { color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 0.35rem; }
  .doc-link { display: block; padding: 0.55rem 0.75rem; border-radius: 6px; color: var(--text); text-decoration: none; font-size: 0.9rem; border: 1px solid transparent; }
  .doc-link:hover { background: #232830; }
  .doc-link.active { background: #232c3d; border-color: var(--accent); font-weight: 600; }
  .content-wrap { padding: 1.5rem 2rem; max-width: 920px; }
  .doc-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1.5rem 1.8rem; }
  .doc-card h1 { margin-top: 0; font-size: 1.65rem; border-bottom: 1px solid var(--border); padding-bottom: 0.5rem; }
  .doc-card h2 { margin-top: 1.6rem; font-size: 1.22rem; color: #93c5fd; }
  .doc-card h3 { margin-top: 1.2rem; font-size: 1.02rem; }
  .doc-card code { background: #121417; border: 1px solid var(--border); padding: 0.12rem 0.38rem; border-radius: 4px; font-size: 0.86em; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  .doc-card pre { background: #121417; border: 1px solid var(--border); padding: 0.9rem 1rem; border-radius: 8px; overflow-x: auto; }
  .doc-card pre code { border: none; padding: 0; background: transparent; }
  .doc-card table { width: 100%; border-collapse: collapse; margin: 1rem 0; font-size: 0.9rem; }
  .doc-card th, .doc-card td { border: 1px solid var(--border); padding: 0.55rem 0.75rem; text-align: left; }
  .doc-card th { background: #15181d; color: var(--muted); }
  .doc-card ul, .doc-card ol { padding-left: 1.4rem; }
  .doc-card li { margin-bottom: 0.35rem; }
  .source-note { margin-top: 1rem; font-size: 0.8rem; color: var(--muted); }
</style>
</head>
<body>
<header>
  <h1>Inky Impression 7.3" Documentation</h1>
  <div class="nav-links">
    <a class="btn secondary" href="/drop">Phone Upload</a>
    <a class="btn secondary" href="/now">Now on Display</a>
    <a class="btn" href="/">Back to Studio</a>
  </div>
</header>

<div class="layout">
  <aside class="sidebar">
    <small>Guides &amp; Reference</small>
    {% for slug, title, _ in pages %}
      <a class="doc-link {{ 'active' if slug == active_slug else '' }}" href="/docs/{{ slug }}">{{ title }}</a>
    {% endfor %}
  </aside>

  <main class="content-wrap">
    <article class="doc-card">
      {{ body_html | safe }}
    </article>
    <div class="source-note">Rendered directly from <code>{{ rel_path }}</code></div>
  </main>
</div>
</body>
</html>
"""

NOW_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Now on Display — Inky Impression 7.3"</title>
<style>
  :root { --bg: #121417; --panel: #1b1f24; --border: #2c323b; --text: #e6edf3; --muted: #8b949e; --accent: #3b82f6; --green: #22c55e; --amber: #f59e0b; --red: #ef4444; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.9rem; padding: 0.9rem 1.4rem; background: var(--panel); border-bottom: 1px solid var(--border); }
  header h1 { margin: 0; font-size: 1.15rem; }
  .nav-links { display: flex; flex-wrap: wrap; gap: 0.65rem; align-items: center; }
  a.btn, button { background: var(--accent); color: #fff; text-decoration: none; border: none; border-radius: 6px; padding: 0.48rem 0.9rem; font-weight: 600; cursor: pointer; font-size: 0.88rem; display: inline-block; }
  a.btn:hover, button:hover { filter: brightness(1.1); }
  a.btn.secondary, button.secondary { background: #2c323b; }
  button.amber { background: var(--amber); color: #161002; }
  button.green { background: var(--green); color: #081c0f; }
  button.red { background: var(--red); }
  select { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 0.46rem 0.65rem; font-size: 0.88rem; }
  .container { max-width: 1180px; margin: 0 auto; padding: 1.35rem; display: flex; flex-direction: column; gap: 1.25rem; }
  .status-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1rem 1.2rem; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 1rem; }
  .meta-grid { display: flex; flex-wrap: wrap; gap: 1.5rem; }
  .meta-item { display: flex; flex-direction: column; gap: 0.2rem; }
  .meta-item small { color: var(--muted); font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.04em; }
  .meta-item strong { font-size: 0.98rem; }
  .badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; text-transform: uppercase; }
  .badge.playing { background: rgba(34,197,94,0.18); color: var(--green); border: 1px solid rgba(34,197,94,0.4); }
  .badge.paused { background: rgba(245,158,11,0.18); color: var(--amber); border: 1px solid rgba(245,158,11,0.4); }
  .badge.cleared, .badge.quiet_hours { background: #2c323b; color: #93c5fd; border: 1px solid #334155; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 1.25rem; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1rem; text-align: center; }
  .card h3 { margin: 0 0 0.85rem 0; font-size: 0.94rem; color: var(--muted); text-align: left; }
  .frame-img { max-width: 100%; max-height: 500px; border-radius: 6px; border: 6px solid #e5e7eb; background: #fff; box-shadow: 0 12px 30px rgba(0,0,0,0.45); }
  .orig-img { max-width: 100%; max-height: 500px; border-radius: 6px; background: #000; }
  .remote-bar { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1rem 1.2rem; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 1rem; }
  .remote-group { display: flex; flex-wrap: wrap; align-items: center; gap: 0.6rem; }
  .modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,0.72); display: none; align-items: center; justify-content: center; z-index: 40; padding: 1rem; }
  .modal { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; width: 100%; max-width: 400px; padding: 1.25rem; text-align: center; }
  .modal h2 { margin: 0 0 0.7rem 0; font-size: 1.05rem; display: flex; justify-content: space-between; align-items: center; }
  .toast { position: fixed; bottom: 1.2rem; right: 1.2rem; background: #1f2937; border: 1px solid var(--accent); padding: 0.65rem 1rem; border-radius: 8px; font-size: 0.88rem; display: none; z-index: 50; }
</style>
</head>
<body>
<header>
  <h1>Now on Display — Inky Impression 7.3"</h1>
  <div class="nav-links">
    <button class="secondary" onclick="openQrModal()">Phone Upload / QR</button>
    <a class="btn secondary" href="/docs">Docs</a>
    <a class="btn secondary" id="editLink" href="/">Edit in Studio</a>
    <a class="btn" href="/">Back to Studio</a>
  </div>
</header>

<div class="container">
  <div class="status-card">
    <div class="meta-grid">
      <div class="meta-item">
        <small>Current Image</small>
        <strong id="curFile">Loading...</strong>
        <span id="curDesc" style="font-size:0.84rem; color:var(--muted); display:none;"></span>
      </div>
      <div class="meta-item">
        <small>Slideshow</small>
        <strong id="curShow">—</strong>
      </div>
      <div class="meta-item">
        <small>Orientation</small>
        <strong id="curOrient">—</strong>
      </div>
      <div class="meta-item">
        <small>Last Updated</small>
        <strong id="curUpdated">—</strong>
      </div>
      <div class="meta-item">
        <small>Next Update</small>
        <strong id="curCountdown">—</strong>
      </div>
    </div>
    <div>
      <span class="badge playing" id="curStatus">PLAYING</span>
    </div>
  </div>

  <div class="grid" id="imageGrid">
    <div class="card">
      <h3>Currently Shown on E-Ink Frame (Spectra 6)</h3>
      <img class="frame-img" id="einkNowImg" alt="Current E-Ink Display">
    </div>
    <div class="card" id="origCard">
      <h3>Original Source Photo</h3>
      <img class="orig-img" id="origNowImg" alt="Original Photo">
    </div>
  </div>

  <div class="remote-bar">
    <div class="remote-group">
      <button class="secondary" onclick="sendControl('prev')">&#9664; Previous</button>
      <button class="amber" id="pauseBtn" onclick="sendControl('pause_toggle')">Pause</button>
      <button onclick="sendControl('next')">Next &#9654;</button>
      <button class="red" onclick="sendControl('clear')">Clear Screen</button>
    </div>

    <div class="remote-group">
      <label for="nowShowSelect" style="font-size:0.88rem; color:var(--muted);">Active Slideshow:</label>
      <select id="nowShowSelect"></select>
      <button class="green" onclick="switchSlideshow()">Switch Slideshow</button>
    </div>
  </div>
</div>

<!-- QR Code Modal -->
<div class="modal-backdrop" id="qrModal" onclick="if(event.target===this)this.style.display='none'">
  <div class="modal">
    <h2>
      <span>Phone Guest Drop</span>
      <button class="secondary" style="padding:0.28rem 0.6rem; font-size:0.8rem;" onclick="document.getElementById('qrModal').style.display='none'">Close</button>
    </h2>
    <p style="font-size:0.85rem; color:var(--muted); margin-top:0;">Scan with your phone camera on the same Wi-Fi to upload photos straight to the frame:</p>
    <img src="/api/qr/drop.png" alt="QR Code for Phone Upload" style="width:230px; height:230px; border-radius:10px; background:#fff; padding:8px; margin:0.4rem auto; display:block;">
    <p style="margin:0.6rem 0 0.8rem 0;"><a href="/drop" style="color:#93c5fd; font-weight:600;" id="dropUrlText"></a></p>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
let lastTs = null;
let cachedSettings = null;
let nextUpdateTs = null;
let currentStatus = 'playing';

function formatCountdown(sec) {
  const s = Math.max(0, Math.floor(sec));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (hrs > 0) return `${hrs}:${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
  return `${mins}:${String(rem).padStart(2, '0')}`;
}

function updateCountdownDisplay() {
  const el = document.getElementById('curCountdown');
  if (!el) return;
  if (currentStatus === 'paused' || currentStatus === 'cleared') {
    el.textContent = 'Paused';
    return;
  }
  if (currentStatus === 'quiet_hours') {
    el.textContent = 'Quiet Hours';
    return;
  }
  if (!nextUpdateTs) {
    el.textContent = '—';
    return;
  }
  const rem = nextUpdateTs - (Date.now() / 1000);
  el.textContent = rem <= 0 ? 'Updating...' : formatCountdown(rem);
}

function openQrModal() {
  const url = `${window.location.origin}/drop`;
  const link = document.getElementById('dropUrlText');
  link.href = url;
  link.textContent = url;
  document.getElementById('qrModal').style.display = 'flex';
}

function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(el._t);
  el._t = setTimeout(() => el.style.display = 'none', 2800);
}

async function loadSlideshowOptions() {
  try {
    const res = await fetch('/api/state');
    const data = await res.json();
    cachedSettings = data.settings;
    const sel = document.getElementById('nowShowSelect');
    const prevVal = sel.value;
    sel.innerHTML = '';
    const shows = data.settings.slideshows || {};
    for (const name of Object.keys(shows)) {
      const count = (shows[name] || []).length;
      sel.add(new Option(`${name} (${count})`, name));
    }
    sel.add(new Option(`All Library Photos (${data.photos.length})`, '__all__'));
    sel.value = prevVal || data.settings.slideshow.active_slideshow || '__all__';
  } catch (e) {
    console.error(e);
  }
}

async function sendControl(cmd) {
  const res = await fetch(`/api/control/${encodeURIComponent(cmd)}`, { method: 'POST' });
  if (res.ok) {
    const labels = {
      next: 'Advancing to next photo (~25s e-ink refresh)...',
      prev: 'Going to previous photo (~25s e-ink refresh)...',
      pause_toggle: 'Toggling pause/resume...',
      clear: 'Clearing display to white (~25s)...'
    };
    toast(labels[cmd] || 'Command sent');
    setTimeout(pollCurrent, 1200);
  }
}

async function switchSlideshow() {
  if (!cachedSettings) await loadSlideshowOptions();
  const sel = document.getElementById('nowShowSelect');
  const active_slideshow = sel.value;
  const s = cachedSettings.slideshow;
  const res = await fetch('/api/slideshow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      interval_seconds: s.interval_seconds,
      shuffle: s.shuffle,
      orientation: s.orientation,
      active_slideshow,
      switch_now: true
    })
  });
  if (res.ok) {
    const label = active_slideshow === '__all__' ? 'All Library Photos' : active_slideshow;
    toast(`Switched slideshow to "${label}" (~25s refresh)...`);
    await loadSlideshowOptions();
    setTimeout(pollCurrent, 1200);
  }
}

async function pollCurrent() {
  try {
    const res = await fetch('/api/current?t=' + Date.now());
    const data = await res.json();

    const status = data.status || 'playing';
    const badge = document.getElementById('curStatus');
    badge.textContent = status.replace('_', ' ').toUpperCase();
    badge.className = 'badge ' + status;

    const pauseBtn = document.getElementById('pauseBtn');
    if (status === 'paused' || status === 'cleared') {
      pauseBtn.textContent = 'Resume';
      pauseBtn.className = 'green';
    } else {
      pauseBtn.textContent = 'Pause';
      pauseBtn.className = 'amber';
    }

    const fname = data.filename;
    document.getElementById('curFile').textContent = fname || (status === 'cleared' ? 'Screen Cleared (White)' : 'Waiting for frame...');
    const descEl = document.getElementById('curDesc');
    if (fname && data.description) {
      descEl.textContent = data.description;
      descEl.style.display = 'block';
    } else {
      descEl.style.display = 'none';
    }
    const showName = data.slideshow === '__all__' ? 'All Library Photos' : (data.slideshow || '—');
    document.getElementById('curShow').textContent = data.reason ? `${showName} (${data.reason})` : showName;
    document.getElementById('curOrient').textContent = data.orientation || '—';
    document.getElementById('curUpdated').textContent = data.updated_at || '—';
    currentStatus = status;
    const intervalSec = Number(data.interval_seconds || (cachedSettings?.slideshow?.interval_seconds) || 60);
    nextUpdateTs = data.next_update_ts ? Number(data.next_update_ts) : (data.updated_ts ? Number(data.updated_ts) + intervalSec : null);
    updateCountdownDisplay();

    const editLink = document.getElementById('editLink');
    if (fname) {
      editLink.href = '/?select=' + encodeURIComponent(fname);
      editLink.style.display = 'inline-block';
    } else {
      editLink.style.display = 'none';
    }

    if (data.updated_ts !== lastTs) {
      lastTs = data.updated_ts;
      const bust = '?t=' + Date.now();
      if (data.has_preview) {
        document.getElementById('einkNowImg').src = '/api/current/preview.png' + bust;
      }
      if (fname) {
        document.getElementById('origCard').style.display = 'block';
        document.getElementById('origNowImg').src = '/api/current/original' + bust;
      } else {
        document.getElementById('origCard').style.display = 'none';
      }
    }
  } catch (e) {
    console.error(e);
  }
}

loadSlideshowOptions();
pollCurrent();
setInterval(pollCurrent, 4000);
setInterval(updateCountdownDisplay, 1000);
</script>
</body>
</html>
"""

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Inky Impression 7.3" Studio</title>
<style>
  :root { --bg: #121417; --panel: #1b1f24; --border: #2c323b; --text: #e6edf3; --muted: #8b949e; --accent: #3b82f6; --green: #22c55e; --red: #ef4444; --amber: #f59e0b; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.9rem; padding: 0.85rem 1.3rem; background: var(--panel); border-bottom: 1px solid var(--border); }
  header h1 { margin: 0; font-size: 1.1rem; display: flex; align-items: center; gap: 0.6rem; }
  .live-pill { font-size: 0.75rem; background: #1e293b; color: #93c5fd; border: 1px solid #334155; padding: 2px 8px; border-radius: 999px; font-weight: 500; text-decoration: none; }
  .live-pill:hover { border-color: var(--accent); }
  .global-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.65rem; font-size: 0.88rem; }
  input[type="number"], input[type="text"], input[type="time"], select, input[type="color"] { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 0.35rem 0.55rem; }
  a.btn, button { background: var(--accent); color: #fff; border: none; border-radius: 6px; padding: 0.42rem 0.8rem; font-weight: 600; cursor: pointer; font-size: 0.86rem; text-decoration: none; display: inline-block; }
  a.btn:hover, button:hover { filter: brightness(1.1); }
  a.btn.secondary, button.secondary { background: #2c323b; }
  button.green { background: var(--green); color: #081c0f; }
  button.red { background: var(--red); }
  button.small { padding: 0.28rem 0.55rem; font-size: 0.78rem; }
  .layout { display: grid; grid-template-columns: 295px 1fr; min-height: calc(100vh - 60px); }
  @media (max-width: 920px) { .layout { grid-template-columns: 1fr; } }
  .sidebar { background: var(--panel); border-right: 1px solid var(--border); padding: 0.95rem; display: flex; flex-direction: column; gap: 0.75rem; }
  .show-manager { background: #15181d; border: 1px solid var(--border); border-radius: 8px; padding: 0.65rem; display: flex; flex-direction: column; gap: 0.5rem; }
  .show-manager-row { display: flex; gap: 0.4rem; align-items: center; }
  .show-manager-row select { flex: 1; min-width: 0; }
  .upload-box { border: 1px dashed var(--border); border-radius: 8px; padding: 0.65rem; text-align: center; display: flex; flex-direction: column; gap: 0.45rem; }
  .photo-list { display: flex; flex-direction: column; gap: 0.4rem; overflow-y: auto; max-height: 62vh; }
  .photo-item { display: flex; align-items: center; gap: 0.55rem; padding: 0.42rem; border-radius: 6px; cursor: pointer; border: 1px solid transparent; }
  .photo-item:hover { background: #232830; }
  .photo-item.active { background: #232c3d; border-color: var(--accent); }
  .photo-item img { width: 50px; height: 32px; object-fit: cover; border-radius: 4px; background: #000; flex-shrink: 0; }
  .photo-meta { display: flex; flex-direction: column; min-width: 0; flex: 1; }
  .photo-meta span { font-size: 0.84rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .photo-meta small { font-size: 0.7rem; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .main { padding: 1.2rem; display: flex; flex-direction: column; gap: 1.15rem; }
  .previews { display: grid; grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); gap: 1.15rem; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1rem; }
  .card h3 { margin: 0 0 0.75rem 0; font-size: 0.94rem; color: var(--muted); display: flex; justify-content: space-between; align-items: center; }
  .orig-wrap { position: relative; display: inline-block; max-width: 100%; background: #000; border-radius: 6px; overflow: hidden; }
  .orig-wrap img { display: block; max-width: 100%; max-height: 340px; }
  .crop-box { position: absolute; border: 2px dashed #facc15; box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.52); pointer-events: none; }
  .eink-img { max-width: 100%; max-height: 360px; border-radius: 6px; border: 4px solid #e5e7eb; background: #fff; display: block; margin: 0 auto; }
  .membership-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 0.65rem; padding: 0.65rem 0.8rem; background: #15181d; border: 1px solid var(--border); border-radius: 8px; margin-bottom: 1rem; font-size: 0.86rem; }
  .membership-bar strong { color: var(--muted); margin-right: 0.25rem; }
  .chip-check { display: inline-flex; align-items: center; gap: 0.35rem; background: #232830; border: 1px solid var(--border); padding: 0.28rem 0.6rem; border-radius: 999px; cursor: pointer; user-select: none; }
  .chip-check:has(input:checked) { background: #1d3557; border-color: var(--accent); color: #fff; }
  .controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(205px, 1fr)); gap: 0.95rem; }
  .control-group { display: flex; flex-direction: column; gap: 0.35rem; font-size: 0.85rem; }
  .control-group label { display: flex; justify-content: space-between; color: var(--muted); }
  .control-group label b { color: var(--text); }
  .flip-row { display: flex; gap: 0.9rem; align-items: center; padding-top: 0.25rem; }
  .flip-row label { color: var(--text); cursor: pointer; display: flex; align-items: center; gap: 0.35rem; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.6rem; margin-top: 1rem; padding-top: 1rem; border-top: 1px solid var(--border); }
  .modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,0.72); display: none; align-items: center; justify-content: center; z-index: 40; padding: 1rem; }
  .modal { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; width: 100%; max-width: 720px; padding: 1.2rem; max-height: 88vh; overflow-y: auto; }
  .modal h2 { margin: 0 0 0.8rem 0; font-size: 1.05rem; display: flex; justify-content: space-between; align-items: center; }
  .sched-row { display: grid; grid-template-columns: 1fr auto auto auto auto; gap: 0.5rem; align-items: center; padding: 0.6rem; background: #15181d; border: 1px solid var(--border); border-radius: 8px; margin-bottom: 0.55rem; font-size: 0.84rem; }
  .days-wrap { grid-column: 1 / -1; display: flex; gap: 0.45rem; flex-wrap: wrap; }
  .days-wrap label { display: inline-flex; align-items: center; gap: 0.2rem; background: #232830; padding: 2px 6px; border-radius: 4px; cursor: pointer; }
  .toast { position: fixed; bottom: 1.2rem; right: 1.2rem; background: #1f2937; border: 1px solid var(--accent); padding: 0.65rem 1rem; border-radius: 8px; font-size: 0.88rem; display: none; z-index: 50; }
</style>
</head>
<body>
<header>
  <h1>
    Inky Impression 7.3" Studio
    <a class="live-pill" id="liveStatusPill" href="/now" title="View what is currently shown on the display">Showing: Default</a>
  </h1>
  <div class="global-bar">
    <a class="btn secondary" href="/now">Now on Display</a>
    <button class="secondary" onclick="openQrModal()">Phone QR</button>
    <a class="btn secondary" href="/docs">Docs</a>
    <label>Active Slideshow
      <select id="activeShowSelect"></select>
    </label>
    <button class="secondary" onclick="openScheduleModal()">Schedule</button>
    <label>Orientation
      <select id="orientationInput" onchange="onOrientationChange()">
        <option value="horizontal">Horizontal (800×480)</option>
        <option value="horizontal_flipped">Horizontal Flipped (180°)</option>
        <option value="vertical">Vertical (480×800)</option>
        <option value="vertical_flipped">Vertical Flipped (480×800)</option>
      </select>
    </label>
    <label>Every <input type="number" id="intervalInput" min="5" style="width:76px">s</label>
    <label><input type="checkbox" id="shuffleInput"> Shuffle</label>
    <button onclick="saveGlobal(false, true)">Apply &amp; Save</button>
  </div>
</header>

<div class="layout">
  <aside class="sidebar">
    <div class="show-manager">
      <div style="font-size:0.78rem; color:var(--muted); font-weight:600;">LIBRARY &amp; SLIDESHOW FILTER</div>
      <div class="show-manager-row">
        <select id="filterSelect" onchange="renderSidebar()"></select>
      </div>
      <div class="show-manager-row">
        <button class="secondary small" onclick="createSlideshow()">+ New Show</button>
        <button class="secondary small" id="renameShowBtn" onclick="renameSlideshow()">Rename</button>
        <button class="red small" id="deleteShowBtn" onclick="deleteSlideshow()">Delete</button>
      </div>
    </div>

    <div class="upload-box">
      <input type="file" id="fileUpload" multiple accept=".jpg,.jpeg,.png,.webp,.bmp,.svg" style="display:none" onchange="uploadFiles(this.files)">
      <button style="width:100%" onclick="document.getElementById('fileUpload').click()">+ Upload Photos / SVGs</button>
      <button class="secondary small" style="width:100%" onclick="openQrModal()">Upload from Phone (QR Code)</button>
      <button class="secondary small" id="cloudSyncBtn" style="width:100%" onclick="syncCloudNow()">Sync Cloud Photos</button>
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
      <h3 style="flex-wrap:wrap; gap:0.6rem;">
        <span>Photo Settings: <strong id="activeFilename" style="color:var(--text)"></strong></span>
        <div style="display:flex; align-items:center; gap:0.4rem;">
          <input type="text" id="renameInput" placeholder="New filename" style="width:220px; font-size:0.84rem;">
          <button type="button" class="secondary small" onclick="renameCurrentPhoto()">Rename File</button>
        </div>
      </h3>

      <div style="margin-bottom:0.85rem; display:flex; flex-direction:column; gap:0.35rem; font-size:0.85rem;">
        <label for="photoDescInput" style="color:var(--muted);">Description / Caption</label>
        <input type="text" id="photoDescInput" placeholder="Add a note, date, location, or story for this photo..." style="width:100%;">
      </div>

      <div class="membership-bar">
        <strong>Included in Slideshows:</strong>
        <div id="membershipCheckboxes" style="display:flex; flex-wrap:wrap; gap:0.45rem;"></div>
      </div>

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

        <details class="control-group" style="grid-column: 1 / -1; background: rgba(15,23,42,0.55); border: 1px solid #334155; border-radius: 8px; padding: 0.65rem 0.8rem;">
          <summary style="cursor:pointer; font-weight:600; font-size:0.88rem; color:#e2e8f0; display:flex; justify-content:space-between; align-items:center;">
            <span>E-Ink Pigment Balance (Spectra 6)</span>
            <button type="button" class="secondary small" onclick="event.preventDefault(); resetPigments();">Reset Pigments</button>
          </summary>
          <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0.65rem; margin-top: 0.7rem;">
            <div>
              <label style="display:flex; justify-content:space-between; font-size:0.8rem;"><span><span style="color:#f87171;">&#9679;</span> Red</span><b id="pigRedVal">1.00</b></label>
              <input type="range" id="pigRed" min="0.5" max="1.5" step="0.05" value="1.0" oninput="onControlChange()">
            </div>
            <div>
              <label style="display:flex; justify-content:space-between; font-size:0.8rem;"><span><span style="color:#facc15;">&#9679;</span> Yellow</span><b id="pigYellowVal">1.00</b></label>
              <input type="range" id="pigYellow" min="0.5" max="1.5" step="0.05" value="1.0" oninput="onControlChange()">
            </div>
            <div>
              <label style="display:flex; justify-content:space-between; font-size:0.8rem;"><span><span style="color:#4ade80;">&#9679;</span> Green</span><b id="pigGreenVal">1.00</b></label>
              <input type="range" id="pigGreen" min="0.5" max="1.5" step="0.05" value="1.0" oninput="onControlChange()">
            </div>
            <div>
              <label style="display:flex; justify-content:space-between; font-size:0.8rem;"><span><span style="color:#60a5fa;">&#9679;</span> Blue</span><b id="pigBlueVal">1.00</b></label>
              <input type="range" id="pigBlue" min="0.5" max="1.5" step="0.05" value="1.0" oninput="onControlChange()">
            </div>
            <div>
              <label style="display:flex; justify-content:space-between; font-size:0.8rem;"><span><span style="color:#94a3b8;">&#9679;</span> Black</span><b id="pigBlackVal">1.00</b></label>
              <input type="range" id="pigBlack" min="0.5" max="1.5" step="0.05" value="1.0" oninput="onControlChange()">
            </div>
            <div>
              <label style="display:flex; justify-content:space-between; font-size:0.8rem;"><span><span style="color:#f8fafc;">&#9679;</span> White</span><b id="pigWhiteVal">1.00</b></label>
              <input type="range" id="pigWhite" min="0.5" max="1.5" step="0.05" value="1.0" oninput="onControlChange()">
            </div>
          </div>
        </details>
      </div>

      <div class="actions">
        <button onclick="saveCurrentPhoto()">Save Photo &amp; Slideshows</button>
        <button class="green" onclick="pushNow()">Display on Frame Now</button>
        <button class="secondary" onclick="resetCurrentPhoto()">Reset Image Adjustments</button>
        <a id="downloadLink" download style="text-decoration:none"><button type="button" class="secondary">Download Original</button></a>
        <button class="red" style="margin-left:auto" onclick="deleteCurrentPhoto()">Delete File from Disk</button>
      </div>
    </div>
  </main>
</div>

<!-- QR Code Modal -->
<div class="modal-backdrop" id="qrModal" onclick="if(event.target===this)this.style.display='none'">
  <div class="modal" style="max-width:400px; text-align:center;">
    <h2>
      <span>Phone Guest Drop</span>
      <button class="secondary small" onclick="document.getElementById('qrModal').style.display='none'">Close</button>
    </h2>
    <p style="font-size:0.85rem; color:var(--muted); margin-top:0;">Scan with your phone camera on the same Wi-Fi to upload photos straight to the frame:</p>
    <img src="/api/qr/drop.png" alt="QR Code for Phone Upload" style="width:230px; height:230px; border-radius:10px; background:#fff; padding:8px; margin:0.4rem auto; display:block;">
    <p style="margin:0.6rem 0 0.8rem 0;"><a href="/drop" style="color:#93c5fd; font-weight:600;" id="dropUrlText"></a></p>
  </div>
</div>

<!-- Schedule Modal -->
<div class="modal-backdrop" id="scheduleModal">
  <div class="modal">
    <h2>
      <span>Slideshow Time-of-Day Schedule</span>
      <button class="secondary small" onclick="closeScheduleModal()">Close</button>
    </h2>
    <p style="font-size:0.84rem; color:var(--muted); margin-top:0;">
      When enabled, matching rules automatically switch the active slideshow during their time window. Outside scheduled windows, the frame falls back to your selected <b>Active Slideshow</b>.
    </p>
    <div style="background:#15181d; border:1px solid var(--border); border-radius:8px; padding:0.75rem; margin-bottom:1rem;">
      <div style="display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:0.6rem;">
        <label style="font-weight:600; cursor:pointer;"><input type="checkbox" id="quietEnabledCheck"> Nighttime Quiet Hours (Pause Refreshes)</label>
        <div style="display:flex; align-items:center; gap:0.45rem; font-size:0.85rem;">
          <span>From</span>
          <input type="time" id="quietStartInput" value="23:00">
          <span>to</span>
          <input type="time" id="quietEndInput" value="07:00">
        </div>
      </div>
      <div style="margin-top:0.5rem; font-size:0.83rem; color:var(--muted);">
        <label style="cursor:pointer;"><input type="checkbox" id="quietClearCheck"> Clear screen to white when quiet hours start (automatically resumes image in the morning)</label>
      </div>
    </div>

    <div style="margin-bottom:0.9rem; display:flex; align-items:center; justify-content:space-between;">
      <label style="font-weight:600; cursor:pointer;"><input type="checkbox" id="scheduleEnabledCheck"> Enable Automatic Slideshow Schedule</label>
      <button class="secondary small" onclick="addScheduleRow()">+ Add Time Rule</button>
    </div>
    <div id="scheduleRows"></div>
    <div style="display:flex; justify-content:flex-end; gap:0.6rem; margin-top:1rem;">
      <button onclick="saveSchedules()">Save Schedule</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
let state = { settings: null, photos: [], effectiveShow: 'Default', effectiveReason: 'manual', current: null, timer: null };

function openQrModal() {
  const url = `${window.location.origin}/drop`;
  const link = document.getElementById('dropUrlText');
  link.href = url;
  link.textContent = url;
  document.getElementById('qrModal').style.display = 'flex';
}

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

function getPhotoShows(name) {
  const shows = state.settings.slideshows || {};
  return Object.keys(shows).filter(s => Array.isArray(shows[s]) && shows[s].includes(name));
}

async function init() {
  const res = await fetch('/api/state');
  const data = await res.json();
  state.settings = data.settings;
  state.photos = data.photos;
  state.effectiveShow = data.effective_show;
  state.effectiveReason = data.effective_reason;

  const showLabel = state.effectiveShow === '__all__' ? 'All Library Photos' : state.effectiveShow;
  document.getElementById('liveStatusPill').textContent = `Showing: ${showLabel} (${state.effectiveReason})`;

  document.getElementById('orientationInput').value = state.settings.slideshow.orientation || 'horizontal';
  document.getElementById('intervalInput').value = state.settings.slideshow.interval_seconds;
  document.getElementById('shuffleInput').checked = state.settings.slideshow.shuffle;
  document.getElementById('simDims').textContent = isVertical() ? '480×800' : '800×480';

  populateShowDropdowns();
  renderSidebar();

  const urlSelect = new URLSearchParams(window.location.search).get('select');
  if (state.photos.length > 0) {
    let keep = state.current && state.photos.includes(state.current) ? state.current : state.photos[0];
    if (urlSelect && state.photos.includes(urlSelect)) {
      keep = urlSelect;
      window.history.replaceState({}, '', '/');
    }
    selectPhoto(keep);
  } else {
    document.getElementById('editorMain').style.display = 'none';
  }
}

function populateShowDropdowns() {
  const showNames = Object.keys(state.settings.slideshows || {});
  const activeSel = document.getElementById('activeShowSelect');
  const filterSel = document.getElementById('filterSelect');
  const prevFilter = filterSel.value || '__library__';

  activeSel.innerHTML = '';
  for (const name of showNames) {
    const count = (state.settings.slideshows[name] || []).length;
    activeSel.add(new Option(`${name} (${count})`, name));
  }
  activeSel.add(new Option(`All Library Photos (${state.photos.length})`, '__all__'));
  activeSel.value = state.settings.slideshow.active_slideshow || showNames[0] || '__all__';

  filterSel.innerHTML = '';
  filterSel.add(new Option(`All Library Photos (${state.photos.length})`, '__library__'));
  const unassignedCount = state.photos.filter(p => getPhotoShows(p).length === 0).length;
  filterSel.add(new Option(`Not in Any Slideshow (${unassignedCount})`, '__unassigned__'));
  for (const name of showNames) {
    const count = (state.settings.slideshows[name] || []).length;
    filterSel.add(new Option(`Slideshow: ${name} (${count})`, name));
  }
  if ([...filterSel.options].some(o => o.value === prevFilter)) {
    filterSel.value = prevFilter;
  }
}

function renderSidebar() {
  const filter = document.getElementById('filterSelect').value;
  const isCustomShow = filter !== '__library__' && filter !== '__unassigned__';
  document.getElementById('renameShowBtn').disabled = !isCustomShow;
  document.getElementById('deleteShowBtn').disabled = !isCustomShow || Object.keys(state.settings.slideshows).length <= 1;

  let visible = state.photos;
  if (filter === '__unassigned__') {
    visible = state.photos.filter(p => getPhotoShows(p).length === 0);
  } else if (isCustomShow) {
    const members = new Set(state.settings.slideshows[filter] || []);
    visible = state.photos.filter(p => members.has(p));
  }

  const list = document.getElementById('photoList');
  list.innerHTML = '';
  if (visible.length === 0) {
    list.innerHTML = `<div style="color:var(--muted); font-size:0.84rem; padding:0.6rem;">No photos in this view.</div>`;
    return;
  }

  for (const name of visible) {
    const div = document.createElement('div');
    div.className = 'photo-item' + (name === state.current ? ' active' : '');
    div.onclick = () => selectPhoto(name);
    const memberShows = getPhotoShows(name);
    const desc = (state.settings.overrides[name] || {}).description || '';
    const subParts = [];
    if (desc) subParts.push(desc);
    subParts.push(memberShows.length ? memberShows.join(', ') : 'Not in any slideshow');
    const subLabel = subParts.join(' • ');
    div.innerHTML = `
      <img src="/thumb/${encodeURIComponent(name)}" loading="lazy">
      <div class="photo-meta">
        <span title="${name}">${name}</span>
        <small title="${subLabel}">${subLabel}</small>
      </div>
    `;
    list.appendChild(div);
  }
}

function renderMembershipCheckboxes(filename) {
  const wrap = document.getElementById('membershipCheckboxes');
  wrap.innerHTML = '';
  const shows = state.settings.slideshows || {};
  for (const showName of Object.keys(shows)) {
    const checked = Array.isArray(shows[showName]) && shows[showName].includes(filename);
    const lbl = document.createElement('label');
    lbl.className = 'chip-check';
    lbl.innerHTML = `<input type="checkbox" value="${showName}" ${checked ? 'checked' : ''} onchange="quickToggleMembership('${showName}', this.checked)"> ${showName}`;
    wrap.appendChild(lbl);
  }
}

async function quickToggleMembership(showName, included) {
  if (!state.current) return;
  const res = await fetch('/api/slideshows/membership', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filename: state.current, slideshow: showName, included })
  });
  if (res.ok) {
    toast(included ? `Added to "${showName}"` : `Removed from "${showName}"`);
    await init();
  }
}

function selectPhoto(name) {
  state.current = name;
  renderSidebar();
  renderMembershipCheckboxes(name);
  document.getElementById('editorMain').style.display = 'flex';
  document.getElementById('activeFilename').textContent = name;
  document.getElementById('renameInput').value = name;
  document.getElementById('downloadLink').href = `/download/${encodeURIComponent(name)}`;

  const params = { ...state.settings.defaults, ...(state.settings.overrides[name] || {}) };
  document.getElementById('photoDescInput').value = params.description || '';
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
  const pigs = params.pigments || {};
  document.getElementById('pigRed').value = pigs.red ?? 1.0;
  document.getElementById('pigYellow').value = pigs.yellow ?? 1.0;
  document.getElementById('pigGreen').value = pigs.green ?? 1.0;
  document.getElementById('pigBlue').value = pigs.blue ?? 1.0;
  document.getElementById('pigBlack').value = pigs.black ?? 1.0;
  document.getElementById('pigWhite').value = pigs.white ?? 1.0;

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
  document.getElementById('pigRedVal').textContent = Number(document.getElementById('pigRed').value).toFixed(2);
  document.getElementById('pigYellowVal').textContent = Number(document.getElementById('pigYellow').value).toFixed(2);
  document.getElementById('pigGreenVal').textContent = Number(document.getElementById('pigGreen').value).toFixed(2);
  document.getElementById('pigBlueVal').textContent = Number(document.getElementById('pigBlue').value).toFixed(2);
  document.getElementById('pigBlackVal').textContent = Number(document.getElementById('pigBlack').value).toFixed(2);
  document.getElementById('pigWhiteVal').textContent = Number(document.getElementById('pigWhite').value).toFixed(2);
}

function resetPigments() {
  for (const id of ['pigRed', 'pigYellow', 'pigGreen', 'pigBlue', 'pigBlack', 'pigWhite']) {
    document.getElementById(id).value = 1.0;
  }
  onControlChange();
}

function currentFormParams() {
  return {
    description: document.getElementById('photoDescInput').value.trim(),
    fit_mode: document.getElementById('fitMode').value,
    rotate: parseInt(document.getElementById('rotateDeg').value, 10) || 0,
    flip_h: document.getElementById('flipH').checked,
    flip_v: document.getElementById('flipV').checked,
    centering: [parseFloat(document.getElementById('cx').value), parseFloat(document.getElementById('cy').value)],
    brightness: parseFloat(document.getElementById('brightness').value),
    saturation: parseFloat(document.getElementById('saturation').value),
    color_boost: parseFloat(document.getElementById('colorBoost').value),
    contrast: parseFloat(document.getElementById('contrast').value),
    bg_color: hexToRgb(document.getElementById('bgColor').value),
    pigments: {
      red: parseFloat(document.getElementById('pigRed').value),
      yellow: parseFloat(document.getElementById('pigYellow').value),
      green: parseFloat(document.getElementById('pigGreen').value),
      blue: parseFloat(document.getElementById('pigBlue').value),
      black: parseFloat(document.getElementById('pigBlack').value),
      white: parseFloat(document.getElementById('pigWhite').value)
    }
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
    p_red: p.pigments.red,
    p_yellow: p.pigments.yellow,
    p_green: p.pigments.green,
    p_blue: p.pigments.blue,
    p_black: p.pigments.black,
    p_white: p.pigments.white,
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

async function renameCurrentPhoto() {
  if (!state.current) return;
  const newName = document.getElementById('renameInput').value.trim();
  if (!newName || newName === state.current) return;
  const res = await fetch(`/api/rename/${encodeURIComponent(state.current)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ new_name: newName })
  });
  const data = await res.json();
  if (res.ok && data.ok) {
    toast(`Renamed to ${data.new_name}`);
    state.current = data.new_name;
    await init();
  } else {
    toast(data.error || 'Could not rename photo');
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
  await saveGlobal(true, false);
  await saveCurrentPhoto();
  const res = await fetch(`/api/show/${encodeURIComponent(state.current)}`, { method: 'POST' });
  if (res.ok) toast(`Displaying ${state.current} on e-ink screen (~25s)...`);
}

async function saveGlobal(silent = false, switchNow = false) {
  const interval = Math.max(5, parseInt(document.getElementById('intervalInput').value || '3600', 10));
  const shuffle = document.getElementById('shuffleInput').checked;
  const orientation = document.getElementById('orientationInput').value;
  const active_slideshow = document.getElementById('activeShowSelect').value;
  const res = await fetch('/api/slideshow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ interval_seconds: interval, shuffle, orientation, active_slideshow, switch_now: switchNow })
  });
  if (res.ok) {
    if (!silent) toast(`Saved slideshow settings`);
    await init();
  }
}

async function createSlideshow() {
  const name = prompt('New slideshow name:');
  if (!name || !name.trim()) return;
  const res = await fetch('/api/slideshows', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'create', name: name.trim() })
  });
  if (res.ok) {
    toast(`Created slideshow "${name.trim()}"`);
    await init();
    document.getElementById('filterSelect').value = name.trim();
    renderSidebar();
  }
}

async function renameSlideshow() {
  const oldName = document.getElementById('filterSelect').value;
  const newName = prompt(`Rename slideshow "${oldName}" to:`, oldName);
  if (!newName || !newName.trim() || newName.trim() === oldName) return;
  const res = await fetch('/api/slideshows', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'rename', old_name: oldName, new_name: newName.trim() })
  });
  if (res.ok) {
    toast(`Renamed to "${newName.trim()}"`);
    await init();
    document.getElementById('filterSelect').value = newName.trim();
    renderSidebar();
  }
}

async function deleteSlideshow() {
  const name = document.getElementById('filterSelect').value;
  if (!confirm(`Delete slideshow "${name}"? (Your photo files will stay in the library.)`)) return;
  const res = await fetch('/api/slideshows', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'delete', name })
  });
  if (res.ok) {
    toast(`Deleted slideshow "${name}" (photos kept)`);
    document.getElementById('filterSelect').value = '__library__';
    await init();
  }
}

async function uploadFiles(files) {
  if (!files.length) return;
  const form = new FormData();
  for (const f of files) form.append('files', f);
  const filter = document.getElementById('filterSelect').value;
  if (filter !== '__library__' && filter !== '__unassigned__') {
    form.append('target_slideshow', filter);
  }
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
  if (!state.current || !confirm(`Delete ${state.current} permanently from disk and all slideshows?`)) return;
  const res = await fetch(`/api/delete/${encodeURIComponent(state.current)}`, { method: 'DELETE' });
  if (res.ok) {
    toast(`Deleted ${state.current}`);
    state.current = null;
    await init();
  }
}

function openScheduleModal() {
  document.getElementById('quietEnabledCheck').checked = Boolean(state.settings.slideshow.quiet_hours_enabled);
  document.getElementById('quietStartInput').value = state.settings.slideshow.quiet_start || '23:00';
  document.getElementById('quietEndInput').value = state.settings.slideshow.quiet_end || '07:00';
  document.getElementById('quietClearCheck').checked = Boolean(state.settings.slideshow.quiet_clear_screen);
  document.getElementById('scheduleEnabledCheck').checked = Boolean(state.settings.slideshow.schedule_enabled);
  const container = document.getElementById('scheduleRows');
  container.innerHTML = '';
  for (const rule of (state.settings.schedules || [])) {
    addScheduleRow(rule);
  }
  document.getElementById('scheduleModal').style.display = 'flex';
}

function closeScheduleModal() {
  document.getElementById('scheduleModal').style.display = 'none';
}

function addScheduleRow(rule = null) {
  const r = rule || { slideshow: Object.keys(state.settings.slideshows)[0] || 'Default', start: '08:00', end: '18:00', days: [0,1,2,3,4,5,6], enabled: true };
  const showNames = Object.keys(state.settings.slideshows || {});
  const optionsHtml = [
    ...showNames.map(s => `<option value="${s}" ${r.slideshow === s ? 'selected' : ''}>${s}</option>`),
    `<option value="__all__" ${r.slideshow === '__all__' ? 'selected' : ''}>All Library Photos</option>`
  ].join('');
  const daysHtml = DAY_NAMES.map((d, idx) =>
    `<label><input type="checkbox" class="day-cb" value="${idx}" ${(r.days || []).includes(idx) ? 'checked' : ''}>${d}</label>`
  ).join('');

  const div = document.createElement('div');
  div.className = 'sched-row';
  div.innerHTML = `
    <select class="sched-show">${optionsHtml}</select>
    <input type="time" class="sched-start" value="${r.start || '08:00'}">
    <input type="time" class="sched-end" value="${r.end || '18:00'}">
    <label><input type="checkbox" class="sched-enabled" ${r.enabled !== false ? 'checked' : ''}> On</label>
    <button class="red small" onclick="this.parentElement.remove()">Remove</button>
    <div class="days-wrap">${daysHtml}</div>
  `;
  document.getElementById('scheduleRows').appendChild(div);
}

async function saveSchedules() {
  const rows = [...document.querySelectorAll('#scheduleRows .sched-row')];
  const schedules = rows.map(row => ({
    slideshow: row.querySelector('.sched-show').value,
    start: row.querySelector('.sched-start').value,
    end: row.querySelector('.sched-end').value,
    enabled: row.querySelector('.sched-enabled').checked,
    days: [...row.querySelectorAll('.day-cb:checked')].map(cb => parseInt(cb.value, 10))
  }));
  const schedule_enabled = document.getElementById('scheduleEnabledCheck').checked;
  const quiet_hours_enabled = document.getElementById('quietEnabledCheck').checked;
  const quiet_start = document.getElementById('quietStartInput').value || '23:00';
  const quiet_end = document.getElementById('quietEndInput').value || '07:00';
  const quiet_clear_screen = document.getElementById('quietClearCheck').checked;
  const res = await fetch('/api/schedules', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      schedule_enabled,
      quiet_hours_enabled,
      quiet_start,
      quiet_end,
      quiet_clear_screen,
      schedules
    })
  });
  if (res.ok) {
    toast('Saved slideshow schedule');
    closeScheduleModal();
    await init();
  }
}

async function syncCloudNow() {
  const btn = document.getElementById('cloudSyncBtn');
  if (!btn || btn.disabled) return;
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Syncing Cloud...';
  try {
    const res = await fetch('/api/sync', { method: 'POST' });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      toast(data.error || 'Cloud sync failed');
    } else {
      const n = (data.added || []).length;
      toast(n > 0 ? `Synced ${n} new photo${n === 1 ? '' : 's'} from cloud` : 'Cloud sync complete (no new photos)');
      if (typeof loadState === 'function') await loadState();
      else if (typeof init === 'function') await init();
    }
  } catch (e) {
    toast('Cloud sync request failed');
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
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

@app.route("/drop")
def drop_page():
    settings = load_settings()
    show_names = list(settings.get("slideshows", {}).keys())
    active_show = settings.get("slideshow", {}).get("active_slideshow", "")
    default_show = active_show if active_show in show_names else (show_names[0] if show_names else "")
    return render_template_string(DROP_TEMPLATE, show_names=show_names, default_show=default_show)

@app.route("/api/qr/drop.png")
def api_qr_drop():
    drop_url = f"{request.url_root.rstrip('/')}/drop"
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(drop_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", max_age=60)

@app.route("/docs")
@app.route("/docs/<slug>")
def docs_page(slug: str = "readme"):
    page_map = {s: (title, path) for s, title, path in DOC_PAGES}
    if slug not in page_map:
        abort(404)
    title, path = page_map[slug]
    md_text = path.read_text(encoding="utf-8") if path.is_file() else f"# {title}\nDocumentation file not found."
    body_html = markdown.markdown(md_text, extensions=["fenced_code", "tables"])
    rel_path = path.relative_to(BASE_DIR)
    return render_template_string(
        DOCS_TEMPLATE,
        pages=DOC_PAGES,
        active_slug=slug,
        page_title=title,
        body_html=body_html,
        rel_path=str(rel_path),
    )

@app.route("/now")
def now_page():
    return render_template_string(NOW_TEMPLATE)

@app.route("/api/control/<cmd>", methods=["POST"])
def api_control(cmd: str):
    if cmd not in {"next", "prev", "pause_toggle", "clear"}:
        abort(400)
    TRIGGER_FILE.write_text(f"cmd:{cmd}", encoding="utf-8")
    return jsonify({"ok": True})

@app.route("/api/current")
def api_current():
    data = {}
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["has_preview"] = PREVIEW_FILE.is_file()
    return jsonify(data)

@app.route("/api/current/preview.png")
def api_current_preview():
    if not PREVIEW_FILE.is_file():
        abort(404)
    return send_file(PREVIEW_FILE, mimetype="image/png", max_age=0)

@app.route("/api/current/original")
def api_current_original():
    if not STATE_FILE.exists():
        abort(404)
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        abort(404)
    fname = data.get("filename")
    if not fname:
        abort(404)
    path = safe_photo_path(fname)
    return send_from_directory(PHOTO_DIR, path.name, max_age=0)

@app.route("/api/state")
def api_state():
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    settings = load_settings()
    photos = list_all_library_photos()
    available = set(photos)
    for show_name, items in settings["slideshows"].items():
        settings["slideshows"][show_name] = [n for n in items if n in available]
    effective_show, effective_reason = resolve_active_slideshow(settings)
    return jsonify({
        "settings": settings,
        "photos": photos,
        "effective_show": effective_show,
        "effective_reason": effective_reason,
    })

THUMB_DIR = BASE_DIR / ".thumbs"
RENDER_LOCK = threading.Lock()

@app.route("/thumb/<path:filename>")
def serve_thumb(filename):
    path = safe_photo_path(filename)
    if path.suffix.lower() == ".svg":
        return send_from_directory(PHOTO_DIR, path.name, max_age=3600)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    thumb_path = THUMB_DIR / f"{path.name}.jpg"
    if not thumb_path.exists() or thumb_path.stat().st_mtime < path.stat().st_mtime:
        with RENDER_LOCK, Image.open(path) as img:
            if img.format == "JPEG":
                img.draft("RGB", (320, 320))
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((160, 160), Image.Resampling.BILINEAR)
            tmp_thumb = thumb_path.with_suffix(".tmp.jpg")
            img.save(tmp_thumb, format="JPEG", quality=80)
            tmp_thumb.replace(thumb_path)
    return send_file(thumb_path, mimetype="image/jpeg", max_age=3600)

@app.route("/photos/<path:filename>")
def serve_photo(filename):
    path = safe_photo_path(filename)
    try:
        rotate = int(request.args.get("rotate", 0)) % 360
    except ValueError:
        rotate = 0
    flip_h = request.args.get("flip_h", "0") == "1"
    flip_v = request.args.get("flip_v", "0") == "1"
    transform = {"rotate": rotate, "flip_h": flip_h, "flip_v": flip_v}

    if path.suffix.lower() == ".svg":
        if rotate == 0 and not flip_h and not flip_v:
            return send_from_directory(PHOTO_DIR, path.name)
        with RENDER_LOCK:
            rendered = prepare_image(path, {**transform, "bg_color": [255, 255, 255]})
            buf = io.BytesIO()
            rendered.save(buf, format="PNG")
            buf.seek(0)
        return send_file(buf, mimetype="image/png")

    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    cache_key = f"{path.stem}_r{rotate}_h{int(flip_h)}_v{int(flip_v)}.jpg"
    cached_path = THUMB_DIR / cache_key

    if not cached_path.exists() or cached_path.stat().st_mtime < path.stat().st_mtime:
        with RENDER_LOCK:
            if not cached_path.exists() or cached_path.stat().st_mtime < path.stat().st_mtime:
                with Image.open(path) as img:
                    if img.format == "JPEG":
                        img.draft("RGB", (1200, 1200))
                    img = ImageOps.exif_transpose(img).convert("RGB")
                    img = apply_image_transforms(img, transform)
                    img.thumbnail((1000, 1000), Image.Resampling.BILINEAR)
                    tmp_cached = cached_path.with_suffix(".tmp.jpg")
                    img.save(tmp_cached, format="JPEG", quality=86)
                    tmp_cached.replace(cached_path)

    return send_file(cached_path, mimetype="image/jpeg", max_age=300)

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
        "pigments": {
            k: float(request.args.get(f"p_{k}", 1.0))
            for k in ("red", "yellow", "green", "blue", "black", "white")
        },
        "brightness": float(request.args.get("brightness", 1.0)),
        "saturation": float(request.args.get("saturation", 0.6)),
        "color_boost": float(request.args.get("color_boost", 1.25)),
        "contrast": float(request.args.get("contrast", 1.08)),
        "bg_color": bg_color,
    }
    with RENDER_LOCK:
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
        "description": str(body.get("description", "")).strip(),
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
        "pigments": {
            k: float((body.get("pigments") or {}).get(k, 1.0))
            for k in ("red", "yellow", "green", "blue", "black", "white")
        },
    }
    save_settings(settings)
    return jsonify({"ok": True})

@app.route("/api/slideshows", methods=["POST"])
def api_slideshows():
    body = request.get_json(force=True)
    action = body.get("action")
    settings = load_settings()
    shows = settings["slideshows"]

    if action == "create":
        name = str(body.get("name", "")).strip()
        if not name or name == ALL_PHOTOS_KEY:
            abort(400)
        shows.setdefault(name, [])
    elif action == "rename":
        old_name = str(body.get("old_name", "")).strip()
        new_name = str(body.get("new_name", "")).strip()
        if old_name in shows and new_name and new_name != ALL_PHOTOS_KEY and new_name not in shows:
            shows[new_name] = shows.pop(old_name)
            if settings["slideshow"].get("active_slideshow") == old_name:
                settings["slideshow"]["active_slideshow"] = new_name
            for rule in settings.get("schedules", []):
                if rule.get("slideshow") == old_name:
                    rule["slideshow"] = new_name
    elif action == "delete":
        name = str(body.get("name", "")).strip()
        if name in shows and len(shows) > 1:
            shows.pop(name)
            if settings["slideshow"].get("active_slideshow") == name:
                settings["slideshow"]["active_slideshow"] = next(iter(shows.keys()))
    save_settings(settings)
    return jsonify({"ok": True})

@app.route("/api/slideshows/membership", methods=["POST"])
def api_membership():
    body = request.get_json(force=True)
    filename = Path(str(body.get("filename", ""))).name
    show_name = str(body.get("slideshow", ""))
    included = bool(body.get("included", False))
    settings = load_settings()
    if show_name in settings["slideshows"]:
        members = settings["slideshows"][show_name]
        if included and filename not in members:
            members.append(filename)
        elif not included and filename in members:
            members.remove(filename)
        save_settings(settings)
    return jsonify({"ok": True})

@app.route("/api/schedules", methods=["POST"])
def api_schedules():
    body = request.get_json(force=True)
    settings = load_settings()
    settings["slideshow"]["schedule_enabled"] = bool(body.get("schedule_enabled", False))
    settings["slideshow"]["quiet_hours_enabled"] = bool(body.get("quiet_hours_enabled", False))
    settings["slideshow"]["quiet_start"] = str(body.get("quiet_start", "23:00"))
    settings["slideshow"]["quiet_end"] = str(body.get("quiet_end", "07:00"))
    settings["slideshow"]["quiet_clear_screen"] = bool(body.get("quiet_clear_screen", False))
    settings["schedules"] = body.get("schedules", [])
    save_settings(settings)
    TRIGGER_FILE.write_text("", encoding="utf-8")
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
    active_show = body.get("active_slideshow")
    if active_show == ALL_PHOTOS_KEY or active_show in settings["slideshows"]:
        settings["slideshow"]["active_slideshow"] = active_show
    save_settings(settings)
    if body.get("switch_now"):
        TRIGGER_FILE.write_text("", encoding="utf-8")
    return jsonify({"ok": True})

@app.route("/api/upload", methods=["POST"])
def api_upload():
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    target_show = request.form.get("target_slideshow", "").strip()
    show_now = request.form.get("show_now", "") == "1"
    settings = load_settings()
    uploaded = []
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        raw_name = secure_filename(f.filename)
        if not raw_name:
            raw_name = f"photo_{int(time.time())}.jpg"
        suffix = Path(raw_name).suffix.lower()
        if suffix not in VALID_EXTS:
            continue
        dest = PHOTO_DIR / raw_name
        if dest.exists():
            dest = PHOTO_DIR / f"{Path(raw_name).stem}_{int(time.time())}{suffix}"
        f.save(dest)
        uploaded.append(dest.name)
        if target_show and target_show in settings["slideshows"]:
            if dest.name not in settings["slideshows"][target_show]:
                settings["slideshows"][target_show].append(dest.name)
    if uploaded and target_show:
        save_settings(settings)
    shown_now = False
    if uploaded and show_now:
        TRIGGER_FILE.write_text(uploaded[0], encoding="utf-8")
        shown_now = True
    return jsonify({"uploaded": uploaded, "shown_now": shown_now})

@app.route("/api/rename/<path:filename>", methods=["POST"])
def api_rename_photo(filename):
    path = safe_photo_path(filename)
    body = request.get_json(force=True)
    raw_new = str(body.get("new_name", "")).strip()
    if not raw_new:
        return jsonify({"ok": False, "error": "New filename cannot be empty"}), 400

    # Preserve original extension if user omitted it or changed to an invalid one
    orig_suffix = path.suffix
    candidate = Path(raw_new)
    if candidate.suffix.lower() not in VALID_EXTS:
        raw_new = f"{raw_new}{orig_suffix}"

    safe_new = secure_filename(raw_new)
    if not safe_new or Path(safe_new).suffix.lower() not in VALID_EXTS:
        return jsonify({"ok": False, "error": "Invalid filename"}), 400

    target = (PHOTO_DIR / safe_new).resolve()
    if target.parent != PHOTO_DIR.resolve():
        return jsonify({"ok": False, "error": "Invalid path"}), 400
    if target == path:
        return jsonify({"ok": True, "new_name": path.name})
    if target.exists():
        return jsonify({"ok": False, "error": f"A file named '{safe_new}' already exists"}), 409

    path.rename(target)

    old_thumb = THUMB_DIR / f"{path.name}.jpg"
    new_thumb = THUMB_DIR / f"{target.name}.jpg"
    if old_thumb.exists():
        old_thumb.rename(new_thumb)

    settings = load_settings()
    if path.name in settings["overrides"]:
        settings["overrides"][target.name] = settings["overrides"].pop(path.name)
    for show_name, members in settings["slideshows"].items():
        settings["slideshows"][show_name] = [
            target.name if m == path.name else m for m in members
        ]
    save_settings(settings)

    if STATE_FILE.exists():
        try:
            cur_state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if cur_state.get("filename") == path.name:
                cur_state["filename"] = target.name
                tmp_state = STATE_FILE.with_suffix(".tmp")
                tmp_state.write_text(json.dumps(cur_state, indent=2) + "\n", encoding="utf-8")
                tmp_state.replace(STATE_FILE)
        except Exception:
            pass

    return jsonify({"ok": True, "new_name": target.name})

@app.route("/api/delete/<path:filename>", methods=["DELETE"])
def api_delete(filename):
    path = safe_photo_path(filename)
    path.unlink(missing_ok=True)
    for cached in THUMB_DIR.glob(f"{path.stem}_r*.jpg"):
        cached.unlink(missing_ok=True)
    for cached in THUMB_DIR.glob(f"svg_{path.stem}_*.png"):
        cached.unlink(missing_ok=True)
    (THUMB_DIR / f"{path.name}.jpg").unlink(missing_ok=True)
    settings = load_settings()
    settings["overrides"].pop(path.name, None)
    for show_name, members in settings["slideshows"].items():
        if path.name in members:
            members.remove(path.name)
    save_settings(settings)
    return jsonify({"ok": True})

SYNC_LOCK = threading.Lock()

@app.route("/api/sync", methods=["POST"])
def api_sync_cloud():
    if not SYNC_LOCK.acquire(blocking=False):
        return jsonify({"ok": False, "error": "Cloud sync already in progress"}), 409
    try:
        before = set(list_all_library_photos())
        sync_script = BASE_DIR / "cloud_sync.py"
        if not sync_script.is_file():
            return jsonify({"ok": False, "error": "cloud_sync.py not found"}), 404
        res = subprocess.run(
            [sys.executable, str(sync_script)],
            capture_output=True,
            text=True,
            timeout=300,
        )
        after = set(list_all_library_photos())
        added = sorted(after - before)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or "Sync failed").strip().splitlines()[-1]
            return jsonify({"ok": False, "error": err, "added": added}), 500
        return jsonify({"ok": True, "added": added, "output": res.stdout.strip()})
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": "Cloud sync timed out"}), 504
    finally:
        SYNC_LOCK.release()

@app.route("/api/show/<path:filename>", methods=["POST"])
def api_show_now(filename):
    path = safe_photo_path(filename)
    TRIGGER_FILE.write_text(path.name, encoding="utf-8")
    return jsonify({"ok": True})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=True)
