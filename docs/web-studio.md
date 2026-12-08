# Using the Web Studio & Now Playing Page

Open `http://<pi-ip>:5000` from any desktop or phone browser on your local network.

## 1. Studio Workspace (`/`)
* **Left Sidebar:** Filter your photo library by **All Library Photos**, **Not in Any Slideshow**, or any **named slideshow**. Upload `.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`, or `.svg` files using **+ Upload Photos / SVGs**.
* **Source Image & Crop Window:** Displays the image after EXIF correction and any per-image rotation/flip. When **Crop to Fill** is active, the yellow dashed rectangle previews the exact region that will fill the screen.
* **Simulated Spectra 6 E-Ink:** Renders a real-time Floyd-Steinberg dithered preview using the Spectra 6 reflective pigment palette (Black, White, Yellow, Red, Blue, Green).

## 2. Per-Image Controls
* **Included in Slideshows:** Toggle pill checkboxes to include or exclude the selected photo from one or more slideshows without deleting the underlying file.
* **Scaling / Fit Mode:**
  * `Crop to Fill` — Fills the entire 800×480 (or 480×800) frame using the **Horizontal (X)** and **Vertical (Y)** crop center sliders.
  * `Shrink to Fit (Blend Background)` — Fits the entire photo without cropping and fills margins with a blurred, feathered version of the photo.
  * `Shrink to Fit (Solid Letterbox)` — Fits the entire photo and pads borders with the **Letterbox Mat Color**.
  * `Stretch to Fill` — Stretches the image to exact display dimensions.
* **Rotate & Flip:** Rotate clockwise (`0°`, `90°`, `180°`, `270°`) and **Flip Horizontal** or **Flip Vertical** before cropping and dithering.
* **Pre-Dither Image Tuning:**
  * `Pre-Dither Brightness` (`0.25` – `1.80`) — Darken overexposed highlights or brighten dim shadows before quantization.
  * `E-Ink Dither Saturation` (`0.00` – `1.00`) — Blends between Pimoroni's desaturated and saturated Spectra 6 target palettes.
  * `Pre-Dither Color Boost` (`0.50` – `2.00`) — Enhances color separation so subtle hues survive 6-color quantization.
  * `Contrast` (`0.60` – `1.80`) — Adjusts tonal punch prior to dithering.

## 3. Saving & Immediate Push
* **Save Photo & Slideshows:** Saves per-photo adjustments into `settings.json` under `"overrides"`.
* **Display on Frame Now:** Saves current settings and immediately interrupts the slideshow timer to push the image to the e-ink screen (~25 seconds refresh).
* **Reset Image Adjustments:** Removes the photo's custom override and reverts to `"defaults"`.

## 4. Now on Display (`/now`)
Click **Now on Display** in the header (or visit `/now`) to see what is currently shown on the physical frame, including the Spectra 6 render, original image, active slideshow name, trigger source (`manual` or `schedule`), playback state (`PLAYING`, `PAUSED`, `CLEARED`), and a direct **Edit in Studio** shortcut.

## 5. Phone Guest Drop & QR Code (`/drop`)
Click **Phone QR** (in the Studio or Now Playing header) or visit `http://<pi-ip>:5000/drop` on a phone connected to the same Wi-Fi:
* Scan the generated QR code with any smartphone camera to open the simplified mobile upload page.
* Pick multiple photos from your phone's camera roll (duplicate filenames from phone cameras like `IMG_1234.JPG` are automatically suffixed with a timestamp so existing files are never overwritten).
* Choose which slideshow receives the photos and optionally push the first photo onto the frame immediately.

## 6. Remote Controls on /now, Renaming & Descriptions
* Use **Previous**, **Pause / Resume**, **Next**, **Clear Screen**, and the **Active Slideshow** selector directly beneath the live display preview on /now.
* Rename photo files safely from the Photo Settings header and attach a **Description / Caption** that appears in the Studio sidebar and under the active image on /now.
