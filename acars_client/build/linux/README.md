# PAC ACARS on Linux

This x86-64 candidate targets X-Plane 12 on Arch Linux and CachyOS. The same
package can be evaluated on other x86-64 Linux distributions with Python 3.11
or newer, venv with pip, Bash, util-linux, tar, coreutils, and a desktop browser.
On Arch or CachyOS, install repository packages for any missing dependencies.

```sh
sudo pacman -S --needed python python-pip bash util-linux tar coreutils xdg-utils
```

Chromium offers a compact app window on Wayland and X11. Your default browser
is the fallback. An available PipeWire, PulseAudio, or ALSA playback utility
provides background audio. X-Plane and its simulator data are installed
separately. Start X-Plane on the same machine, or enter its IP in ACARS Settings.

## Install or upgrade

Download the Linux x86-64 archive from PAC. Verify its SHA-256 against the
website before extracting it. If you have the checksum file, run
`sha256sum -c PAC-ACARS-*-linux-x86_64.tar.gz.sha256` with both files in the same
directory. Otherwise run `sha256sum PAC-ACARS-*-linux-x86_64.tar.gz` and compare
the full value. Extract the archive and run the following command from the
extracted directory as your normal user.

```sh
./install.sh
```

The installer needs internet access to install Flask and its dependencies
inside a venv. Open PAC ACARS from the application menu. If your desktop hides
the menu entry or you prefer the default browser, run
`"${XDG_DATA_HOME:-$HOME/.local/share}/pacacars/app/pac-acars" --browser`.

Closing the window keeps the local engine running. Launch PAC ACARS again to
reopen it. To exit the engine explicitly, use **Settings → Quit PAC ACARS**.
Finish your flight before upgrading when practical. If needed, quit to keep a
recoverable checkpoint, then verify the new archive and run its installer.
Select **Resume flight** after relaunching.

## Files and uninstall

| Purpose | Default path |
| --- | --- |
| Credentials and settings | `~/.config/pacacars/` |
| Program and recoverable flights | `~/.local/share/pacacars/` |
| App-window browser profile and audio cache | `~/.cache/pacacars/` |
| Engine logs | `~/.local/state/pacacars/` |

Quit the engine, then run
`"${XDG_DATA_HOME:-$HOME/.local/share}/pacacars/app/pac-acars" --uninstall`.
This removes the launcher, application code, venv and menu entry. To purge
personal data too, delete the four PAC ACARS directories listed above using
your XDG paths. Copy any flight recovery data you still need first.
