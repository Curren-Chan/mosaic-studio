# Mosaic Studio — AI Auto-Detect Mosaic & Blur Editor

🇯🇵 [日本語](README.md) | 🇺🇸 English

**Mosaic Studio** is a lightweight, **100% offline** PySide6 desktop image editor for quickly applying pixelation (mosaic) or Gaussian blur to specific regions of images.  
It bundles both **Anime / Illustration** and **Real-photo (NudeNet)** AI auto-detection models, supporting everything from **one-click batch Full-Auto folder processing** to manual fine-tuning with rotatable boxes and freehand brushes.

| AI Detection & Rotatable Candidate Boxes | After Batch/One-Click Mosaic Application |
| :---: | :---: |
| ![AI candidate boxes with rotation and resize handles](docs/images/screenshot-candidates.png) | ![Image after applying pixel mosaic to candidates](docs/images/screenshot-mosaic.png) |

---

## Download & Quick Start (Windows 64-bit, No Installation Required)

No Python setup or extra downloads are needed—**both AI models and runtime libraries are bundled inside the ZIP**.

1. Download `MosaicStudio-v1.1.0-win64.zip` from **[GitHub Releases (Latest)](https://github.com/Curren-Chan/mosaic-studio/releases/latest)**
   - *Tip: Download the `.zip` from **Releases**, not the green `Code` button at the top of the repo.*
2. Right-click the ZIP file → **Extract All...** to any folder
   - *Do not launch the executable directly from inside an unextracted ZIP.*
3. Double-click **`MosaicStudio.exe`**
   - If Windows Defender SmartScreen appears on first launch, click **More info → Run anyway**.
4. Drag & drop an image or folder onto the window and click **Full Auto** (`▶ フルオート`) to detect, apply mosaic, and save copies into `<folder>_mosaic`.

> ⚠ **Important**: AI detection is not 100% accurate and may miss or misdetect regions. Always visually inspect the output images before publishing or uploading. All processing stays completely local on your PC—no images are ever uploaded.

---

## Step-by-Step Operation Guide

### Workflow A: Batch Full-Auto for an Entire Folder (Recommended)
1. **Open a folder**: Drag & drop a folder onto the window (or press `Ctrl + Shift + O`). All images directly inside that folder are listed in the left panel.
2. **Click `▶ フルオート` (Full Auto / `Ctrl + Shift + A`)**:
   - Processes every image in the folder: **Detect → Auto-size mosaic (1% of longest side) → Save into `<folder>_mosaic`** with original filenames.
   - **Originals are never overwritten.** Images with 0 detections are copied unchanged so your set stays complete.
3. **Review & Touch Up Missed Areas**:
   - When finished, the left panel switches to the output folder and displays a summary listing any images with 0 detections or errors.
   - Click those images in the list, paint missed spots with the **Brush** or **Rectangle** tool, and press `Ctrl + S` to update only the copy in the output folder.

### Workflow B: Inspect & Adjust Boxes One Image at a Time
1. **Open an image**: Drag & drop an image, press `Ctrl + O`, or paste from clipboard (`Ctrl + V`).
2. **Click `候補を検出` (Detect Candidates / `Ctrl + D`)**: Candidate regions appear as orange dashed boxes (the image is not modified yet).
3. **Fine-tune boxes**:
   - **Click** a box to select it (turns cyan with square resize handles and a top circular rotation handle).
   - **Drag inside** to move; **drag handles** to resize (`Shift` keeps aspect ratio) or rotate (`Shift` snaps to 15°; `Alt + Mouse Wheel` also rotates).
   - **Right-click** a box to remove false positives. Hold `Shift + Drag` to manually draw mosaic/blur even over an existing candidate box.
4. **Click `候補をすべて適用` (Apply All Candidates / `Ctrl + Enter`)** and save (`Ctrl + S` / `Ctrl + Shift + S`).

### Workflow C: Switch Models & Target Labels
- Switch between **Anime / Illustration** (`アニメ・イラスト`, default) and **Real-photo (`実写 (NudeNet)`)** in the second toolbar row.
- Choose which anatomical targets to include from **Edit → Detection Targets** (breasts/nipples are excluded by default). All preferences are remembered across sessions.

---

## Key Features

1. **Manual Selection Tools**
   - **Rectangle Selection**: Apply mosaic/blur to dragged rectangular areas.
   - **Brush Selection**: Freehand brush with adjustable diameter (`2–200 px`).
2. **Effects & Intensity Controls**
   - **Pixel Mosaic**: Block size (`2–100 px`), averaging all pixel colors inside each block. Automatically defaults to **1% of the image's longest edge** (minimum `2 px` for images ≤ 200 px) when opening an image.
   - **Gaussian Blur**: Smooth blur with adjustable radius.
3. **Undo / Redo History**
   - Up to 30 steps (automatically trims oldest entries to stay within ~1 GB memory for very large images).
   - Undoing "Apply All Candidates" restores the candidate boxes as well so you can tweak and re-apply.
4. **Navigation & Viewing**
   - **Zoom**: Mouse wheel centered on cursor (`Ctrl + +` / `Ctrl + -`).
   - **Pan**: Hold `Space + Drag` or Middle Mouse Button Drag.
   - **Fit / Actual Size**: `Ctrl + 0` (Fit to window) / `Ctrl + 1` (100% zoom).
5. **File I/O, EXIF & Clipboard**
   - Supports PNG, JPEG, WebP, BMP, TIFF, ICO, and GIF (read-only; saving prompts to export as PNG).
   - Preserves DPI and ICC color profiles, and automatically applies EXIF orientation on load.
   - Configurable JPEG / WebP save quality (default `95`).
   - Clipboard support (`Ctrl + V` to open image, `Ctrl + C` to copy edited image).
6. **Dark & Light Themes**
   - One-click switch in the side panel or **View → Theme** (persisted across restarts).
7. **Orientation-Aware Rotated Boxes & Tuning**
   - Supports rotated bounding boxes (`Re-detect`, `Contour / GrabCut` [default], `Edge orientation`, or `Axis-aligned`).
   - Adjustable **Confidence** threshold and **Margin** expansion.
8. **Command-Line Batch Mode (Source / Developer Execution)**
   ```powershell
   python -m mosaic_editor.cli <image_folder>
   python -m mosaic_editor.cli <image_folder> --model nudenet --shape none --targets male,female,anus,breast --overwrite
   ```
   Run `python -m mosaic_editor.cli --help` for all options.

---

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + O` | Open image file |
| `Ctrl + Shift + O` | Open folder (show image list) |
| `Ctrl + S` | Save |
| `Ctrl + Shift + S` | Save As |
| `Ctrl + C` | Copy edited image to clipboard |
| `Ctrl + V` | Paste image from clipboard |
| `Ctrl + Z` | Undo |
| `Ctrl + Y` | Redo |
| `Ctrl + +` / Wheel Up | Zoom in |
| `Ctrl + -` / Wheel Down | Zoom out |
| `Ctrl + 0` | Fit to window |
| `Ctrl + 1` | Actual size (100%) |
| `Space + Drag` | Pan canvas |
| `Ctrl + D` | Auto-detect candidates |
| `Ctrl + Enter` | Apply all candidates |
| `Ctrl + Shift + A` | Full Auto (Detect → Apply → Save; batch folder into `<folder>_mosaic`) |
| Right-click on box | Remove single candidate box |
| Click / Drag box | Select / Move / Resize (handles) / Rotate (top handle) |
| `Shift + Drag` | Manual selection over candidate box (or constrain aspect / 15° snap on handles) |
| `Alt + Wheel` | Rotate selected candidate box |

---

## Developer Guide (Running from Source & Building)

### Run from Source
- Double-click **`run.bat`** (recommended) or **`main.pyw`** (no console), or run:
  ```powershell
  pip install -r requirements.txt
  python main.py
  python main.py sample.png
  ```

### Enable AI Auto-Detection from Source
Optional dependencies are not in `requirements.txt` (manual tools work without them):
- Install ONNX Runtime: `pip install onnxruntime`
- Download Anime/Illustration model (~45 MB from Hugging Face with SHA-256 verification):
  ```powershell
  python scripts\download_model.py
  ```
- Real-photo (NudeNet) model:
  ```powershell
  pip install --no-deps nudenet
  ```
  *`--no-deps` prevents `opencv-python-headless` from conflicting with `opencv-python`.*

### Run Tests & Build Windows Release ZIP
```powershell
.\scripts\verify.ps1                 # Run automated test suite
.\scripts\build_release.ps1          # Clean venv build + exe smoke test + ZIP packaging
```

See [docs/development.md](docs/development.md) for architecture details (in Japanese).

---

## License

Licensed under the MIT License ([LICENSE](LICENSE)).  
See [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt) for licenses of bundled libraries (PySide6/Qt LGPL-3.0-only, OpenCV, NumPy, ONNX Runtime) and AI models (`deepghs/anime_censor_detection`, `NudeNet`).
