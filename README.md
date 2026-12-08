# Inky Impression 7.3" Spectra 6 Picture Frame

A self-hosted digital picture frame controller and web configuration studio built for the **Raspberry Pi Zero 2 W** and **Pimoroni Inky Impression 7.3" (2025 Spectra 6, 800×480)** e-ink display.

## Key Features
* **Web Preview & Configuration Studio (`http://<pi-ip>:5000/`):** Live Floyd-Steinberg 6-color Spectra 6 dithering simulation, interactive crop box, per-image rotation/flipping, and pre-dither brightness/color/contrast tuning.
* **Live "Now on Display" View (`http://<pi-ip>:5000/now`):** Auto-refreshing status page showing the exact dithered image currently on the e-ink screen alongside the original source file, active slideshow, and playback state.
* **Built-In Documentation Reader (`http://<pi-ip>:5000/docs`):** Renders this `README.md` and the `docs/` guides directly from the Pi.
* **Multi-Slideshow Library & Schedules:** Organize photos into multiple named slideshows (or keep them unassigned in the library without deleting files) and automate slideshow switching by time of day and day of week.
* **4-Orientation & SVG Support:** Supports `horizontal`, `horizontal_flipped`, `vertical` (480×800), and `vertical_flipped`, plus vector `.svg` rendering via `cairosvg`.
* **Physical Rear Button Controls:** Instant Next, Previous, Pause/Resume, and Clear-to-White controls using Linux `gpiod` (`/dev/gpiochip0`).

## Project Layout
```text
~/pictureframe/
├── processor.py          # Image transforms, fit modes, Spectra 6 palette & dithering
├── frame.py              # E-ink display loop, GPIO button listener & schedule watcher
├── web.py                # Flask web studio (/), live display (/now) & docs (/docs)
├── settings.json         # Slideshow configs, schedules, defaults & per-photo overrides
├── photos/               # Photo & SVG library
├── docs/                 # Detailed Markdown documentation guides
├── current_state.json    # Runtime state of currently displayed image (git-ignored)
└── current_preview.png   # Cached preview of current e-ink render (git-ignored)
```

## Systemd Services
Two background services start automatically on boot:
* `pictureframe.service` — Runs `frame.py` to drive the e-ink panel and rear buttons.
* `pictureframe-web.service` — Runs `web.py` on port `5000`.

### Useful Commands
```bash
# Check status of both services
systemctl status pictureframe.service pictureframe-web.service --no-pager

# Restart after code edits
sudo systemctl restart pictureframe-web.service pictureframe.service

# Follow live logs
journalctl -u pictureframe.service -u pictureframe-web.service -f
```
