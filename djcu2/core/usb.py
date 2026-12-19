"""Dual Rekordbox + Engine DJ USB drive detection, inspection, and single-copy sync."""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Optional

from djcu2.adapters import get_adapter
from djcu2.core.backup import BackupManager
from djcu2.core.loudness import (
    LoudnessMeasurement,
    LoudnessNormalizer,
    normalize_audio_file,
    write_replaygain_tags,
)
from djcu2.core.mik import MixedInKeyEnricher
from djcu2.core.model import (
    ConversionOptions,
    FormatId,
    Library,
    NormalizationMode,
    TargetResult,
    Track,
    canonicalize_path,
)
from djcu2.core.translate import (
    file_uri_to_path,
    prepare_library_for_conversion,
)

ProgressCallback = Callable[[int, int, str], None]

_EXTERNAL_BUS_PROTOCOLS = frozenset({"usb", "sd", "thunderbolt", "firewire"})

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_INVALID_FAT32_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class DualUSBSyncMode(str, Enum):
    """Supported workflows for building or updating a dual Rekordbox + Engine DJ USB."""

    DUAL_FROM_SOURCE = "dual_from_source"
    ADD_ENGINE_TO_REKORDBOX_USB = "add_engine_to_rekordbox_usb"
    ADD_REKORDBOX_TO_ENGINE_USB = "add_rekordbox_to_engine_usb"


@dataclass
class USBDriveInfo:
    """Metadata and library status for a removable USB drive or target directory."""

    root_path: str
    label: str
    filesystem: str
    drive_type: str
    total_bytes: int
    free_bytes: int
    has_rekordbox: bool
    has_engine_dj: bool
    rekordbox_pdb_path: Optional[str] = None
    engine_db_path: Optional[str] = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class DualUSBOptions:
    """Configuration for DualUSBSyncEngine.sync()."""

    mode: DualUSBSyncMode = DualUSBSyncMode.DUAL_FROM_SOURCE
    audio_subdir: str = "Contents"
    copy_audio_files: bool = True
    verify_audio_hash: bool = False
    conversion_options: ConversionOptions = field(default_factory=ConversionOptions)


@dataclass
class DualUSBReport:
    """Execution summary and statistics produced by DualUSBSyncEngine.sync()."""

    usb_root: str
    mode: DualUSBSyncMode
    drive_info: USBDriveInfo
    started_at: str
    finished_at: str
    tracks_synced: int = 0
    audio_files_copied: int = 0
    audio_files_skipped_existing: int = 0
    audio_files_in_place: int = 0
    audio_files_missing: int = 0
    audio_files_normalized: int = 0
    tracks_normalized_metadata: int = 0
    bytes_copied: int = 0
    bytes_saved_by_sharing: int = 0
    rekordbox_result: Optional[TargetResult] = None
    engine_result: Optional[TargetResult] = None
    manifest_path: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    success: bool = True
    dry_run: bool = False
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the report into JSON-friendly dictionaries."""
        data = asdict(self)
        data["mode"] = self.mode.value
        for key in ("rekordbox_result", "engine_result"):
            res = data.get(key)
            if isinstance(res, dict) and isinstance(res.get("target_format"), FormatId):
                res["target_format"] = res["target_format"].value
        return data

    def to_markdown(self) -> str:
        """Render a human-readable Markdown summary of the dual USB sync."""
        status = (
            "DRY-RUN OK"
            if (self.success and self.dry_run)
            else ("OK" if self.success else f"FAILED: {self.error or 'Unknown error'}")
        )
        saved_mb = self.bytes_saved_by_sharing / (1024.0 * 1024.0)
        copied_mb = self.bytes_copied / (1024.0 * 1024.0)
        free_gb = self.drive_info.free_bytes / (1024.0**3)
        total_gb = self.drive_info.total_bytes / (1024.0**3)
        lines = [
            "# DJCU2-Mac Dual USB Sync Report",
            "",
            f"- **USB Root:** `{self.usb_root}`",
            f"- **Mode:** `{self.mode.value}`",
            f"- **Status:** {status}",
            f"- **Drive:** {self.drive_info.label or '(Unlabeled)'} "
            f"(`{self.drive_info.filesystem or 'Unknown FS'}`, `{self.drive_info.drive_type}`)",
            f"- **Capacity:** {free_gb:.2f} GB free / {total_gb:.2f} GB total",
            f"- **Started:** {self.started_at}",
            f"- **Finished:** {self.finished_at}",
            f"- **Tracks Synced:** {self.tracks_synced}",
            f"- **Audio Copied:** {self.audio_files_copied} ({copied_mb:.2f} MB)",
            f"- **Audio Skipped (Existing):** {self.audio_files_skipped_existing}",
            f"- **Audio Reused In-Place:** {self.audio_files_in_place}",
            f"- **Audio Missing/Offline:** {self.audio_files_missing}",
            f"- **Tracks Normalized (Metadata):** {self.tracks_normalized_metadata}",
            f"- **Audio Normalized (Two-Pass LUFS):** {self.audio_files_normalized}",
            f"- **Bytes Saved by Sharing:** {self.bytes_saved_by_sharing} ({saved_mb:.2f} MB)",
        ]
        if self.manifest_path:
            lines.append(f"- **Manifest:** `{self.manifest_path}`")
        lines.extend(
            [
                "",
                "## Database Targets",
                "",
                "| Ecosystem | Target Path | Status | Tracks (Add/Upd) | Playlists | Hot Cues | Mem Cues | Loops | Beatgrids (Dyn) |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for label, res in (
            ("Rekordbox USB", self.rekordbox_result),
            ("Engine DJ", self.engine_result),
        ):
            if res is None:
                lines.append(f"| {label} | — | SKIPPED / READ-ONLY | — | — | — | — | — | — |")
                continue
            r_status = (
                "DRY-RUN OK"
                if (res.success and res.dry_run)
                else ("OK" if res.success else f"FAILED: {res.error or ''}")
            )
            lines.append(
                f"| {label} | `{res.target_path}` | {r_status} | "
                f"{res.tracks_written} ({res.tracks_added}/{res.tracks_updated}) | "
                f"{res.playlists_written} | {res.hot_cues_written} | "
                f"{res.memory_cues_written} | {res.loops_written} | "
                f"{res.beatgrids_written} ({res.dynamic_beatgrids_written}) |"
            )
        if self.warnings:
            lines.extend(["", "## Warnings", ""])
            for w in self.warnings:
                lines.append(f"- {w}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# macOS /Volumes + diskutil drive inspection helpers
# ---------------------------------------------------------------------------


def _normalize_macos_filesystem(fs_name: str, fs_type: str) -> str:
    """Normalize macOS diskutil FilesystemName/FilesystemType values to canonical labels."""
    name_l = (fs_name or "").strip().lower()
    type_l = (fs_type or "").strip().lower()
    if not name_l and not type_l:
        return ""
    if "exfat" in name_l or type_l == "exfat":
        return "exFAT"
    if "fat32" in name_l or type_l == "msdos" or "ms-dos" in name_l:
        return "FAT32"
    if "hfs" in name_l or type_l in ("hfs", "hfs+", "hfsx"):
        return "HFS+"
    if "apfs" in name_l or type_l == "apfs":
        return "APFS"
    if "ntfs" in name_l or "ntfs" in type_l:
        return "NTFS"
    return (fs_name or fs_type).strip()


def _first_positive_int(data: dict[str, Any], keys: tuple[str, ...]) -> int:
    for key in keys:
        val = data.get(key)
        if val is not None:
            try:
                ival = int(val)
                if ival > 0:
                    return ival
            except (TypeError, ValueError):
                continue
    return 0


def parse_diskutil_plist(plist_bytes: bytes) -> dict[str, Any]:
    """Parse ``diskutil info -plist <mount_point>`` XML/binary plist output into normalized metadata."""
    if not plist_bytes:
        return {
            "label": "",
            "filesystem": "",
            "drive_type": "fixed",
            "mount_point": "",
            "total_bytes": 0,
            "free_bytes": 0,
        }
    raw = plistlib.loads(plist_bytes)
    if not isinstance(raw, dict):
        return {
            "label": "",
            "filesystem": "",
            "drive_type": "fixed",
            "mount_point": "",
            "total_bytes": 0,
            "free_bytes": 0,
        }

    label = str(raw.get("VolumeName") or "").strip()
    filesystem = _normalize_macos_filesystem(
        str(raw.get("FilesystemName") or ""),
        str(raw.get("FilesystemType") or ""),
    )
    bus_proto = str(raw.get("BusProtocol") or "").strip().lower()
    is_removable = bool(
        raw.get("RemovableMediaOrExternalDevice")
        or raw.get("Removable")
        or raw.get("RemovableMedia")
        or raw.get("Ejectable")
        or (raw.get("Internal") is False)
        or (bus_proto in _EXTERNAL_BUS_PROTOCOLS)
    )
    drive_type = "removable" if is_removable else "fixed"
    mount_point = str(raw.get("MountPoint") or "").strip()
    total_bytes = _first_positive_int(raw, ("TotalSize", "VolumeSize", "Size"))
    free_bytes = _first_positive_int(
        raw, ("APFSContainerFree", "FreeSpace", "VolumeFreeSpace")
    )

    return {
        "label": label,
        "filesystem": filesystem,
        "drive_type": drive_type,
        "mount_point": mount_point,
        "total_bytes": total_bytes,
        "free_bytes": free_bytes,
    }


def _default_diskutil_runner(mount_point: str) -> Optional[bytes]:
    """Run ``diskutil info -plist <mount_point>`` on macOS; return None on non-macOS hosts."""
    if sys.platform != "darwin":
        return None
    try:
        proc = subprocess.run(
            ["diskutil", "info", "-plist", mount_point],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    except Exception:
        pass
    return None


def _normalize_target_root(path: str) -> Path:
    raw = str(path).strip()
    if len(raw) == 2 and raw[1] == ":":
        raw = raw + "\\"
    return Path(raw)


def _extract_macos_volume_root(path_str: str) -> Optional[str]:
    norm = path_str.replace("\\", "/")
    if norm.startswith("/Volumes/"):
        parts = [p for p in norm.split("/") if p]
        if len(parts) >= 2 and parts[0] == "Volumes":
            return f"/Volumes/{parts[1]}"
    return None


def _volume_root_for_path(target: Path) -> str:
    mac_vol = _extract_macos_volume_root(str(target))
    if mac_vol:
        return mac_vol

    resolved = target.resolve() if target.exists() else Path(os.path.abspath(str(target)))
    mac_vol_resolved = _extract_macos_volume_root(str(resolved))
    if mac_vol_resolved:
        return mac_vol_resolved

    drive, _ = os.path.splitdrive(str(resolved))
    if drive:
        return drive + "\\"

    probe = resolved
    while probe != probe.parent:
        if os.path.ismount(str(probe)):
            return str(probe)
        probe = probe.parent
    return str(resolved.anchor or resolved)


def _safe_disk_usage(target: Path) -> tuple[int, int]:
    """Return (total_bytes, free_bytes) for target or its nearest existing ancestor."""
    probe = target
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            break
        probe = parent
    try:
        usage = shutil.disk_usage(str(probe))
        return (int(usage.total), int(usage.free))
    except OSError:
        return (0, 0)


def inspect_usb_target(
    path: str,
    *,
    diskutil_runner: Optional[Callable[[str], Optional[bytes]]] = None,
) -> USBDriveInfo:
    """Inspect a USB drive root or directory for filesystem compatibility and DJ databases."""
    target = _normalize_target_root(path)
    vol_root = _volume_root_for_path(target)
    runner = diskutil_runner or _default_diskutil_runner

    plist_bytes: Optional[bytes] = None
    try:
        plist_bytes = runner(vol_root)
        if plist_bytes is None and str(target) != vol_root:
            plist_bytes = runner(str(target))
    except Exception:
        plist_bytes = None

    parsed: Optional[dict[str, Any]] = None
    if plist_bytes:
        try:
            parsed = parse_diskutil_plist(plist_bytes)
        except Exception:
            parsed = None

    disk_total, disk_free = _safe_disk_usage(target)
    if parsed is not None:
        label = parsed.get("label", "")
        filesystem = parsed.get("filesystem", "")
        drive_type = parsed.get("drive_type", "unknown")
        total_bytes = parsed.get("total_bytes") or disk_total
        free_bytes = parsed.get("free_bytes") or disk_free
        display_vol = parsed.get("mount_point") or vol_root
    else:
        label = ""
        filesystem = ""
        drive_type = "unknown"
        total_bytes = disk_total
        free_bytes = disk_free
        display_vol = vol_root

    rb_pdb = target / "PIONEER" / "rekordbox" / "export.pdb"
    rb_xml = target / "PIONEER" / "rekordbox" / "rekordbox.xml"
    has_rekordbox = rb_pdb.is_file() or rb_xml.is_file()
    rekordbox_pdb_path = str(rb_pdb) if rb_pdb.is_file() else None

    eng_db = target / "Engine Library" / "Database2" / "m.db"
    has_engine_dj = eng_db.is_file()
    engine_db_path = str(eng_db) if eng_db.is_file() else None

    warnings: list[str] = []
    fs_upper = filesystem.upper()
    if fs_upper == "NTFS":
        warnings.append(
            f"Drive '{display_vol}' uses NTFS filesystem: macOS mounts NTFS read-only and "
            "Pioneer CDJ/XDJ standalone players require FAT32, exFAT, or HFS+ "
            "(reformat in Disk Utility before exporting)."
        )
    elif fs_upper == "APFS":
        warnings.append(
            f"Drive '{display_vol}' uses APFS filesystem: APFS is unsupported on Pioneer CDJ/XDJ "
            "and Engine DJ standalone hardware. Reformat as FAT32, exFAT, or Mac OS Extended "
            "(Journaled / HFS+) in Disk Utility."
        )

    return USBDriveInfo(
        root_path=str(target),
        label=label,
        filesystem=filesystem,
        drive_type=drive_type,
        total_bytes=total_bytes,
        free_bytes=free_bytes,
        has_rekordbox=has_rekordbox,
        has_engine_dj=has_engine_dj,
        rekordbox_pdb_path=rekordbox_pdb_path,
        engine_db_path=engine_db_path,
        warnings=warnings,
    )


def _is_boot_root_symlink(entry: Path) -> bool:
    """Return True if ``entry`` is a symlink pointing to the root filesystem '/'."""
    if not entry.is_symlink():
        return False
    try:
        raw_target = os.readlink(entry)
        if raw_target == "/":
            return True
        if str(entry.resolve()) == "/":
            return True
    except OSError:
        return True
    return False


def detect_usb_drives(
    *,
    volumes_root: Optional[Path] = None,
    diskutil_runner: Optional[Callable[[str], Optional[bytes]]] = None,
) -> list[USBDriveInfo]:
    """Detect mounted removable/external USB drives under /Volumes via macOS diskutil."""
    scan_root = Path(volumes_root) if volumes_root is not None else Path("/Volumes")
    if not scan_root.is_dir():
        return []

    allow_unknown_fallback = (
        volumes_root is not None and diskutil_runner is None and sys.platform != "darwin"
    )
    drives: list[USBDriveInfo] = []
    try:
        entries = sorted(scan_root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    for vol in entries:
        if vol.name.startswith("."):
            continue
        if _is_boot_root_symlink(vol):
            continue
        if not vol.is_dir():
            continue
        info = inspect_usb_target(str(vol), diskutil_runner=diskutil_runner)
        if info.drive_type == "removable":
            drives.append(info)
        elif allow_unknown_fallback and info.drive_type == "unknown":
            if not info.label:
                info.label = vol.name
            drives.append(info)
    return drives


# ---------------------------------------------------------------------------
# FAT32-safe audio pool sync helpers
# ---------------------------------------------------------------------------


def _sanitize_fat32_segment(name: str, fallback: str = "Unknown", max_len: int = 100) -> str:
    """Sanitize a directory or filename stem for FAT32/exFAT/Windows compatibility."""
    cleaned = _INVALID_FAT32_CHARS_RE.sub("_", (name or "").strip())
    cleaned = cleaned.strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = fallback
    if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"{cleaned}_"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or fallback


def _sanitize_fat32_filename(filename: str, fallback_stem: str = "track") -> str:
    """Sanitize a filename (stem + extension) for FAT32/exFAT/Windows."""
    p = Path(filename or "")
    stem = _sanitize_fat32_segment(p.stem, fallback=fallback_stem, max_len=110)
    ext = _INVALID_FAT32_CHARS_RE.sub("", p.suffix or "").strip(" .")
    if ext and not ext.startswith("."):
        ext = "." + ext
    return f"{stem}{ext[:16]}"


def _is_within_directory(path: Path, root: Path) -> bool:
    """Return True if path resides inside root (case-insensitive on Windows)."""
    try:
        p_norm = os.path.normcase(str(path.resolve()))
        r_norm = os.path.normcase(str(root.resolve()))
        return os.path.commonpath([p_norm, r_norm]) == r_norm
    except (ValueError, OSError):
        return False


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _files_match(
    src: Path,
    dest: Path,
    verify_hash: bool,
    manifest_entry: Optional[dict[str, Any]] = None,
) -> bool:
    """Determine if dest already matches src without requiring re-copy."""
    if not dest.is_file():
        return False
    try:
        src_stat = src.stat()
        dest_stat = dest.stat()
    except OSError:
        return False

    if src_stat.st_size != dest_stat.st_size:
        return False

    if verify_hash:
        src_hash = _sha256_file(src)
        cached_hash = (
            manifest_entry.get("sha256")
            if manifest_entry and manifest_entry.get("size") == dest_stat.st_size
            else None
        )
        dest_hash = cached_hash or _sha256_file(dest)
        return src_hash == dest_hash

    # FAT32 stores timestamps at 2-second granularity.
    return abs(src_stat.st_mtime - dest_stat.st_mtime) <= 2.0


def _dedup_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# Dual USB Sync Engine
# ---------------------------------------------------------------------------


class DualUSBSyncEngine:
    """Orchestrates single-copy dual Rekordbox + Engine DJ USB synchronization."""

    MANIFEST_FILENAME = "DJCU2_USB_MANIFEST.json"

    def _load_manifest(self, manifest_file: Path) -> dict[str, Any]:
        if not manifest_file.is_file():
            return {"schema_version": 1, "audio_files": {}}
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("audio_files", {})
                return data
        except (OSError, ValueError):
            pass
        return {"schema_version": 1, "audio_files": {}}

    def _sync_audio_pool(
        self,
        library: Library,
        usb_root: Path,
        options: DualUSBOptions,
        report: DualUSBReport,
        manifest_audio: dict[str, Any],
        progress_cb: Optional[ProgressCallback] = None,
        loudness_measurements: Optional[dict[str, LoudnessMeasurement]] = None,
    ) -> dict[str, Any]:
        """Populate/reuse single-copy audio pool on usb_root and update track.file_path."""
        conv_opts = options.conversion_options
        dry_run = conv_opts.dry_run
        norm_mode = conv_opts.normalization_mode
        normalize_usb_audio = (
            norm_mode in (NormalizationMode.AUDIO, NormalizationMode.BOTH)
            and options.copy_audio_files
        )
        meas_cache = dict(loudness_measurements or {})
        clean_subdir = _sanitize_fat32_segment(
            options.audio_subdir or "Contents", fallback="Contents", max_len=64
        )
        pool_root = usb_root / clean_subdir

        # Map canonical destination -> canonical source path to prevent collisions within a run
        claimed_dest_to_src: dict[str, str] = {}
        # Deduplicate identical source files referenced by multiple Track entries
        src_to_usb_dest: dict[str, Path] = {}
        # Unique USB audio files and their byte sizes for bytes_saved_by_sharing
        shared_file_sizes: dict[str, int] = {}
        updated_manifest_audio: dict[str, Any] = dict(manifest_audio)

        tracks = list(library.tracks.values())
        total_tracks = len(tracks)

        for idx, track in enumerate(tracks):
            if progress_cb and total_tracks:
                progress_cb(idx, total_tracks + 2, f"Syncing audio ({idx + 1}/{total_tracks}): {track.title or track.track_id}")

            raw_path = track.file_path or ""
            local_path_str = (
                file_uri_to_path(raw_path)
                if raw_path.lower().startswith("file://")
                else raw_path
            )
            src_path = Path(local_path_str) if local_path_str else None

            if src_path is None or not local_path_str or not src_path.is_file():
                report.audio_files_missing += 1
                report.warnings.append(
                    f"Missing/offline audio file for track '{track.title or track.track_id}': {raw_path or '(empty)'}"
                )
                continue

            src_resolved = src_path.resolve()
            src_key = canonicalize_path(str(src_resolved))
            src_size = src_resolved.stat().st_size

            # 1) Reuse in-place if the file already resides anywhere under usb_root
            if _is_within_directory(src_resolved, usb_root):
                dest_key = canonicalize_path(str(src_resolved))
                if src_key not in src_to_usb_dest:
                    src_to_usb_dest[src_key] = src_resolved
                    report.audio_files_in_place += 1
                    shared_file_sizes[dest_key] = src_size
                    rel_key = src_resolved.relative_to(usb_root.resolve()).as_posix()
                    updated_manifest_audio[rel_key] = {
                        "source_path": str(src_resolved),
                        "size": src_size,
                        "mtime": src_resolved.stat().st_mtime,
                    }
                track.file_path = str(src_resolved)
                continue

            # 2) If copy_audio_files is disabled, leave external path intact without copying
            if not options.copy_audio_files:
                continue

            # 3) If this exact source file was already mapped in this run, share it
            if src_key in src_to_usb_dest:
                mapped_dest = src_to_usb_dest[src_key]
                track.file_path = str(mapped_dest)
                if normalize_usb_audio:
                    track.loudness_lufs = round(conv_opts.target_lufs, 3)
                    track.true_peak_dbtp = round(conv_opts.true_peak_dbtp, 3)
                    track.gain_db = 0.0
                continue

            artist_dir = _sanitize_fat32_segment(track.artist, fallback="Unknown Artist")
            album_dir = _sanitize_fat32_segment(track.album, fallback="Unknown Album")
            base_name = _sanitize_fat32_filename(src_resolved.name, fallback_stem=f"track_{idx + 1}")
            dest_dir = pool_root / artist_dir / album_dir
            candidate = dest_dir / base_name

            # Handle filename collisions cleanly with _2, _3, ... suffixing
            stem = Path(base_name).stem
            suffix = Path(base_name).suffix
            counter = 2
            while True:
                cand_key = canonicalize_path(str(candidate))
                if cand_key in claimed_dest_to_src and claimed_dest_to_src[cand_key] != src_key:
                    candidate = dest_dir / f"{stem}_{counter}{suffix}"
                    counter += 1
                    continue

                rel_posix = candidate.relative_to(usb_root).as_posix()
                prev_entry = manifest_audio.get(rel_posix)
                if (
                    candidate.exists()
                    and prev_entry is not None
                    and prev_entry.get("source_path")
                    and canonicalize_path(prev_entry["source_path"]) != src_key
                ):
                    candidate = dest_dir / f"{stem}_{counter}{suffix}"
                    counter += 1
                    continue
                break

            cand_key = canonicalize_path(str(candidate))
            claimed_dest_to_src[cand_key] = src_key
            src_to_usb_dest[src_key] = candidate
            rel_posix = candidate.relative_to(usb_root).as_posix()
            prev_entry = manifest_audio.get(rel_posix)

            src_stat = src_resolved.stat()
            already_matched = False
            if normalize_usb_audio:
                if (
                    candidate.is_file()
                    and prev_entry is not None
                    and prev_entry.get("normalized") is True
                    and prev_entry.get("source_path")
                    and canonicalize_path(prev_entry["source_path"]) == src_key
                    and prev_entry.get("source_size") == src_size
                    and abs(float(prev_entry.get("source_mtime", 0.0)) - src_stat.st_mtime) <= 2.0
                    and prev_entry.get("target_lufs") == conv_opts.target_lufs
                    and prev_entry.get("true_peak_dbtp") == conv_opts.true_peak_dbtp
                ):
                    already_matched = True
            else:
                if (
                    not (prev_entry and prev_entry.get("normalized") is True)
                    and _files_match(src_resolved, candidate, options.verify_audio_hash, prev_entry)
                ):
                    already_matched = True

            if already_matched:
                report.audio_files_skipped_existing += 1
                dest_size = candidate.stat().st_size if candidate.is_file() else src_size
                shared_file_sizes[cand_key] = dest_size
                if normalize_usb_audio:
                    track.loudness_lufs = round(conv_opts.target_lufs, 3)
                    track.true_peak_dbtp = round(conv_opts.true_peak_dbtp, 3)
                    track.gain_db = 0.0
                elif options.verify_audio_hash and (not prev_entry or not prev_entry.get("sha256")):
                    updated_manifest_audio[rel_posix] = {
                        "source_path": str(src_resolved),
                        "size": src_size,
                        "mtime": src_stat.st_mtime,
                        "sha256": _sha256_file(src_resolved),
                    }
            else:
                copied_bytes = src_size
                if not dry_run:
                    candidate.parent.mkdir(parents=True, exist_ok=True)
                    normalized_ok = False
                    if normalize_usb_audio:
                        try:
                            normalize_audio_file(
                                src_resolved,
                                candidate,
                                target_lufs=conv_opts.target_lufs,
                                true_peak_dbtp=conv_opts.true_peak_dbtp,
                                measurement=meas_cache.get(str(src_resolved)),
                            )
                            normalized_ok = True
                            if conv_opts.write_replaygain_tags:
                                write_replaygain_tags(
                                    candidate,
                                    gain_db=0.0,
                                    true_peak_dbtp=conv_opts.true_peak_dbtp,
                                    loudness_lufs=conv_opts.target_lufs,
                                )
                        except Exception as exc:
                            report.warnings.append(
                                f"Audio normalization failed for '{track.title or src_resolved.name}', copied unmodified: {exc}"
                            )
                    if not normalized_ok:
                        shutil.copy2(src_resolved, candidate)
                        if conv_opts.write_replaygain_tags and track.gain_db is not None:
                            write_replaygain_tags(
                                candidate,
                                gain_db=track.gain_db,
                                true_peak_dbtp=track.true_peak_dbtp,
                                loudness_lufs=track.loudness_lufs,
                            )
                    dest_stat = candidate.stat()
                    copied_bytes = dest_stat.st_size
                    entry: dict[str, Any] = {
                        "source_path": str(src_resolved),
                        "size": dest_stat.st_size,
                        "mtime": dest_stat.st_mtime,
                        "source_size": src_size,
                        "source_mtime": src_stat.st_mtime,
                        "normalized": normalized_ok,
                    }
                    if normalized_ok:
                        entry["target_lufs"] = conv_opts.target_lufs
                        entry["true_peak_dbtp"] = conv_opts.true_peak_dbtp
                    if options.verify_audio_hash:
                        entry["sha256"] = _sha256_file(candidate)
                    updated_manifest_audio[rel_posix] = entry
                    if normalized_ok:
                        report.audio_files_normalized += 1
                        track.loudness_lufs = round(conv_opts.target_lufs, 3)
                        track.true_peak_dbtp = round(conv_opts.true_peak_dbtp, 3)
                        track.gain_db = 0.0
                elif normalize_usb_audio:
                    report.audio_files_normalized += 1
                    track.loudness_lufs = round(conv_opts.target_lufs, 3)
                    track.true_peak_dbtp = round(conv_opts.true_peak_dbtp, 3)
                    track.gain_db = 0.0
                report.audio_files_copied += 1
                report.bytes_copied += copied_bytes
                shared_file_sizes[cand_key] = copied_bytes

            track.file_path = str(candidate)

        report.bytes_saved_by_sharing = sum(shared_file_sizes.values())
        return updated_manifest_audio

    def sync(
        self,
        usb_root: str,
        options: DualUSBOptions,
        source_library: Optional[Library] = None,
        source_format: Optional[FormatId] = None,
        source_path: Optional[str] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> DualUSBReport:
        """Synchronize a dual Rekordbox + Engine DJ USB stick with single-copy audio."""
        started_at = datetime.now(timezone.utc).isoformat()
        root_path = _normalize_target_root(usb_root)
        conv_opts = options.conversion_options or ConversionOptions()
        dry_run = bool(conv_opts.dry_run)

        if progress_cb:
            progress_cb(0, 4, f"Inspecting USB target {root_path}...")
        drive_info = inspect_usb_target(str(root_path))

        report = DualUSBReport(
            usb_root=str(root_path),
            mode=options.mode,
            drive_info=drive_info,
            started_at=started_at,
            finished_at=started_at,
            dry_run=dry_run,
            warnings=list(drive_info.warnings),
        )

        try:
            # 1) Load or validate source library according to sync mode
            if options.mode == DualUSBSyncMode.DUAL_FROM_SOURCE:
                if source_library is not None:
                    loaded_lib = copy.deepcopy(source_library)
                elif source_format is not None and source_path:
                    if progress_cb:
                        progress_cb(1, 4, f"Reading {source_format.value} source...")
                    loaded_lib = get_adapter(source_format).read(source_path)
                else:
                    raise ValueError(
                        "source_library or (source_format, source_path) is required for dual_from_source mode."
                    )
            elif options.mode == DualUSBSyncMode.ADD_ENGINE_TO_REKORDBOX_USB:
                if not drive_info.has_rekordbox:
                    raise FileNotFoundError(
                        f"No existing Rekordbox USB database found under {root_path / 'PIONEER'}"
                    )
                if progress_cb:
                    progress_cb(1, 4, "Reading existing Rekordbox USB (read-only)...")
                loaded_lib = get_adapter(FormatId.REKORDBOX_USB).read(str(root_path))
            elif options.mode == DualUSBSyncMode.ADD_REKORDBOX_TO_ENGINE_USB:
                if not drive_info.has_engine_dj:
                    raise FileNotFoundError(
                        f"No existing Engine DJ database found under {root_path / 'Engine Library'}"
                    )
                if progress_cb:
                    progress_cb(1, 4, "Reading existing Engine DJ USB (read-only)...")
                loaded_lib = get_adapter(FormatId.ENGINE_DJ).read(str(root_path / "Engine Library"))
            else:
                raise ValueError(f"Unsupported DualUSBSyncMode: {options.mode!r}")

            report.warnings.extend(loaded_lib.warnings)

            # 2) Playlist filtering, MIK enrichment, and translation preparation
            if conv_opts.selected_playlists is not None:
                working_lib = loaded_lib.filter_by_playlists(set(conv_opts.selected_playlists))
            else:
                working_lib = copy.deepcopy(loaded_lib)

            if conv_opts.enrich_mixed_in_key:
                MixedInKeyEnricher().enrich_library(
                    working_lib,
                    override_key=conv_opts.mik_override_key,
                    import_cues=conv_opts.mik_import_cues,
                )

            prep_opts = copy.copy(conv_opts)
            prep_opts.selected_playlists = None
            prepared_lib = prepare_library_for_conversion(working_lib, prep_opts)
            report.warnings.extend(prepared_lib.warnings)
            report.tracks_synced = len(prepared_lib.tracks)

            loudness_measurements: dict[str, LoudnessMeasurement] = {}
            if conv_opts.normalization_mode != NormalizationMode.OFF:
                normalizer = LoudnessNormalizer()
                if conv_opts.normalization_mode in (
                    NormalizationMode.METADATA,
                    NormalizationMode.BOTH,
                ):
                    if progress_cb:
                        progress_cb(1, 4, "Analyzing library loudness (EBU R128)...")
                    analyzed_cnt, loudness_measurements = normalizer.analyze_library(
                        prepared_lib,
                        target_lufs=conv_opts.target_lufs,
                        true_peak_dbtp=conv_opts.true_peak_dbtp,
                        write_replaygain_tags_to_files=False,
                        dry_run=dry_run,
                    )
                    report.tracks_normalized_metadata = analyzed_cnt

            # 3) Single-copy audio pool sync
            manifest_file = root_path / self.MANIFEST_FILENAME
            manifest_data = self._load_manifest(manifest_file)
            updated_audio_manifest = self._sync_audio_pool(
                library=prepared_lib,
                usb_root=root_path,
                options=options,
                report=report,
                manifest_audio=manifest_data.get("audio_files", {}),
                progress_cb=progress_cb,
                loudness_measurements=loudness_measurements,
            )

            # Avoid applying cue_offset_ms or path_remaps a second time inside adapter.write()
            write_opts = copy.copy(conv_opts)
            write_opts.selected_playlists = None
            write_opts.path_remaps = []
            write_opts.enrich_mixed_in_key = False
            write_opts.cue_offset_ms = 0.0

            backup_mgr = BackupManager(conv_opts.backup_dir)

            # 4) Write target databases (strictly honoring read-only source constraints)
            write_rekordbox = options.mode in (
                DualUSBSyncMode.DUAL_FROM_SOURCE,
                DualUSBSyncMode.ADD_REKORDBOX_TO_ENGINE_USB,
            )
            write_engine = options.mode in (
                DualUSBSyncMode.DUAL_FROM_SOURCE,
                DualUSBSyncMode.ADD_ENGINE_TO_REKORDBOX_USB,
            )

            if write_rekordbox:
                if progress_cb:
                    progress_cb(2, 4, "Writing Rekordbox USB (PIONEER/rekordbox/export.pdb)...")
                rb_backup: Optional[str] = None
                existing_pdb = root_path / "PIONEER" / "rekordbox" / "export.pdb"
                if conv_opts.create_backup and not dry_run and existing_pdb.is_file():
                    rb_backup = backup_mgr.create_backup(
                        str(existing_pdb), FormatId.REKORDBOX_USB
                    )
                try:
                    rb_res = get_adapter(FormatId.REKORDBOX_USB).write(
                        prepared_lib, str(root_path), write_opts
                    )
                    if rb_backup and not rb_res.backup_path:
                        rb_res.backup_path = rb_backup
                    report.rekordbox_result = rb_res
                    report.warnings.extend(rb_res.warnings)
                    if not rb_res.success:
                        report.success = False
                        report.error = rb_res.error or "Rekordbox USB write failed"
                except Exception as exc:
                    report.rekordbox_result = TargetResult(
                        target_format=FormatId.REKORDBOX_USB,
                        target_path=str(existing_pdb),
                        success=False,
                        backup_path=rb_backup,
                        error=str(exc),
                        dry_run=dry_run,
                    )
                    report.success = False
                    report.error = str(exc)

            if write_engine:
                if progress_cb:
                    progress_cb(3, 4, "Writing Engine DJ (Engine Library/Database2/m.db)...")
                eng_backup: Optional[str] = None
                existing_mdb = root_path / "Engine Library" / "Database2" / "m.db"
                if conv_opts.create_backup and not dry_run and existing_mdb.is_file():
                    eng_backup = backup_mgr.create_backup(
                        str(existing_mdb), FormatId.ENGINE_DJ
                    )
                try:
                    eng_res = get_adapter(FormatId.ENGINE_DJ).write(
                        prepared_lib, str(root_path / "Engine Library"), write_opts
                    )
                    if eng_backup and not eng_res.backup_path:
                        eng_res.backup_path = eng_backup
                    report.engine_result = eng_res
                    report.warnings.extend(eng_res.warnings)
                    if not eng_res.success:
                        report.success = False
                        report.error = report.error or eng_res.error or "Engine DJ write failed"
                except Exception as exc:
                    report.engine_result = TargetResult(
                        target_format=FormatId.ENGINE_DJ,
                        target_path=str(existing_mdb),
                        success=False,
                        backup_path=eng_backup,
                        error=str(exc),
                        dry_run=dry_run,
                    )
                    report.success = False
                    report.error = report.error or str(exc)

            report.finished_at = datetime.now(timezone.utc).isoformat()
            report.warnings = _dedup_preserve_order(report.warnings)

            # 5) Write DJCU2_USB_MANIFEST.json (skipped on dry_run)
            if not dry_run:
                root_path.mkdir(parents=True, exist_ok=True)
                report.manifest_path = str(manifest_file)
                payload = {
                    "schema_version": 1,
                    "tool": "DJCU2-Mac",
                    "updated_at": report.finished_at,
                    "mode": options.mode.value,
                    "audio_subdir": options.audio_subdir,
                    "tracks_synced": report.tracks_synced,
                    "bytes_saved_by_sharing": report.bytes_saved_by_sharing,
                    "audio_files": updated_audio_manifest,
                    "last_report": report.to_dict(),
                }
                manifest_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

            if progress_cb:
                progress_cb(4, 4, "Dual USB sync finished")
            return report

        except Exception as exc:
            report.finished_at = datetime.now(timezone.utc).isoformat()
            report.success = False
            report.error = str(exc)
            report.warnings = _dedup_preserve_order(report.warnings)
            return report
