# Slideshows, Photo Library & Schedules

## Photo Library vs. Slideshows
All uploaded images are stored once in `~/pictureframe/photos/`. Slideshows are lightweight playlists stored in `settings.json` rather than separate folders:
* A photo can belong to **multiple slideshows** at the same time.
* A photo can belong to **zero slideshows** (visible under **Not in Any Slideshow** in the sidebar filter) so you can keep seasonal or work-in-progress photos ready without showing them.
* **Delete Slideshow** removes only the playlist entry—your image files stay untouched in `~/pictureframe/photos/`.
* **Delete File from Disk** permanently deletes the image file and cleans up its overrides and slideshow memberships.

## Managing Slideshows
* **+ New Show:** Creates a new named slideshow. Uploading files while viewing a specific slideshow automatically adds those new uploads to that slideshow.
* **Rename / Delete:** Available whenever a custom slideshow is selected in the sidebar filter dropdown.
* **Active Slideshow (Top Bar):** Choose which slideshow plays when no schedule rule is active (or choose **All Library Photos** to cycle through every file in `photos/`), then click **Apply & Save** to switch immediately.

## Time-of-Day Schedules
Click **Schedule** in the top bar to automate slideshow switching:
1. Check **Enable Automatic Schedule**.
2. Click **+ Add Time Rule**, select a target slideshow, set **Start** and **End** times (`HH:MM`), and check the active days (`Mon`–`Sun`).
3. **Overnight Rules Supported:** If End time is earlier than Start time (e.g., `20:00` to `07:00`), the rule spans midnight automatically.
4. **Fallback Behavior:** Whenever current time does not match any enabled rule, `frame.py` automatically falls back to the manual **Active Slideshow**.

## 4. Nighttime Quiet Hours
Open **Schedule** in the top bar to enable **Nighttime Quiet Hours**:
* Set a **From** and **To** time window (supports overnight spans such as `23:00` to `07:00`).
* Automatic e-ink screen flashes pause during quiet hours (`/now` displays a **QUIET HOURS** status badge).
* Optionally check **Clear screen to white when quiet hours start** to blank the display overnight and automatically resume showing photos in the morning.
