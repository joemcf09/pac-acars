# Building PAC ACARS for Windows

This turns the ACARS app into `PAC ACARS.exe`, a portable zip and an installer,
and puts them on the PAC website for download.

## One-time setup

1. **Python 3.10 or newer** (you already have it if the PAC website runs).
2. **Inno Setup 6** for the installer (free): https://jrsoftware.org/isdl.php
   Optional: without it you still get the exe and a portable zip.

## Build

Double-click **`acars_client\build\build_acars.bat`**. It:

1. installs the build tools (PyInstaller) and the native window (pywebview) into PAC's Python environment,
2. packages the app into `acars_client\build\dist\PAC ACARS\PAC ACARS.exe`,
3. makes `static\downloads\PAC-ACARS-<version>-portable.zip`,
4. makes the installer `static\downloads\PAC-ACARS-Setup-<version>.exe` (if Inno Setup is installed).

The PAC website then shows a download card on its ACARS page, and older copies of
the app show an "update available" notice.

## PRA ACARS (the PRA edition)

The same app, built for Pagani Remote Aviation: PRA's name, logo and colours, pointed at
https://pra.pac-va.com, with PAC-only parts (dispatch release, SimBrief OFP import, SayIntentions) hidden.
It installs next to PAC ACARS (its own AppId, settings folder `%APPDATA%\PRA ACARS`, port 5072 and
`praacars://` links), so a pilot can have both.

Build it with **`build_acars.bat pra`** (from a PowerShell or Command Prompt in this folder). The exe,
portable zip and installer land in `acars_client\build\out-pra\`, not on the PAC website.

To try it from source: `set PAC_ACARS_EDITION=pra` before `start_acars.bat`. Without that, running from
source is always PAC ACARS, even after a PRA build.

## A new version

Change the version number in four places, then build again:

| File | What to change |
|---|---|
| `acars_client/client.py` | `VERSION = "1.0.1"` |
| `acars_client/build/build_acars.bat` | `set "VERSION=1.0.1"` |
| `acars_client/build/installer.iss` | `#define AppVersion "1.0.1"` |
| `acars_client/build/version_info.txt` | `filevers`, `prodvers`, `FileVersion`, `ProductVersion` |

Keep the `AppId` in `installer.iss` the same forever: that's how Windows knows a new
installer upgrades the existing PAC ACARS instead of installing a second copy.

## Where things go on a pilot's PC

| What | Where |
|---|---|
| The program | `%LOCALAPPDATA%\Programs\PAC ACARS` (no administrator rights needed) |
| Settings, in-flight state, log | `%APPDATA%\PAC ACARS` (`config.json`, `flight_state.pkl`, `acars.log`) |

Uninstalling removes the program but keeps the settings, so a reinstall remembers them.

## Windows SmartScreen

A new, unsigned program shows "Windows protected your PC" the first time (More info ›
Run anyway). That goes away with a code-signing certificate, or as more people
download the same file. Worth doing before opening PAC to other pilots.

## Troubleshooting

* The app writes `%APPDATA%\PAC ACARS\acars.log`. Look there first if something doesn't work.
* PAC ACARS shows itself in a Microsoft Edge app window (Chrome if Edge is missing), else the built-in
  window, else the browser. If a window freezes, the log shows `WINDOW NOT RESPONDING` and the reason, and a
  fresh window opens on its own; tracking carries on. Settings › Window can switch to the built-in window.

## Linux x86-64 candidate

Build from a committed checkout on Linux x86-64. The archive is built from
tracked desktop files and reference data. Its version comes from
`acars_client/client.py`, the same source used by `pac_acars_version.py` to
update the Windows build files.

```sh
python3 acars_client/build/build_linux.py --output /path/to/artifacts
```

The builder writes a `.tar.gz` and a matching `.tar.gz.sha256`. The archive
includes the [pilot installation instructions](linux/README.md), a source
manifest, and the X-Plane banner files. Linux uses an isolated Python venv
created during installation. The package requires a native browser and does
not bundle SimConnect, a GUI toolkit, or a copy of Python.

Once the operator approves publication, a CEO Site Administrator can select
both the archive and its checksum in **Downloads → PAC ACARS → Publish build**.
The server checks the archive layout, source manifest and checksum before
publishing it. Building and installing a candidate never publishes it. Hosted
CI keeps candidate artifacts in the workflow run. The PAC server only receives
the completed archive and proof.

## Managing packages

The Windows batch build continues to produce the installer and portable ZIP.
From a clean Git checkout it also writes a `.json` manifest beside each built
Windows artifact. Select that file alongside the Windows package so PAC can
check its checksum and record the source revision. Existing Windows packages
with no manifest remain available with a server-computed checksum and file
date. Windows self-updates check the downloaded installer against the
published checksum when provided by the connected website.

The Downloads page identifies the platform and version of each available
package. Windows and Linux can remain on different versions. A failed build
or rejected upload leaves the previous valid package in place. Staff removal
of an active upload can reveal the previous version of that format. If you
keep Windows artifacts under `static/downloads`, keep their manifests beside
them. Publish Linux through the Staff workflow.

The Linux app links to Downloads when a newer Linux x86-64 build is available.
Verify the new archive and rerun its installer after quitting the engine.
Settings and checkpoints are stored separately from program files.
