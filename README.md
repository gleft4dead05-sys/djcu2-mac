> **Moved / Merged:** This repository has been merged into the unified cross-platform repository **[gleft4dead05-sys/djcu2-win](https://github.com/gleft4dead05-sys/djcu2-win)**, which builds and releases native packages for **Windows x64**, **Linux x64**, and **macOS Apple Silicon (`arm64`)** from one codebase starting with **[v2.4.0](https://github.com/gleft4dead05-sys/djcu2-win/releases/tag/v2.4.0)**. This repository is archived for historical reference.

# DJCU2-Mac (DJ Conversion Utility 2 for macOS Apple Silicon)

A native **macOS 12+ Apple Silicon (M1 / M2 / M3 / M4, `arm64`)** PySide6 desktop application and CLI for converting DJ libraries, playlists, hot cues, memory cues, loops, track/cue colors, and static/dynamic beatgrids across major DJ ecosystems — plus **Single-Copy Dual Rekordbox + Engine DJ USB Sync**, **EBU R128 Volume Normalization**, **Harmonic DJ Set Designer**, **Music Discovery**, **3-Band RGB DJ Waveforms**, **Mashup & Transition Finder**, and **Automatic Update Checking**.

## Screenshots

| Library Converter & 3-Band RGB Waveforms | Set Designer & Flow Timeline |
| --- | --- |
| ![Library Converter Waveforms](docs/screenshots/library-converter-waveforms.png) | ![Set Designer Waveforms](docs/screenshots/set-designer-waveforms.png) |

| Music Discovery & Crate Wishlist | Mashup & Transitions Finder |
| --- | --- |
| ![Music Discovery](docs/screenshots/music-discovery.png) | ![Mashup & Transitions Finder](docs/screenshots/mashup-transitions-finder.png) |

| Dual Rekordbox + Engine DJ USB Sync | |
| --- | --- |
| ![Dual USB Sync](docs/screenshots/dual-usb-sync.png) | |

## Key Features

- **Native Apple Silicon (`arm64`) macOS App:** Built for macOS 12 Monterey and newer on M1/M2/M3/M4 Macs with Retina HiDPI rendering, native macOS menus/shortcuts, and an ad-hoc signed `.app` bundle + `.dmg` installer.
- **9 DJ Ecosystems (Read & Write)** with hierarchy-preserved playlist parity and automated backups.
- **Mashup & Transition Finder** with Circle of Fifths `±1`/`±2` semitone transpose, **Natural Vinyl Pitch-Lock** detection, Acapella/Instrumental role pairing, 8 Mixed In Key transition techniques, live simultaneous dual-deck Mashup Audition with equal-power crossfader, Deck A/B RGB waveforms, and `djcu2 mashup` / `djcu2 transitions` CLI commands.
- **3-Band RGB DJ Waveforms** in the Cue & Grid Inspector and Audio Preview Bar (`RGB`, `Blue`, `Neon` modes; interactive scrubbing; cues, loops, beatgrids, and Mix-In/Mix-Out markers).
- **DJ Set Designer** with Camelot harmonic + BPM scoring, 5 energy curve presets, playlist-anchored design (`Load As-Is` / `Design Around`), dual-deck audio/transition preview, and direct **Write New Playlist to DJ Apps** export.
- **Music Discovery** for local crate digging, untracked audio folder scanning, zero-key Deezer/iTunes online search with 30-second previews, buy links, and persistent Crate Wishlist.
- **Dual Rekordbox + Engine DJ USB Sync** with shared single-copy audio pool and two-pass EBU R128 volume normalization via bundled Apple Silicon FFmpeg.
- **Automatic Update Checking** with non-blocking startup & manual checks against GitHub Releases (or a custom manifest), dismissible update banner, configurable frequency & pre-release channel, SHA-256 verified in-app downloads, and `djcu2 update` CLI support.

## Supported Formats & Default macOS Library Paths

| Format ID | Ecosystem | Read | Write | Dynamic Beatgrids | Default macOS Location |
| --- | --- | --- | --- | --- | --- |
| `rekordbox_xml` | Pioneer Rekordbox XML | Yes | Yes | Yes | `~/Library/Pioneer/rekordbox`, `~/Music/PioneerDJ` |
| `rekordbox_usb` | Pioneer Rekordbox USB (`PIONEER/rekordbox/export.pdb` + `USBANLZ`) | Yes | Yes | Yes | `/Volumes/<USB_NAME>/PIONEER` |
| `traktor_nml` | Native Instruments Traktor NML | Yes | Yes | Static + Grid Cue | `~/Documents/Native Instruments/Traktor */collection.nml` |
| `serato` | Serato DJ (`_Serato_` + Markers2/BeatGrid) | Yes | Yes | Yes | `~/Music/_Serato_`, `/Volumes/<USB_NAME>/_Serato_` |
| `virtualdj` | VirtualDJ (`database.xml` + Folders) | Yes | Yes | Yes | `~/Library/Application Support/VirtualDJ/database.xml`, `~/Documents/VirtualDJ` |
| `engine_dj` | Denon Engine DJ (`Database2/m.db`) | Yes | Yes | Yes | `~/Music/Engine Library/Database2/m.db`, `/Volumes/<USB_NAME>/Engine Library` |
| `djay_pro` | Algoriddim djay Pro | Yes | Yes | Yes | `~/Music/djay/djay Media Library.djayMediaLibrary` |
| `itunes_xml` | Apple Music / iTunes Library XML | Yes | Yes | No | `~/Music/Music/Library.xml`, `~/Music/iTunes/iTunes Music Library.xml` |
| `djcu_archive` | Open `.djcu` ZIP Archive | Yes | Yes | Yes | Portable `.djcu` archive anywhere on disk |

## Dual Rekordbox + Engine DJ USB Sync

DJCU2-Mac can build and update a **single-copy** USB drive mounted under `/Volumes` that works natively on both Pioneer CDJ/XDJ standalone players (`PIONEER/`) and Denon Engine DJ hardware (`Engine Library/`), storing audio files once under `/Volumes/<USB_NAME>/Contents/<Artist>/<Album>/<Filename>` (saving 50% audio storage):

- `dual_from_source`: Convert any supported DJ library into both Rekordbox USB and Engine DJ on one USB drive with a shared audio pool.
- `add_engine_to_rekordbox_usb`: Inspect an existing Rekordbox USB (`PIONEER/` kept strictly read-only) and generate `Engine Library/Database2/m.db` pointing to the existing USB audio.
- `add_rekordbox_to_engine_usb`: Inspect an existing Engine DJ USB (`Engine Library/` kept strictly read-only) and generate `PIONEER/rekordbox/export.pdb` + `USBANLZ` pointing to the existing USB audio.

### Disk Utility Formatting Guidance (macOS)

When formatting a DJ USB drive in macOS **Disk Utility** (*View -> Show All Devices*, select the physical drive, click **Erase**):

- **Recommended Formats:**
  - **MS-DOS (FAT32)** with **Master Boot Record (MBR)** — universally compatible across all Pioneer CDJ/XDJ/Opus/RX players and Denon Engine DJ hardware (4 GB single-file limit).
  - **ExFAT** with **Master Boot Record (MBR)** — supported by modern Pioneer CDJ-3000/XDJ-XZ/OPUS-QUAD and Denon Engine DJ players with no 4 GB file limit.
  - **Mac OS Extended (Journaled / HFS+)** with **Master Boot Record (MBR)** or **GUID Partition Map** — fast and reliable on macOS and Pioneer CDJ/XDJ hardware (note: Denon Engine DJ prefers FAT32 or ExFAT for dual-boot sticks).
- **Avoid APFS & NTFS:**
  - **APFS** (macOS's default format) is **not readable** by Pioneer CDJ/XDJ or Denon Engine DJ standalone hardware.
  - **NTFS** is read-only by default on macOS and **not supported** by Pioneer CDJ/XDJ standalone players.
  - DJCU2-Mac automatically inspects `/Volumes` filesystems and warns before syncing to APFS or NTFS drives.

```bash
./djcu2.sh usb drives
./djcu2.sh usb inspect /Volumes/DJ_USB
./djcu2.sh usb sync /Volumes/DJ_USB --from rekordbox_xml --source ~/Music/rekordbox.xml --dry-run
./djcu2.sh usb sync /Volumes/DJ_USB --mode add_engine_to_rekordbox_usb
./djcu2.sh usb sync /Volumes/DJ_USB --mode add_rekordbox_to_engine_usb
```

## Quick Start (macOS Apple Silicon)

Ensure you are running native `arm64` Python 3.11+ (e.g. via Homebrew `brew install python@3.12` or python.org universal2/arm64 installer):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-build-isolation --no-deps
chmod +x djcu2.sh scripts/build_macos_arm64.sh
```

Launch the desktop GUI:

```bash
./djcu2.sh
# or explicitly:
./djcu2.sh gui
```

Or use the CLI:

```bash
./djcu2.sh detect
./djcu2.sh demo
./djcu2.sh convert --from rekordbox_xml --source ~/Music/rekordbox.xml --to traktor_nml=~/Documents/collection.nml --dry-run
./djcu2.sh backups
./djcu2.sh mashup --demo
./djcu2.sh transitions --demo
./djcu2.sh update
```

## Safety, Privacy & Backups

- Source libraries are always opened **strictly read-only**.
- Before overwriting any existing target file or directory (unless `--dry-run` is active), `BackupManager` creates a timestamped snapshot under `~/Library/Application Support/DJCU2-Mac/backups`.
- On macOS 12+, the first time DJCU2-Mac accesses `/Volumes`, `~/Music`, or `~/Documents`, macOS may prompt you to allow Removable Volumes, Music, or Documents access in **System Settings -> Privacy & Security**.
- Run the automated test suite cleanly in isolation:

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -v
```

## Volume Normalization

DJCU2-Mac supports both **non-destructive loudness/autogain metadata** and **two-pass EBU R128 (`loudnorm`) audio normalization** via bundled Apple Silicon FFmpeg (`imageio-ffmpeg`), targeting `-9.0 LUFS` / `-1.0 dBTP` by default (configurable in both the GUI and CLI). Original source audio files are never overwritten in audio mode.

```bash
./djcu2.sh convert --from rekordbox_xml --source ~/Music/rekordbox.xml --to traktor_nml=~/Documents/collection.nml --normalize metadata --target-lufs -9.0
./djcu2.sh usb sync /Volumes/DJ_USB --from rekordbox_xml --source ~/Music/rekordbox.xml --normalize both --target-lufs -9.0 --true-peak -1.0 --write-replaygain-tags
```

## Building Standalone Apple Silicon `.app` & `.dmg`

Build a self-contained Apple Silicon (`arm64`) macOS app bundle (no Python installation required on the target Mac) containing `DJCU2-Mac.app` (GUI), bundled `djcu2-cli` (`DJCU2-Mac.app/Contents/MacOS/djcu2-cli`), PySide6/Qt6, `mutagen`, and bundled `arm64` FFmpeg (`imageio-ffmpeg`):

```bash
pip install pyinstaller
./scripts/build_macos_arm64.sh
```

The build script verifies native `arm64` host & Mach-O binaries (`lipo -archs`), ad-hoc signs the bundle (`codesign --force --deep --sign -`), runs bundled CLI and offscreen GUI smoke tests, and writes release artifacts to `dist/`:

- `dist/DJCU2-Mac.app` (signed Apple Silicon application bundle)
- `dist/DJCU2-Mac-v2.2.1-macos-arm64.dmg` (drag-to-Applications disk image with `QUICKSTART.txt`)
- `dist/DJCU2-Mac-v2.2.1-macos-arm64.dmg.sha256` (DMG SHA-256 checksum)
- `dist/DJCU2-Mac-v2.2.1-macos-arm64.zip` (portable zipped `.app` archive)
- `dist/DJCU2-Mac-v2.2.1-macos-arm64.zip.sha256` (ZIP SHA-256 checksum)

> **First Launch Note (Ad-Hoc Signed Builds):** If macOS Gatekeeper prompts when opening a downloaded unsigned/ad-hoc build, right-click `DJCU2-Mac.app` in `/Applications` and select **Open**, or run:
> ```bash
> xattr -dr com.apple.quarantine /Applications/DJCU2-Mac.app
> ```
