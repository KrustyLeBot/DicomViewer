# DICOM Viewer

DICOM viewer for local folders, in two versions:

| Version | What it is |
|---|---|
| Desktop | Windows app (Python + PySide6), a single exe with no install. Source in [`desktop/`](desktop/). |
| Web | Browser app (Svelte + Vite, WebAssembly codecs), self-hosted with Docker. Source in [`web/`](web/). |

![CT slice with its segmentation drawn on top, the study tree with linked objects, and the tag table](docs/screenshots/viewer.png)

![Structured report rendered as a readable page, with evidence thumbnails](docs/screenshots/sr.png)

The screenshots show the web app with its built-in demo case, a synthetic phantom (no patient data).

Both versions do the same thing:

- Scan a folder recursively and group instances by Study Instance UID.
- Nest derived objects (SEG, SR, SC, …) under the image they reference, with link connectors and a "Linked objects" list.
- Draw a SEG on top of its source image (segment colours from the file, adjustable opacity, contour).
- Render SR documents as a readable report, with clickable evidence thumbnails.
- Show plain images (`.jpg`, `.jpeg`, `.png`) found next to the DICOM files: an image named after a DICOM file (`IMG0_result.jpg` next to `IMG0`) is nested under it, other images go in the study of their folder. They have no DICOM tags.
- Show every DICOM tag, with nested sequences and a filter.
- Edit tags: change a value (nested sequences included), add a tag, delete a tag. Ctrl+Z undoes the last edit.
- Delete an instance from disk.
- Export to PDF: the image as shown (window/level, invert, segmentation overlay when visible), full resolution, uncompressed, one page per frame. A SEG exports its source image with the mask drawn on it. Structured reports are not exported: their linked Secondary Capture is the printable version.

Not for diagnostic use.

## Download

Each [release](https://github.com/KrustyLeBot/DicomViewer/releases) has two assets:

| Asset | For |
|---|---|
| `DicomViewer-<version>.exe` | Desktop use on Windows. Download and run. |
| `docker-compose.yml` | Hosting the web app on a server. See [Self-host the web app](#self-host-the-web-app). |

There is no automatic update: download a new release to upgrade.

## Desktop app

Run `DicomViewer-<version>.exe`. It needs no install and no admin rights. The hosted web app also offers it for download (**Desktop app** in its toolbar).

- Open a folder with **Open folder** (Ctrl+O) or by dropping it on the window: the folder is scanned recursively.
- Open single files with **Open files** (Ctrl+Shift+O), by double-clicking a `.dcm`, or as command-line arguments: only those files are loaded, their folder is not scanned. A second double-click reuses the running window.
- To make it the default `.dcm` viewer: **Options > Set as default .dcm viewer…**. The app registers itself for the current user, then opens Windows Settings, where you pick **DICOM Viewer** for `.dcm`. Windows reserves that last click for the user. **Options > Remove .dcm association** undoes the registration.
  - The same actions from a terminal: `DicomViewer.exe --register` and `DicomViewer.exe --unregister`.

Tag editing: double-click a value (or right-click > Edit value…), **Add tag** next to the filter, `Del` on a selected tag to remove it. The file is rewritten atomically with pydicom and re-scanned, so changed UIDs and links show up at once. Identifying and pixel-description tags (UIDs, Rows, BitsAllocated, …) ask for confirmation; the transfer syntax and pixel data cannot be edited.

Controls: mouse wheel, trackpad two-finger scroll and pinch zoom, Shift + wheel changes frame, left-drag pans, right-drag (or Ctrl + left-drag) adjusts window/level, double-click fits or switches to 1:1. Keys: `F` fit, `1` actual size, `I` invert, `R` reset, `O` segmentation overlay, `PgUp`/`PgDn` frames, `Del` delete.

### Build the exe

Requires Python 3.13 on Windows.

```powershell
cd desktop
pip install -r requirements.txt
.\build.ps1
```

The output is `desktop/dist/DicomViewer.exe`. Run from source: `python desktop/run.py [folder-or-file]`.

## Web app

Everything runs in the browser: files are read from disk and decoded locally (Web Workers + WebAssembly), nothing is uploaded, and the server only hosts static files.

| Browser | Read folders | Edit tags | Delete from disk |
|---|---|---|---|
| Chrome, Edge | Yes | Yes, written back to the file | Yes |
| Firefox, Safari | Yes | Edited copy is downloaded | No |

Chrome and Edge use the File System Access API and ask once for permission to edit the folder.

Tag editing rewrites only the bytes of the edited element and fixes the lengths of the enclosing items, sequences and group; the rest of the file, pixel data included, stays byte-identical. Every edit is re-parsed before it is written, values are validated against their VR, and text that the file's character set cannot hold is refused.

Supported transfer syntaxes: implicit/explicit VR little endian, explicit big endian, RLE, JPEG baseline, JPEG extended (8 and 12-bit grayscale), JPEG lossless, JPEG-LS, JPEG 2000. Deflated is not supported.

### Self-host the web app

Requires Docker with the Compose plugin. Each release publishes the image `ghcr.io/krustylebot/dicomviewer:<version>` (and `:latest`), with the desktop exe included for download.

1. Download `docker-compose.yml` from a release into an empty folder.
2. Start it:

   ```bash
   docker compose up -d
   ```

3. Open http://localhost:8967 (or `http://<server>:8967`).

The released compose file pins its own version. Set `DICOMVIEWER_VERSION` to run another release and `DICOMVIEWER_PORT` to change the host port, for example `DICOMVIEWER_PORT=9000 docker compose up -d`. To upgrade, download the newer `docker-compose.yml` and run `docker compose up -d` again.

The app listens on port 8967 of the host (8080 inside the container) over plain HTTP and answers `GET /healthz`. For HTTPS or a public domain, put it behind a reverse proxy or a tunnel. To serve it under a sub-path (for example `/dicomviewer`), build the image yourself with `--build-arg BASE_PATH=/dicomviewer` and make the proxy strip that prefix.

### Demo case

**Demo** (toolbar or landing page) loads the case listed in `web/public/demo/manifest.json`: a synthetic chest phantom with a CT slice, a 3-segment SEG, a Comprehensive SR and a printable Secondary Capture report. Every file is generated by [`web/scripts/make-demo.py`](web/scripts/make-demo.py) and holds no patient data.

To regenerate it (needs `pydicom`, `numpy` and `pillow`):

```bash
python web/scripts/make-demo.py web/public/demo/synthetic-chest
```

The **Demo** buttons hide when `manifest.json` is missing. Put only de-identified files in `web/public/demo/`: they are public on the hosted site.

### Develop

Requires Node 22.

```bash
cd web
npm install
npm run dev
```

Open http://localhost:5173. `npm run build` writes the static site to `web/dist/`. `npm run gen-dict` regenerates `src/lib/dict.json` (tag dictionary) from dcmjs after upgrading it.

Local image:

```bash
docker build -t dicomviewer web
docker run --rm -p 8080:8080 dicomviewer
```

## CI and releases

[`.github/workflows/build.yml`](.github/workflows/build.yml) runs on every pull request and every push to `main`:

1. **web**: `npm ci && npm run build`.
2. **desktop**: builds the exe on a Windows runner.
3. **release** (pushes to `main` only, not for changes limited to Markdown files): tags `v<version>`, pushes the web image to GHCR, and publishes a GitHub release with the exe and `docker-compose.yml`.

Versions: the first release uses the version in `web/package.json` (1.0.0). Each later release bumps the patch of the latest tag: 1.0.1, 1.0.2, … To start a new minor or major line, set a higher version in `web/package.json`.

The release job uses the built-in `GITHUB_TOKEN`; no secret is needed.

## Repository layout

```
desktop/
  dicomviewer/     app, decoding workers, rendering, file association
  build.ps1        PyInstaller build
  run.py           entry point
web/
  src/lib/         DICOM parser, pixel decoding, index, renderer, controller
  src/workers/     decode worker
  src/components/  Svelte UI
  nginx/           nginx config for the image
  Dockerfile
  public/demo/     synthetic demo case
  scripts/         tag dictionary and demo generators
docs/screenshots/  README images
docker-compose.yml self-hosting
.github/workflows/ build and release
```

DICOM files are git-ignored (`*.dcm`, `st_*/`): never commit patient data. The only exception is the synthetic demo case in `web/public/demo/`.
