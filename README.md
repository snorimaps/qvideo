# qvideo (qPano)

A lightweight, **zero-external-dependency** QGIS plugin for **QGIS 3 & QGIS 4** that plays georeferenced videos (`.mp4` + `.gpx`) — both **regular flat** and **360° equirectangular** — docked side by side with the QGIS map canvas, with bidirectional cursor and view synchronization.

**Version:** `0.1.0`  
**Author:** Srikanth Nori  
GeoVista Technologies - geovista[dot]in

![qvideo running side by side in QGIS](docs/screenshot.jpg)

---

## Compatibility

| QGIS Version | Status | Notes |
| :--- | :--- | :--- |
| **QGIS 2.x** | Not supported | QGIS 2 uses Python 2 / PyQt4, which are not supported. |
| **QGIS 3.x** (`3.22+`) | Supported | Uses PyQt5 / Qt5 (`QAbstractVideoSurface` + OpenGL 2.0 shader or CPU fallback). Tested on QGIS 3.34.10 LTR. |
| **QGIS 4.x** | Supported | Uses PyQt6 / Qt6 (`QVideoSink` + `QAudioOutput` + `QtOpenGLWidgets`). `supportsQt6=True`. Tested on QGIS 4.2.0. |

---

## Major Features

- **Regular & 360° equirectangular video playback**
  - Automatic detection of 360° spherical metadata directly from MP4 atoms (fast box parser — handles multi-gigabyte 4K videos without loading the file into memory).
  - Smooth interactive pan, tilt, scroll-wheel zoom (FOV), and view reset via a native `QOpenGLWidget` + GLSL fragment shader (with an automatic `numpy`/`QPainter` fallback if OpenGL is unavailable).
  - Manual `Auto` / `360°` / `Regular` mode selector.
- **Zero external dependencies**
  - Uses only QGIS's bundled Qt/PyQt modules (`QtMultimedia`, `QtOpenGL`, `QtSvg`), `numpy`, and Python's standard library — **no `pip install`, no OpenCV, no ffmpeg, no PyQtWebEngine required**.
- **QGIS 3 & QGIS 4 compatible**
  - Works on both **QGIS 3.22+ (PyQt5 / Qt5)** and **QGIS 4.x (PyQt6 / Qt6)** via a dedicated compatibility layer (`compat.py`).
- **Bidirectional map ↔ video synchronization**
  - Live position marker and translucent **360° FOV view cone** on the map canvas that rotates in real time as you pan/zoom inside the video.
  - **Pick on Map** tool: click near any track on the map to switch to that video and seek straight to that location.
  - Auto-pan (**Follow**) toggle to keep the marker inside the map viewport.
  - Track automatically added to the QGIS Layers panel as a `LineString` memory layer (`EPSG:4326`) on load, and zoomed neatly to the start point.
- **Intuitive sync & mismatch alignment tools**
  - Automatically detects UTC timestamp and duration mismatches and prompts on screen with quick-align options.
  - **Anchor Here (Landmark Sync):** pause at a recognizable landmark (e.g., road markings, bridge, intersection), click **Anchor Here**, then click that exact spot on the map to pin the offset.
  - **Motion Start:** align the current frame to the point where GPS speed first picks up (`> 3.6 km/h`).
  - **Visual Dual-Timeline strip:** displays the **Video** and **GPX** bars stacked with a live playhead — drag the amber GPX bar left or right to align live while watching the marker move along the road.
  - **Automatic sidecar persistence:** saves sync offset and mode to `<video>.qpano.json` next to each video so you only sync once.
- **Playlist support**
  - Load multiple video/GPX pairs (with automatic basename `.gpx` pairing), switch between them, skip prev/next, remove, or clear.
- **Playback controls & on-screen overlays (OSD)**
  - Uniform monochrome SVG controls: previous/next video, **frame-by-frame prev/next frame**, play/pause, stop, playback speed (`0.25x`–`4x`), mute/volume, snapshot export, and add GPX layer.
  - Non-overlapping **OSD** overlay toggles: UTC Timestamp, Elapsed Time, Coordinates (Lat/Lon), Frame #, and Renderer (`OpenGL GPU` / `CPU Fallback`).

---

## Installation

### Option 1: Copy plugin folder (Recommended)
1. Clone or download this repository.
2. Copy the `qpano` folder into your QGIS profile's `python/plugins/` directory:
   - **Windows (QGIS 3):** `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\qpano`
   - **Windows (QGIS 4):** `%APPDATA%\QGIS\QGIS4\profiles\default\python\plugins\qpano`
   - **macOS (QGIS 3/4):** `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/qpano` (or `QGIS4`)
   - **Linux (QGIS 3/4):** `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/qpano` (or `QGIS4`)
   - **Portable QGIS:** `<portable-root>/profiles/default/python/plugins/qpano`
3. Restart QGIS (or reload plugins).
4. Go to **Plugins → Manage and Install Plugins → Installed** and enable **qPano**.

### Option 2: Install from ZIP
1. Zip the `qpano/` directory (so `qpano/__init__.py` and `qpano/metadata.txt` are inside the top-level `qpano/` folder).
2. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**, select the zip file, and click **Install Plugin**.

---

## Quick Usage

1. Click the **qPano** toolbar icon to open the side-by-side dock panel.
2. Click **Add Video(s)** and select one or more `.mp4` files (matching `<basename>.gpx` files are paired automatically, or use **Pair GPX** to pick one manually).
3. If timestamps differ, use the prompt banner, **Anchor Here**, **Motion Start**, or drag the amber **GPX** bar on the dual timeline to align.
4. Drag inside a 360° video to look around, scroll to zoom FOV, double-click to reset view, and toggle **Pick on Map** to jump anywhere along the route.

---

## Project Structure

```text
qvideo/
├── qpano/
│   ├── __init__.py          # Plugin entry point
│   ├── metadata.txt         # QGIS 3.22–4.99 metadata (supportsQt6=True)
│   ├── plugin.py            # Toolbar / menu / dock lifecycle
│   ├── compat.py            # Qt5 (PyQt5) & Qt6 (PyQt6) compatibility layer
│   ├── core/                # Pure-Python MP4 box parser, GPX parser, sync & playlist
│   ├── player/              # QtMultimedia decoder + OpenGL 360°/flat viewer
│   ├── map/                 # QGIS rubber band tracks, FOV cone & click-to-seek tool
│   ├── ui/                  # Dock widget, dual-timeline bar & vector SVG icons
│   └── resources/           # Toolbar icon
├── tests/                   # Standalone core unit tests
├── docs/screenshot.jpg      # Sample screenshot
└── README.md
```

---

## Running Core Tests

The core metadata, GPX, sync, motion-start, and sidecar tests run without a QGIS GUI:

```bash
python -m unittest discover -s tests -v
```

*(If running on your own sample MP4 + GPX, place them in `test/Sample_Test/`.)*
