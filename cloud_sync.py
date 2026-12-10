#!/usr/bin/env python3
"""Pull new photos from configured rclone remotes (Google Drive, iCloud Photos) into ~/pictureframe/photos."""
import json
import os
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PHOTOS_DIR = BASE_DIR / "photos"
SETTINGS_FILE = BASE_DIR / "settings.json"
ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".svg"}

SOURCES = [
    {
        "name": "Google Drive",
        "enabled": True,
        "remote": "gdrive:PictureFrame",
        "slideshows": ["Default"],
        "extra_args": ["--drive-skip-gdocs"],
    },
    {
        "name": "iCloud Photos",
        "enabled": False,
        "remote": "icloudphotos:PrimarySync/PictureFrame",
        "slideshows": ["Default"],
        "extra_args": ["--iclouddrive-service", "photos"],
    },
]


def load_settings() -> dict:
    if SETTINGS_FILE.is_file():
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    return {"slideshows": {"Default": []}, "overrides": {}}


def save_settings(data: dict) -> None:
    tmp = SETTINGS_FILE.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)


def sync_source(src: dict) -> list[str]:
    if not src.get("enabled"):
        return []
    PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
    before = {p.name for p in PHOTOS_DIR.iterdir() if p.is_file()}

    include_flags = []
    for ext in sorted(ALLOWED_EXTS):
        include_flags.extend(["--include", f"*{ext}", "--include", f"*{ext.upper()}"])

    cmd = [
        "rclone",
        "copy",
        src["remote"],
        str(PHOTOS_DIR),
        "--ignore-existing",
        "--max-depth",
        "2",
        "--transfers",
        "1",
        "--checkers",
        "2",
        "--buffer-size",
        "4M",
        *include_flags,
        *src.get("extra_args", []),
    ]
    print(f"[cloud_sync] Running: {' '.join(cmd)}")
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if res.returncode != 0:
        print(f"[cloud_sync] Error syncing {src['name']}: {res.stderr.strip()}")
        return []

    after = {p.name for p in PHOTOS_DIR.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_EXTS}
    return sorted(after - before)


def main() -> None:
    all_added = []
    for src in SOURCES:
        added = sync_source(src)
        if added:
            print(f"[cloud_sync] {src['name']}: downloaded {len(added)} new photo(s): {added}")
            all_added.append((src["name"], added, src.get("slideshows", ["Default"])))

    if not all_added:
        print("[cloud_sync] No new photos found.")
        return

    settings = load_settings()
    slideshows = settings.setdefault("slideshows", {"Default": []})
    for _, filenames, target_shows in all_added:
        for show in target_shows:
            items = slideshows.setdefault(show, [])
            for fn in filenames:
                if fn not in items:
                    items.append(fn)
    save_settings(settings)
    print("[cloud_sync] Updated settings.json with newly synced photos.")


if __name__ == "__main__":
    main()
