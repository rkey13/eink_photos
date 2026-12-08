# Hardware, Orientations & Rear Buttons

## Display & Orientation Modes
The Pimoroni Inky Impression 7.3" (2025) uses an **800×480** E Ink Spectra 6 panel. Set the physical mounting orientation in the Studio header:
* `Horizontal (800×480)` — Standard landscape orientation (USB ports/buttons on standard side).
* `Horizontal Flipped (180°)` — Upside-down landscape mounting; rotates output `180°`.
* `Vertical (480×800)` — Portrait mounting; composes onto a `480×800` logical canvas and rotates `90°` for the panel buffer.
* `Vertical Flipped (480×800)` — Opposite portrait mounting; composes onto `480×800` and rotates `270°`.

## Physical Rear Buttons
`frame.py` monitors the four tactile buttons on the back of the Inky Impression via `gpiod` on `/dev/gpiochip0`:

| Button | BCM Pin | Action |
| :--- | :--- | :--- |
| **A** | GPIO 5 | Advance immediately to the **next** photo |
| **B** | GPIO 6 | Go back to the **previous** photo |
| **C** | GPIO 16 | **Pause / Resume** automatic slideshow timer |
| **D** | GPIO 24 | **Clear screen to white** and pause slideshow |

## E-Ink Refresh Behavior
* Full 6-color Spectra 6 waveform updates take approximately **20–25 seconds** and flash intentionally to clear pigment ghosting.
* Always shut down cleanly (`sudo shutdown -h now`) before unplugging power so the SD card and `settings.json` remain intact.

## Web & Button Parity
* Remote actions on /now map to the same state machine in frame.py as physical rear buttons A (Next), B (Previous), C (Pause/Resume), and D (Clear & Pause).
