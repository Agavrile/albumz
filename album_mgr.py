#!/usr/bin/env python3
"""
albumz (album_mgr.py) — Terminal Audio Library, Tag, Art, Lyrics & Audiophile Integrity Manager
"""

import array
import base64
import json
import math
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import mutagen
import requests
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    ID3,
    SYLT,
    TALB,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TXXX,
    USLT,
    Encoding,
)
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from rich import box
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

if os.name == "nt":
    import msvcrt
else:
    import termios
    import tty

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

# Optional: paste your Discogs Personal Access Token directly here, OR set
# DISCOGS_TOKEN in your environment, OR configure it in-app via [D].
DISCOGS_TOKEN = ""

DISCOGS_TOKEN_FILE = Path.home() / ".config" / "albumz" / "discogs_token"

console = Console()

SUPPORTED_EXTS = {
    ".flac",
    ".mp3",
    ".m4a",
    ".mp4",
    ".ogg",
    ".opus",
    ".wav",
    ".dsf",
    ".dff",
    ".aiff",
    ".aif",
}

USER_AGENT = "AlbumzManager/2.4 (https://andreos.org)"
HTTP_TIMEOUT = (5, 8)  # (connect_timeout, read_timeout)

IGNORED_MB_TAGS = {
    "seen live",
    "favorites",
    "favourite",
    "owned",
    "check",
    "fixme",
    "under 2000 listeners",
}

COMMON_GENRES = [
    "Rock",
    "Progressive Rock",
    "Classic Rock",
    "Blues",
    "Folk",
    "Jazz",
    "Classical",
    "Electronic",
    "Pop",
    "Metal",
    "Hip-Hop",
    "Soundtrack",
]

EXT_COLORS = {
    ".flac": "bold cyan",
    ".dsf": "bold magenta",
    ".dff": "bold magenta",
    ".wav": "cyan",
    ".aiff": "cyan",
    ".aif": "cyan",
    ".m4a": "green",
    ".mp3": "yellow",
    ".ogg": "blue",
    ".opus": "blue",
}

SORT_OPTIONS: Dict[str, Tuple[str, str]] = {
    "1": ("folder_asc", "Folder Name (A -> Z)"),
    "2": ("tracks_desc", "Track Count (Most -> Least)"),
    "3": ("tracks_asc", "Track Count (Least -> Most)"),
    "4": ("artist_asc", "Artist (A -> Z)"),
    "5": ("album_asc", "Album Title (A -> Z)"),
    "6": ("year_desc", "Year (Newest -> Oldest)"),
    "7": ("year_asc", "Year (Oldest -> Newest)"),
    "8": ("duration_desc", "Duration (Longest -> Shortest)"),
    "9": ("missing_desc", "Most Missing Metadata / Art / Lyrics"),
}

DR_CACHE: Dict[str, int] = {}
DISCOGS_AUTH_WARNED = False


def get_discogs_token() -> str:
    if DISCOGS_TOKEN.strip():
        return DISCOGS_TOKEN.strip()
    tok = os.environ.get("DISCOGS_TOKEN", "").strip()
    if tok:
        return tok
    if DISCOGS_TOKEN_FILE.is_file():
        try:
            return DISCOGS_TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


def save_discogs_token(token: str) -> bool:
    try:
        DISCOGS_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        if token.strip():
            DISCOGS_TOKEN_FILE.write_text(token.strip() + "\n", encoding="utf-8")
            try:
                os.chmod(DISCOGS_TOKEN_FILE, 0o600)
            except OSError:
                pass
            os.environ["DISCOGS_TOKEN"] = token.strip()
        else:
            if DISCOGS_TOKEN_FILE.is_file():
                DISCOGS_TOKEN_FILE.unlink()
            os.environ.pop("DISCOGS_TOKEN", None)
        return True
    except OSError:
        return False


def verify_discogs_token(token: str) -> Tuple[bool, str]:
    if not token.strip():
        return (False, "Empty token")
    headers = {
        "User-Agent": USER_AGENT,
        "Authorization": f"Discogs token={token.strip()}",
    }
    try:
        resp = requests.get("https://api.discogs.com/oauth/identity", headers=headers, timeout=HTTP_TIMEOUT)
        if resp.status_code == 200:
            username = resp.json().get("username", "authenticated")
            return (True, username)
        if resp.status_code == 401:
            return (False, "HTTP 401 Unauthorized (invalid token)")
        return (False, f"HTTP {resp.status_code}")
    except Exception as exc:
        return (False, str(exc))


def action_configure_discogs_token():
    global DISCOGS_AUTH_WARNED
    console.print("\n[bold cyan]--- Configure Discogs API Personal Access Token ---[/bold cyan]")
    current = get_discogs_token()
    if current:
        masked = f"{current[:4]}...{current[-4:]}" if len(current) > 8 else "****"
        console.print(f"  Current Token: [bold green]{masked}[/bold green]  [dim](saved in {DISCOGS_TOKEN_FILE})[/dim]")
    else:
        console.print("  Current Token: [yellow]Not configured[/yellow]")
        console.print("  [dim]Generate one at: https://www.discogs.com/settings/developers -> Generate new token[/dim]")

    console.print("  [1] Enter / Update Discogs Token (validates & saves securely)")
    console.print("  [2] Test current Discogs Token")
    console.print("  [3] Remove saved Discogs Token")
    console.print("  [0] Back")

    choice = Prompt.ask("Choose option", choices=["0", "1", "2", "3"], default="1").strip()
    if choice == "0":
        return

    if choice == "2":
        if not current:
            console.print("[yellow]No token configured to test.[/yellow]")
            return
        with console.status("[cyan]Verifying token with Discogs API...[/cyan]"):
            ok, info = verify_discogs_token(current)
        if ok:
            DISCOGS_AUTH_WARNED = False
            console.print(f"[bold green]✓ Discogs token valid! Logged in as: {info}[/bold green]")
        else:
            console.print(f"[bold red]✗ Discogs token check failed: {info}[/bold red]")
        return

    if choice == "3":
        if save_discogs_token(""):
            DISCOGS_AUTH_WARNED = False
            console.print("[green]✓ Removed saved Discogs token.[/green]")
        return

    raw_tok = Prompt.ask("Paste your Discogs Personal Access Token").strip()
    if not raw_tok:
        return

    with console.status("[cyan]Validating token with Discogs API...[/cyan]"):
        ok, info = verify_discogs_token(raw_tok)

    if ok:
        if save_discogs_token(raw_tok):
            DISCOGS_AUTH_WARNED = False
            console.print(f"[bold green]✓ Token verified (user: {info}) and saved to {DISCOGS_TOKEN_FILE}.[/bold green]")
        else:
            os.environ["DISCOGS_TOKEN"] = raw_tok
            console.print(f"[yellow]✓ Token verified (user: {info}), active for this session (could not write config file).[/yellow]")
    else:
        console.print(f"[bold red]✗ Token validation failed: {info}[/bold red]")
        if Confirm.ask("Save this token anyway?", default=False):
            save_discogs_token(raw_tok)
            DISCOGS_AUTH_WARNED = False


def make_progress(transient: bool = True) -> Progress:
    return Progress(
        SpinnerColumn(),
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(bar_width=28),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=transient,
    )


def _short(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max(1, max_len - 1)] + "…"


def format_duration_minutes(sec: float) -> str:
    if sec <= 0:
        return "0:00"
    total_s = int(round(sec))
    mins, secs = divmod(total_s, 60)
    return f"{mins}:{secs:02d}"


def format_bitrate(bps: int) -> str:
    if bps <= 0:
        return "-"
    return f"{int(round(bps / 1000))} kbps"


def format_audio_spec(bit_depth: int, sample_rate: int) -> str:
    sr_str = f"{sample_rate / 1000:g}kHz" if sample_rate > 0 else ""
    bd_str = f"{bit_depth}b" if bit_depth > 0 else ""
    if bd_str and sr_str:
        return f"{bd_str}/{sr_str}"
    return sr_str or bd_str or "-"


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    return cleaned or "Untitled"


def is_synced_lrc(text: str) -> bool:
    return bool(re.search(r"\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]", text or ""))


def get_image_info(data: bytes) -> Tuple[str, int, int]:
    """Detect MIME type and (width, height) from PNG or JPEG header bytes."""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return ("image/png", int(w), int(h))

    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        idx = 2
        while idx + 4 < len(data):
            if data[idx] != 0xFF:
                idx += 1
                continue
            marker = data[idx + 1]
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                idx += 2
                continue
            if idx + 4 > len(data):
                break
            seg_len = struct.unpack(">H", data[idx + 2 : idx + 4])[0]
            if seg_len < 2:
                break
            if marker in (
                0xC0,
                0xC1,
                0xC2,
                0xC3,
                0xC5,
                0xC6,
                0xC7,
                0xC9,
                0xCA,
                0xCB,
                0xCD,
                0xCE,
                0xCF,
            ):
                if idx + 9 <= len(data):
                    h, w = struct.unpack(">HH", data[idx + 5 : idx + 9])
                    return ("image/jpeg", int(w), int(h))
                break
            idx += 2 + seg_len
        return ("image/jpeg", 0, 0)

    return ("image/jpeg", 0, 0)


def compute_track_dynamic_range(path: Path, sample_rate: int = 44100) -> Optional[int]:
    """Approximate TT Dynamic Range (DR) crest factor via 3-second RMS blocks."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    sr = sample_rate if sample_rate > 0 else 44100
    cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-i",
        str(path),
        "-f",
        "s16le",
        "-ac",
        "2",
        "-ar",
        str(sr),
        "-",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if proc.stdout is None:
            return None
        block_samples = sr * 3 * 2
        block_bytes = block_samples * 2
        block_rms: List[float] = []
        block_peaks: List[float] = []

        while True:
            chunk = proc.stdout.read(block_bytes)
            if not chunk or len(chunk) < 8:
                break
            arr = array.array("h")
            arr.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
            if not arr:
                continue
            peak = max(abs(x) for x in arr) / 32768.0
            sum_sq = sum((x / 32768.0) ** 2 for x in arr)
            rms = math.sqrt(sum_sq / len(arr))
            if rms > 1e-6 and peak > 1e-6:
                block_rms.append(rms)
                block_peaks.append(peak)
        proc.wait(timeout=10)
        if not block_rms:
            return None
        block_rms.sort(reverse=True)
        top_count = max(1, int(len(block_rms) * 0.2))
        top_rms = math.sqrt(sum(r * r for r in block_rms[:top_count]) / top_count)
        block_peaks.sort(reverse=True)
        ref_peak = block_peaks[1] if len(block_peaks) > 1 else block_peaks[0]
        if top_rms <= 0 or ref_peak <= 0:
            return None
        dr_db = 20.0 * math.log10(ref_peak / top_rms)
        return max(1, int(round(dr_db)))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Core Data Structures & Sorting
# ---------------------------------------------------------------------------

@dataclass
class TrackInfo:
    path: Path
    ext: str
    duration_sec: float = 0.0
    bitrate_bps: int = 0
    sample_rate: int = 0
    bit_depth: int = 0
    dr_score: Optional[int] = None
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    date: str = ""
    genre: str = ""
    track_num: str = ""
    disc_num: str = ""
    rg_track_gain: str = ""
    rg_album_gain: str = ""
    has_lyrics: bool = False
    lyrics_text: str = ""
    lyrics_synced: bool = False
    has_embedded_art: bool = False
    art_dims: Tuple[int, int] = (0, 0)


@dataclass
class AlbumGroup:
    key: str
    folder: Path
    is_loose_root: bool
    tracks: List[TrackInfo]
    cover_file: Optional[Path] = None

    @property
    def display_album(self) -> str:
        albums = [t.album.strip() for t in self.tracks if t.album.strip()]
        if albums:
            return max(set(albums), key=albums.count)
        return "Loose Root Tracks" if self.is_loose_root else self.folder.name

    @property
    def display_artist(self) -> str:
        artists = [(t.album_artist or t.artist).strip() for t in self.tracks if (t.album_artist or t.artist).strip()]
        if not artists:
            return "Unknown Artist"
        unique = set(artists)
        if len(unique) == 1:
            return artists[0]
        top = max(unique, key=artists.count)
        return top if artists.count(top) >= len(self.tracks) * 0.6 else "Various Artists"

    @property
    def display_year(self) -> str:
        years = [t.date.strip()[:4] for t in self.tracks if t.date.strip()]
        return max(set(years), key=years.count) if years else ""

    @property
    def display_genre(self) -> str:
        genres = [t.genre.strip() for t in self.tracks if t.genre.strip()]
        return max(set(genres), key=genres.count) if genres else ""

    @property
    def total_duration_sec(self) -> float:
        return sum(t.duration_sec for t in self.tracks)

    @property
    def missing_items_score(self) -> int:
        score = 0
        if not self.cover_file:
            score += 2
        for t in self.tracks:
            if not (t.artist or t.album_artist).strip():
                score += 1
            if not t.album.strip():
                score += 1
            if not t.title.strip():
                score += 1
            if not t.track_num.strip():
                score += 1
            if not t.date.strip():
                score += 1
            if not t.genre.strip():
                score += 1
            if not t.has_embedded_art:
                score += 1
            if not t.has_lyrics:
                score += 1
        return score

    def art_summary(self) -> Tuple[str, str]:
        emb = sum(1 for t in self.tracks if t.has_embedded_art)
        total = len(self.tracks)
        dims = next((t.art_dims for t in self.tracks if t.art_dims != (0, 0)), (0, 0))
        dim_str = f" ({dims[0]}x{dims[1]})" if dims != (0, 0) else ""
        if emb == total and self.cover_file:
            return (f"Complete{dim_str} [Embedded + {self.cover_file.name}]", "bold green")
        if emb > 0 or self.cover_file:
            parts = []
            if emb > 0:
                parts.append(f"Embedded {emb}/{total}")
            if self.cover_file:
                parts.append(self.cover_file.name)
            return (f"Partial{dim_str} ({', '.join(parts)})", "yellow")
        return ("Missing", "bold red")

    def metadata_summary(self) -> str:
        total = len(self.tracks)
        titled = sum(1 for t in self.tracks if t.title.strip())
        numbered = sum(1 for t in self.tracks if t.track_num.strip())
        lyr = sum(1 for t in self.tracks if t.has_lyrics)
        rg = sum(1 for t in self.tracks if t.rg_track_gain.strip() or t.rg_album_gain.strip())
        yr = self.display_year or "No Year"
        gn = self.display_genre or "No Genre"
        return (
            f"Year: {yr} | Genre: {gn} | Titles: {titled}/{total} | "
            f"Track#: {numbered}/{total} | Lyrics: {lyr}/{total} | RG: {rg}/{total}"
        )


def _year_int(g: AlbumGroup, default: int) -> int:
    y = g.display_year
    return int(y) if y.isdigit() else default


def sort_album_groups(groups: List[AlbumGroup], sort_mode: str) -> List[AlbumGroup]:
    if sort_mode == "tracks_desc":
        return sorted(groups, key=lambda g: (-len(g.tracks), g.folder.name.lower()))
    if sort_mode == "tracks_asc":
        return sorted(groups, key=lambda g: (len(g.tracks), g.folder.name.lower()))
    if sort_mode == "artist_asc":
        return sorted(
            groups,
            key=lambda g: (
                g.display_artist == "Unknown Artist",
                g.display_artist.lower(),
                g.display_album.lower(),
            ),
        )
    if sort_mode == "album_asc":
        return sorted(groups, key=lambda g: (g.display_album.lower(), g.display_artist.lower()))
    if sort_mode == "year_desc":
        return sorted(groups, key=lambda g: (-_year_int(g, -1), g.folder.name.lower()))
    if sort_mode == "year_asc":
        return sorted(groups, key=lambda g: (_year_int(g, 9999), g.folder.name.lower()))
    if sort_mode == "duration_desc":
        return sorted(groups, key=lambda g: (-g.total_duration_sec, g.folder.name.lower()))
    if sort_mode == "missing_desc":
        return sorted(groups, key=lambda g: (-g.missing_items_score, g.folder.name.lower()))

    return sorted(groups, key=lambda g: (not g.is_loose_root, g.folder.name.lower()))


# ---------------------------------------------------------------------------
# Metadata Reader & Writer
# ---------------------------------------------------------------------------

def _parse_num_str(val: str) -> str:
    return val.split("/")[0].strip() if val else ""


def read_track(path: Path) -> Optional[TrackInfo]:
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTS:
        return None
    try:
        audio = mutagen.File(str(path))
    except Exception:
        return None
    if audio is None or not getattr(audio, "info", None):
        return None

    length = float(getattr(audio.info, "length", 0.0) or 0.0)
    sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
    bit_depth = int(getattr(audio.info, "bits_per_sample", 0) or 0)
    if bit_depth == 0 and ext in {".dsf", ".dff"}:
        bit_depth = 1

    bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
    if bitrate == 0 and length > 0:
        try:
            bitrate = int((path.stat().st_size * 8) / length)
        except OSError:
            bitrate = 0

    info = TrackInfo(
        path=path,
        ext=ext,
        duration_sec=length,
        bitrate_bps=bitrate,
        sample_rate=sample_rate,
        bit_depth=bit_depth,
        dr_score=DR_CACHE.get(str(path.resolve())),
    )

    tags = audio.tags
    lyr_found = ""

    if tags is not None:
        if isinstance(audio, (FLAC, OggVorbis, OggOpus)):
            info.title = (tags.get("title") or [""])[0]
            info.artist = (tags.get("artist") or [""])[0]
            info.album = (tags.get("album") or [""])[0]
            info.album_artist = (tags.get("albumartist") or [""])[0]
            info.date = (tags.get("date") or tags.get("year") or [""])[0]
            info.genre = ", ".join(g for g in (tags.get("genre") or []) if g.strip())
            info.track_num = _parse_num_str((tags.get("tracknumber") or [""])[0])
            info.disc_num = _parse_num_str((tags.get("discnumber") or [""])[0])
            info.rg_track_gain = (tags.get("replaygain_track_gain") or [""])[0]
            info.rg_album_gain = (tags.get("replaygain_album_gain") or [""])[0]

            lyr_vals = tags.get("lyrics") or tags.get("unsyncedlyrics") or []
            if lyr_vals:
                lyr_found = str(lyr_vals[0]).strip()

            if isinstance(audio, FLAC) and audio.pictures:
                info.has_embedded_art = True
                pic = audio.pictures[0]
                _, w, h = get_image_info(pic.data)
                info.art_dims = (pic.width or w, pic.height or h)
            elif tags.get("metadata_block_picture"):
                info.has_embedded_art = True
                try:
                    pic = Picture(base64.b64decode(tags["metadata_block_picture"][0]))
                    _, w, h = get_image_info(pic.data)
                    info.art_dims = (pic.width or w, pic.height or h)
                except Exception:
                    pass

        elif isinstance(audio, MP4):
            info.title = (tags.get("\xa9nam") or [""])[0]
            info.artist = (tags.get("\xa9ART") or [""])[0]
            info.album = (tags.get("\xa9alb") or [""])[0]
            info.album_artist = (tags.get("aART") or [""])[0]
            info.date = (tags.get("\xa9day") or [""])[0]
            info.genre = ", ".join(str(g) for g in (tags.get("\xa9gen") or []) if str(g).strip())
            if tags.get("trkn"):
                info.track_num = str(tags["trkn"][0][0])
            if tags.get("disk"):
                info.disc_num = str(tags["disk"][0][0])
            if tags.get("\xa9lyr"):
                lyr_found = str(tags["\xa9lyr"][0]).strip()
            for rg_key, attr in (
                ("----:com.apple.iTunes:replaygain_track_gain", "rg_track_gain"),
                ("----:com.apple.iTunes:replaygain_album_gain", "rg_album_gain"),
            ):
                vals = tags.get(rg_key)
                if vals:
                    raw_v = vals[0]
                    setattr(
                        info,
                        attr,
                        raw_v.decode("utf-8", errors="ignore") if isinstance(raw_v, (bytes, bytearray)) else str(raw_v),
                    )
            if tags.get("covr"):
                info.has_embedded_art = True
                _, w, h = get_image_info(bytes(tags["covr"][0]))
                info.art_dims = (w, h)

        elif isinstance(tags, ID3) or hasattr(tags, "getall"):
            def _id3_text(frame_id: str) -> str:
                f = tags.get(frame_id)
                return str(f.text[0]) if f and getattr(f, "text", None) else ""

            info.title = _id3_text("TIT2")
            info.artist = _id3_text("TPE1")
            info.album = _id3_text("TALB")
            info.album_artist = _id3_text("TPE2")
            info.date = _id3_text("TDRC") or _id3_text("TYER")
            tcon = tags.get("TCON")
            info.genre = ", ".join(str(x) for x in tcon.text if str(x).strip()) if tcon and getattr(tcon, "text", None) else ""
            info.track_num = _parse_num_str(_id3_text("TRCK"))
            info.disc_num = _parse_num_str(_id3_text("TPOS"))

            if hasattr(tags, "getall"):
                for txxx in tags.getall("TXXX"):
                    desc = (getattr(txxx, "desc", "") or "").lower()
                    if desc == "replaygain_track_gain" and getattr(txxx, "text", None):
                        info.rg_track_gain = str(txxx.text[0])
                    elif desc == "replaygain_album_gain" and getattr(txxx, "text", None):
                        info.rg_album_gain = str(txxx.text[0])

            uslts = tags.getall("USLT") if hasattr(tags, "getall") else []
            sylts = tags.getall("SYLT") if hasattr(tags, "getall") else []
            if uslts and getattr(uslts[0], "text", None):
                lyr_found = str(uslts[0].text).strip()
            elif sylts and getattr(sylts[0], "text", None):
                lyr_found = "\n".join(str(line[0]) for line in sylts[0].text).strip()
                info.lyrics_synced = True

            apics = tags.getall("APIC") if hasattr(tags, "getall") else []
            if apics:
                info.has_embedded_art = True
                _, w, h = get_image_info(apics[0].data)
                info.art_dims = (w, h)

    if not lyr_found:
        sidecar_lrc = path.with_suffix(".lrc")
        if sidecar_lrc.is_file():
            try:
                lyr_found = sidecar_lrc.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                pass

    if lyr_found:
        info.has_lyrics = True
        info.lyrics_text = lyr_found
        if not info.lyrics_synced:
            info.lyrics_synced = is_synced_lrc(lyr_found)

    return info


def extract_embedded_art_bytes(path: Path) -> Optional[bytes]:
    try:
        audio = mutagen.File(str(path))
    except Exception:
        return None
    if audio is None or audio.tags is None:
        return None
    tags = audio.tags
    if isinstance(audio, FLAC) and audio.pictures:
        return audio.pictures[0].data
    if isinstance(audio, (OggVorbis, OggOpus)) and tags.get("metadata_block_picture"):
        try:
            return Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
        except Exception:
            return None
    if isinstance(audio, MP4) and tags.get("covr"):
        return bytes(tags["covr"][0])
    if hasattr(tags, "getall"):
        apics = tags.getall("APIC")
        if apics:
            return apics[0].data
    return None


def clear_embedded_art(path: Path) -> bool:
    try:
        audio = mutagen.File(str(path))
        if audio is None or audio.tags is None:
            return False
        if isinstance(audio, FLAC):
            audio.clear_pictures()
        elif isinstance(audio, (OggVorbis, OggOpus)):
            audio.tags.pop("metadata_block_picture", None)
        elif isinstance(audio, MP4):
            audio.tags.pop("covr", None)
        elif hasattr(audio.tags, "delall"):
            audio.tags.delall("APIC")
        audio.save()
        return True
    except Exception:
        return False


def write_track_metadata(
    path: Path,
    updates: Dict[str, Optional[str]],
    cover_bytes: Optional[bytes] = None,
    lyrics_text: Optional[str] = None,
    save_lrc_sidecar: bool = True,
) -> bool:
    try:
        audio = mutagen.File(str(path))
    except Exception:
        return False
    if audio is None:
        return False

    if audio.tags is None:
        try:
            audio.add_tags()
        except Exception:
            return False

    tags = audio.tags

    if isinstance(audio, (FLAC, OggVorbis, OggOpus)):
        simple_map = {
            "title": "title",
            "artist": "artist",
            "album": "album",
            "album_artist": "albumartist",
            "date": "date",
            "genre": "genre",
            "track_num": "tracknumber",
            "total_tracks": "totaltracks",
            "disc_num": "discnumber",
            "total_discs": "totaldiscs",
            "rg_track_gain": "replaygain_track_gain",
            "rg_album_gain": "replaygain_album_gain",
        }
        for key, tag_name in simple_map.items():
            val = updates.get(key)
            if val is not None:
                if val == "":
                    tags.pop(tag_name, None)
                else:
                    tags[tag_name] = [str(val)]

        if lyrics_text is not None:
            if lyrics_text == "":
                tags.pop("lyrics", None)
                tags.pop("unsyncedlyrics", None)
            else:
                tags["lyrics"] = [lyrics_text]

        if cover_bytes:
            mime, w, h = get_image_info(cover_bytes)
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.width = w
            pic.height = h
            pic.depth = 24
            pic.data = cover_bytes
            if isinstance(audio, FLAC):
                audio.clear_pictures()
                audio.add_picture(pic)
            else:
                tags["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]

        audio.save()

    elif isinstance(audio, MP4):
        mp4_map = {
            "title": "\xa9nam",
            "artist": "\xa9ART",
            "album": "\xa9alb",
            "album_artist": "aART",
            "date": "\xa9day",
            "genre": "\xa9gen",
        }
        for key, atom in mp4_map.items():
            val = updates.get(key)
            if val is not None:
                if val == "":
                    tags.pop(atom, None)
                else:
                    tags[atom] = [str(val)]

        if updates.get("track_num") is not None:
            val = str(updates["track_num"]).strip()
            if val == "":
                tags.pop("trkn", None)
            else:
                try:
                    t_num = int(val.split("/")[0])
                    t_tot = int(updates.get("total_tracks") or 0)
                    tags["trkn"] = [(t_num, t_tot)]
                except ValueError:
                    pass

        if updates.get("disc_num") is not None:
            val = str(updates["disc_num"]).strip()
            if val == "":
                tags.pop("disk", None)
            else:
                try:
                    d_num = int(val.split("/")[0])
                    d_tot = int(updates.get("total_discs") or 0)
                    tags["disk"] = [(d_num, d_tot)]
                except ValueError:
                    pass

        if lyrics_text is not None:
            if lyrics_text == "":
                tags.pop("\xa9lyr", None)
            else:
                tags["\xa9lyr"] = [lyrics_text]

        if cover_bytes:
            mime, _, _ = get_image_info(cover_bytes)
            fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            tags["covr"] = [MP4Cover(cover_bytes, imageformat=fmt)]

        audio.save()

    elif isinstance(tags, ID3) or hasattr(tags, "add"):
        def _set_text(cls, frame_id: str, val: Optional[str]):
            if val is None:
                return
            tags.delall(frame_id)
            if val != "":
                tags.add(cls(encoding=3, text=str(val)))

        _set_text(TIT2, "TIT2", updates.get("title"))
        _set_text(TPE1, "TPE1", updates.get("artist"))
        _set_text(TALB, "TALB", updates.get("album"))
        _set_text(TPE2, "TPE2", updates.get("album_artist"))
        _set_text(TDRC, "TDRC", updates.get("date"))
        _set_text(TCON, "TCON", updates.get("genre"))

        if updates.get("track_num") is not None:
            raw_t = str(updates["track_num"]).strip()
            if raw_t == "":
                tags.delall("TRCK")
            else:
                t_num = raw_t.split("/")[0]
                t_tot = updates.get("total_tracks")
                trck = f"{t_num}/{t_tot}" if t_tot else t_num
                _set_text(TRCK, "TRCK", trck)

        if updates.get("disc_num") is not None:
            raw_d = str(updates["disc_num"]).strip()
            if raw_d == "":
                tags.delall("TPOS")
            else:
                d_num = raw_d.split("/")[0]
                d_tot = updates.get("total_discs")
                tpos = f"{d_num}/{d_tot}" if d_tot else d_num
                _set_text(TPOS, "TPOS", tpos)

        for rg_key, desc_name in (
            ("rg_track_gain", "replaygain_track_gain"),
            ("rg_album_gain", "replaygain_album_gain"),
        ):
            rg_val = updates.get(rg_key)
            if rg_val is not None and hasattr(tags, "getall"):
                kept = [f for f in tags.getall("TXXX") if (getattr(f, "desc", "") or "").lower() != desc_name]
                tags.delall("TXXX")
                for f in kept:
                    tags.add(f)
                if rg_val != "":
                    tags.add(TXXX(encoding=3, desc=desc_name, text=[str(rg_val)]))

        if lyrics_text is not None:
            tags.delall("USLT")
            if lyrics_text != "":
                tags.add(USLT(encoding=Encoding.UTF8, lang="eng", desc="", text=lyrics_text))

        if cover_bytes:
            mime, _, _ = get_image_info(cover_bytes)
            tags.delall("APIC")
            tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover_bytes))

        audio.save()
    else:
        return False

    if lyrics_text and save_lrc_sidecar and is_synced_lrc(lyrics_text):
        try:
            path.with_suffix(".lrc").write_text(lyrics_text + "\n", encoding="utf-8")
        except OSError:
            pass

    return True


# ---------------------------------------------------------------------------
# Undo Snapshot System (.albumz-undo.json inside BASE_DIR)
# ---------------------------------------------------------------------------

UNDO_FILENAME = ".albumz-undo.json"


def get_undo_path(base_dir: Path) -> Path:
    return base_dir / UNDO_FILENAME


def save_undo_snapshot(
    base_dir: Path,
    description: str,
    tracks: Optional[List[TrackInfo]] = None,
    rename_pairs: Optional[List[Tuple[Path, Path]]] = None,
    include_art_bytes: bool = False,
    cover_folder: Optional[Path] = None,
    cover_folders: Optional[List[Path]] = None,
):
    files_data: List[Dict[str, Any]] = []
    if tracks:
        for tr in tracks:
            if not is_within_base(tr.path, base_dir) or not tr.path.is_file():
                continue
            lrc_path = tr.path.with_suffix(".lrc")
            sidecar_text = None
            if lrc_path.is_file():
                try:
                    sidecar_text = lrc_path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    pass

            art_b64 = ""
            if include_art_bytes and tr.has_embedded_art:
                raw_art = extract_embedded_art_bytes(tr.path)
                if raw_art:
                    art_b64 = base64.b64encode(raw_art).decode("ascii")

            files_data.append(
                {
                    "path": str(tr.path.resolve()),
                    "tags": {
                        "title": tr.title,
                        "artist": tr.artist,
                        "album": tr.album,
                        "album_artist": tr.album_artist,
                        "date": tr.date,
                        "genre": tr.genre,
                        "track_num": tr.track_num,
                        "disc_num": tr.disc_num,
                        "rg_track_gain": tr.rg_track_gain,
                        "rg_album_gain": tr.rg_album_gain,
                    },
                    "lyrics_text": tr.lyrics_text if tr.has_lyrics else "",
                    "sidecar_lrc": sidecar_text,
                    "include_art": include_art_bytes,
                    "art_b64": art_b64,
                }
            )

    renames_data: List[Dict[str, str]] = []
    if rename_pairs:
        for old_p, new_p in rename_pairs:
            renames_data.append(
                {
                    "old_path": str(old_p.resolve()),
                    "new_path": str(new_p.resolve()),
                }
            )

    folders_to_backup: List[Path] = []
    if cover_folder:
        folders_to_backup.append(cover_folder)
    if cover_folders:
        for cf in cover_folders:
            if cf not in folders_to_backup:
                folders_to_backup.append(cf)

    folder_covers_backup: List[Dict[str, str]] = []
    for cf in folders_to_backup:
        if is_within_base(cf, base_dir):
            existing_c = find_folder_cover(cf)
            if existing_c and existing_c.is_file():
                try:
                    folder_covers_backup.append(
                        {
                            "folder": str(cf.resolve()),
                            "filename": existing_c.name,
                            "data_b64": base64.b64encode(existing_c.read_bytes()).decode("ascii"),
                        }
                    )
                except OSError:
                    pass
            else:
                folder_covers_backup.append(
                    {
                        "folder": str(cf.resolve()),
                        "filename": "",
                        "data_b64": "",
                    }
                )

    snapshot = {
        "description": description,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "files": files_data,
        "renames": renames_data,
        "folder_covers": folder_covers_backup,
    }
    try:
        get_undo_path(base_dir).write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    except OSError:
        pass


def get_undo_summary(base_dir: Path) -> Optional[Tuple[str, str]]:
    up = get_undo_path(base_dir)
    if not up.is_file():
        return None
    try:
        data = json.loads(up.read_text(encoding="utf-8"))
        return (data.get("description", "Last operation"), data.get("timestamp", ""))
    except Exception:
        return None


def action_perform_undo(base_dir: Path):
    up = get_undo_path(base_dir)
    if not up.is_file():
        console.print("[yellow]No undo snapshot available in this directory.[/yellow]")
        return

    try:
        data = json.loads(up.read_text(encoding="utf-8"))
    except Exception:
        console.print("[red]Undo snapshot file is corrupted.[/red]")
        return

    desc = data.get("description", "Last operation")
    ts = data.get("timestamp", "")
    console.print(f"\n[bold yellow]Last Recorded Operation:[/bold yellow] {desc}  [dim]({ts})[/dim]")
    if not Confirm.ask("Revert this operation now?", default=True):
        return

    reverted_renames = 0
    for item in data.get("renames", []):
        old_p = Path(item["old_path"])
        new_p = Path(item["new_path"])
        if is_within_base(old_p, base_dir) and is_within_base(new_p, base_dir) and new_p.is_file() and not old_p.exists():
            new_p.rename(old_p)
            new_lrc = new_p.with_suffix(".lrc")
            if new_lrc.is_file():
                try:
                    new_lrc.rename(old_p.with_suffix(".lrc"))
                except OSError:
                    pass
            reverted_renames += 1

    entries = data.get("files", [])
    reverted_files = 0
    if entries:
        with make_progress(transient=True) as progress:
            task = progress.add_task("Restoring backup...", total=len(entries))
            for entry in entries:
                fp = Path(entry["path"])
                progress.update(task, description=f"Restoring: {_short(fp.name, 34)}")
                if is_within_base(fp, base_dir) and fp.is_file():
                    tags = entry.get("tags", {})
                    lyr_text = entry.get("lyrics_text", "")
                    art_bytes = base64.b64decode(entry["art_b64"]) if entry.get("art_b64") else None

                    if entry.get("include_art") and not art_bytes:
                        clear_embedded_art(fp)

                    if write_track_metadata(fp, tags, cover_bytes=art_bytes, lyrics_text=lyr_text, save_lrc_sidecar=False):
                        reverted_files += 1

                    lrc_p = fp.with_suffix(".lrc")
                    orig_sidecar = entry.get("sidecar_lrc")
                    if orig_sidecar is None:
                        if lrc_p.is_file():
                            try:
                                lrc_p.unlink()
                            except OSError:
                                pass
                    else:
                        try:
                            lrc_p.write_text(orig_sidecar, encoding="utf-8")
                        except OSError:
                            pass
                progress.advance(task)

    fc_list = data.get("folder_covers") or ([] if not data.get("folder_cover") else [data["folder_cover"]])
    for fc in fc_list:
        if fc and fc.get("folder"):
            f_dir = Path(fc["folder"])
            if is_within_base(f_dir, base_dir) and f_dir.is_dir():
                for cname in ("cover.jpg", "cover.jpeg", "cover.png"):
                    cp = f_dir / cname
                    if cp.is_file():
                        try:
                            cp.unlink()
                        except OSError:
                            pass
                if fc.get("filename") and fc.get("data_b64"):
                    try:
                        (f_dir / fc["filename"]).write_bytes(base64.b64decode(fc["data_b64"]))
                    except OSError:
                        pass

    try:
        up.unlink()
    except OSError:
        pass

    console.print(
        f"[bold green]✓ Undo complete (restored {reverted_files} tag records, {reverted_renames} filenames).[/bold green]"
    )


# ---------------------------------------------------------------------------
# Directory Scanner & Conflict Detector
# ---------------------------------------------------------------------------

def is_within_base(target: Path, base_dir: Path) -> bool:
    try:
        target.resolve().relative_to(base_dir.resolve())
        return True
    except ValueError:
        return False


def find_folder_cover(folder: Path) -> Optional[Path]:
    candidates = ["cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.png", "front.jpg"]
    for name in candidates:
        p = folder / name
        if p.is_file():
            return p
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            return p
    return None


def track_sort_key(t: TrackInfo):
    try:
        d = int(t.disc_num) if t.disc_num else 1
    except ValueError:
        d = 1
    try:
        tr = int(t.track_num) if t.track_num else 9999
    except ValueError:
        tr = 9999
    return (d, tr, t.path.name.lower())


def detect_group_conflicts(group: AlbumGroup) -> List[str]:
    warnings: List[str] = []

    by_slot: Dict[Tuple[str, int], List[TrackInfo]] = {}
    for t in group.tracks:
        if t.track_num.isdigit():
            d_key = t.disc_num if t.disc_num.isdigit() else "1"
            by_slot.setdefault((d_key, int(t.track_num)), []).append(t)

    for (d_key, t_num), items in sorted(by_slot.items()):
        if len(items) > 1:
            names = ", ".join(f"{x.path.name}" for x in items)
            warnings.append(f"Duplicate Track #{t_num:02d} (Disc {d_key}): {names}")

    by_stem: Dict[str, List[TrackInfo]] = {}
    for t in group.tracks:
        norm_stem = re.sub(r"\s+", " ", t.path.stem.strip().lower())
        by_stem.setdefault(norm_stem, []).append(t)

    for stem, items in sorted(by_stem.items()):
        exts = {x.ext for x in items}
        if len(items) > 1 and len(exts) > 1:
            names = ", ".join(x.path.name for x in items)
            warnings.append(f"Mixed-format duplicate files: {names}")

    return warnings


def rescan_single_group(group: AlbumGroup, base_dir: Path) -> Optional[AlbumGroup]:
    if group.is_loose_root:
        loose_tracks: List[TrackInfo] = []
        for item in sorted(base_dir.iterdir()):
            if item.is_file() and item.suffix.lower() in SUPPORTED_EXTS:
                tr = read_track(item)
                if tr:
                    loose_tracks.append(tr)
        if not loose_tracks:
            return None
        loose_tracks.sort(key=track_sort_key)
        return AlbumGroup(
            key="__root_loose__",
            folder=base_dir,
            is_loose_root=True,
            tracks=loose_tracks,
            cover_file=find_folder_cover(base_dir),
        )

    if not group.folder.is_dir():
        return None
    sub_tracks: List[TrackInfo] = []
    for root, dirs, files in os.walk(group.folder):
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")]
        for f in sorted(files):
            fp = Path(root) / f
            if fp.suffix.lower() in SUPPORTED_EXTS:
                tr = read_track(fp)
                if tr:
                    sub_tracks.append(tr)
    if not sub_tracks:
        return None
    sub_tracks.sort(key=track_sort_key)
    return AlbumGroup(
        key=group.folder.name,
        folder=group.folder,
        is_loose_root=False,
        tracks=sub_tracks,
        cover_file=find_folder_cover(group.folder),
    )


def scan_base_dir(base_dir: Path, show_progress: bool = True) -> List[AlbumGroup]:
    loose_paths: List[Path] = []
    sub_buckets: List[Tuple[Path, List[Path]]] = []

    with console.status("[cyan]Discovering audio folders & files...[/cyan]"):
        for item in sorted(base_dir.iterdir()):
            if item.name.startswith("."):
                continue
            if item.is_file() and item.suffix.lower() in SUPPORTED_EXTS:
                loose_paths.append(item)
            elif item.is_dir():
                bucket_files: List[Path] = []
                for root, dirs, files in os.walk(item):
                    dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")]
                    for f in sorted(files):
                        fp = Path(root) / f
                        if fp.suffix.lower() in SUPPORTED_EXTS:
                            bucket_files.append(fp)
                if bucket_files:
                    sub_buckets.append((item, bucket_files))

    total_files = len(loose_paths) + sum(len(b[1]) for b in sub_buckets)
    groups: List[AlbumGroup] = []

    if total_files == 0:
        return groups

    if show_progress:
        with make_progress(transient=True) as progress:
            task = progress.add_task("Reading audio tags...", total=total_files)

            if loose_paths:
                loose_tracks: List[TrackInfo] = []
                for fp in loose_paths:
                    progress.update(task, description=f"Reading [root]: {_short(fp.name, 26)}")
                    tr = read_track(fp)
                    if tr:
                        loose_tracks.append(tr)
                    progress.advance(task)
                if loose_tracks:
                    loose_tracks.sort(key=track_sort_key)
                    groups.append(
                        AlbumGroup(
                            key="__root_loose__",
                            folder=base_dir,
                            is_loose_root=True,
                            tracks=loose_tracks,
                            cover_file=find_folder_cover(base_dir),
                        )
                    )

            for sub, bucket_files in sub_buckets:
                sub_tracks: List[TrackInfo] = []
                for fp in bucket_files:
                    progress.update(task, description=f"Reading [{_short(sub.name, 16)}]: {_short(fp.name, 22)}")
                    tr = read_track(fp)
                    if tr:
                        sub_tracks.append(tr)
                    progress.advance(task)
                if sub_tracks:
                    sub_tracks.sort(key=track_sort_key)
                    groups.append(
                        AlbumGroup(
                            key=sub.name,
                            folder=sub,
                            is_loose_root=False,
                            tracks=sub_tracks,
                            cover_file=find_folder_cover(sub),
                        )
                    )
    else:
        if loose_paths:
            loose_tracks = [tr for fp in loose_paths if (tr := read_track(fp)) is not None]
            if loose_tracks:
                loose_tracks.sort(key=track_sort_key)
                groups.append(
                    AlbumGroup(
                        key="__root_loose__",
                        folder=base_dir,
                        is_loose_root=True,
                        tracks=loose_tracks,
                        cover_file=find_folder_cover(base_dir),
                    )
                )
        for sub, bucket_files in sub_buckets:
            sub_tracks = [tr for fp in bucket_files if (tr := read_track(fp)) is not None]
            if sub_tracks:
                sub_tracks.sort(key=track_sort_key)
                groups.append(
                    AlbumGroup(
                        key=sub.name,
                        folder=sub,
                        is_loose_root=False,
                        tracks=sub_tracks,
                        cover_file=find_folder_cover(sub),
                    )
                )

    return groups


# ---------------------------------------------------------------------------
# Interactive Terminal Checklist Selector (Alternate Screen + Single-Line Rows)
# ---------------------------------------------------------------------------

def parse_index_selection(raw: str, max_idx: int) -> List[int]:
    if raw.strip().lower() == "all":
        return list(range(1, max_idx + 1))
    chosen: List[int] = []
    for part in raw.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            if a.isdigit() and b.isdigit():
                for n in range(int(a), int(b) + 1):
                    if 1 <= n <= max_idx and n not in chosen:
                        chosen.append(n)
        elif part.isdigit():
            n = int(part)
            if 1 <= n <= max_idx and n not in chosen:
                chosen.append(n)
    return chosen


def _read_keypress() -> str:
    """
    Read a single keystroke (handles Up/Down/PgUp/PgDn/Home/End, Space, Enter, Esc, letters).
    Uses tty.setcbreak on POSIX so OPOST/ONLCR output newline handling stays intact.
    """
    if os.name == "nt":
        ch = msvcrt.getch()
        if ch in (b"\x00", b"\xe0"):
            ch2 = msvcrt.getch()
            if ch2 == b"H":
                return "UP"
            if ch2 == b"P":
                return "DOWN"
            if ch2 == b"I":
                return "PGUP"
            if ch2 == b"Q":
                return "PGDN"
            if ch2 == b"G":
                return "HOME"
            if ch2 == b"O":
                return "END"
            return ""
        if ch in (b"\r", b"\n"):
            return "ENTER"
        if ch == b" ":
            return "SPACE"
        if ch == b"\x1b":
            return "ESC"
        if ch == b"\x03":
            raise KeyboardInterrupt
        return ch.decode("utf-8", errors="ignore")

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        ch = os.read(fd, 1)
        if ch == b"\x03":
            raise KeyboardInterrupt
        if ch in (b"\r", b"\n"):
            return "ENTER"
        if ch == b" ":
            return "SPACE"
        if ch == b"\x1b":
            rlist, _, _ = select.select([fd], [], [], 0.05)
            if rlist:
                seq1 = os.read(fd, 1)
                if seq1 in (b"[", b"O"):
                    rlist2, _, _ = select.select([fd], [], [], 0.05)
                    if rlist2:
                        seq2 = os.read(fd, 1)
                        if seq2 == b"A":
                            return "UP"
                        if seq2 == b"B":
                            return "DOWN"
                        if seq2 == b"H":
                            return "HOME"
                        if seq2 == b"F":
                            return "END"
                        if seq2 in (b"1", b"4", b"5", b"6"):
                            rlist3, _, _ = select.select([fd], [], [], 0.05)
                            if rlist3:
                                os.read(fd, 1)
                            if seq2 == b"1":
                                return "HOME"
                            if seq2 == b"4":
                                return "END"
                            return "PGUP" if seq2 == b"5" else "PGDN"
            return "ESC"
        return ch.decode("utf-8", errors="ignore")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def _render_checklist_panel(
    groups: List[AlbumGroup],
    checked: List[bool],
    cursor: int,
    title: str,
    subtitle: str,
) -> Panel:
    selected_count = sum(1 for c in checked if c)
    term_height = max(18, console.size.height)
    max_visible = max(5, term_height - 14)

    start = 0
    if len(groups) > max_visible:
        half = max_visible // 2
        start = max(0, min(cursor - half, len(groups) - max_visible))
    end = min(len(groups), start + max_visible)

    table = Table(
        box=box.SIMPLE,
        show_header=True,
        header_style="bold white",
        expand=True,
        padding=(0, 1),
    )
    table.add_column("", width=2, justify="center", no_wrap=True)
    table.add_column("Pick", width=5, justify="center", no_wrap=True)
    table.add_column("#", width=4, justify="right", style="dim", no_wrap=True)
    table.add_column("Album / Folder", ratio=3, no_wrap=True, overflow="ellipsis")
    table.add_column("Artist", ratio=2, no_wrap=True, overflow="ellipsis")
    table.add_column("Tracks", width=6, justify="right", no_wrap=True)
    table.add_column("Year", width=6, justify="center", no_wrap=True)
    table.add_column("Genre", width=18, no_wrap=True, overflow="ellipsis")
    table.add_column("Art", width=5, justify="center", no_wrap=True)
    table.add_column("Lyrics", width=7, justify="center", no_wrap=True)

    if start > 0:
        table.add_row(
            "",
            "",
            "",
            Text(f"↑ {start} more album(s) above...", style="dim italic", no_wrap=True, overflow="ellipsis"),
            "",
            "",
            "",
            "",
            "",
            "",
        )

    for idx in range(start, end):
        g = groups[idx]
        is_cur = idx == cursor
        is_chk = checked[idx]

        pointer = Text("▸", style="bold bright_yellow") if is_cur else Text(" ")
        box_txt = Text("[✓]", style="bold bright_green") if is_chk else Text("[ ]", style="dim white")

        emb_count = sum(1 for t in g.tracks if t.has_embedded_art)
        if emb_count == len(g.tracks) and g.cover_file:
            art_badge = Text("✓", style="bold green")
        elif emb_count > 0 or g.cover_file:
            art_badge = Text("Part", style="yellow")
        else:
            art_badge = Text("✗", style="red")

        lyr_count = sum(1 for t in g.tracks if t.has_lyrics)
        if lyr_count == len(g.tracks):
            lyr_badge = Text(f"{lyr_count}/{len(g.tracks)}", style="bold green")
        elif lyr_count > 0:
            lyr_badge = Text(f"{lyr_count}/{len(g.tracks)}", style="yellow")
        else:
            lyr_badge = Text(f"0/{len(g.tracks)}", style="red")

        row_style = "on grey19" if is_cur else ""
        alb_style = "bold bright_cyan" if is_chk else "white"
        art_style = "bold bright_green" if is_chk else "dim green"

        table.add_row(
            pointer,
            box_txt,
            str(idx + 1),
            Text(g.display_album, style=alb_style, no_wrap=True, overflow="ellipsis"),
            Text(g.display_artist, style=art_style, no_wrap=True, overflow="ellipsis"),
            str(len(g.tracks)),
            g.display_year or "-",
            Text(g.display_genre or "-", style="yellow" if g.display_genre else "dim", no_wrap=True, overflow="ellipsis"),
            art_badge,
            lyr_badge,
            style=row_style,
        )

    if end < len(groups):
        table.add_row(
            "",
            "",
            "",
            Text(f"↓ {len(groups) - end} more album(s) below...", style="dim italic", no_wrap=True, overflow="ellipsis"),
            "",
            "",
            "",
            "",
            "",
            "",
        )

    controls = Text.assemble(
        ("Selected: ", "bold white"),
        (f"{selected_count}/{len(groups)}", "bold bright_green" if selected_count else "bold yellow"),
        ("  |  ", "dim"),
        ("[↑/↓]", "bold bright_yellow"),
        (" Move  ", "dim white"),
        ("[Space]", "bold bright_yellow"),
        (" Check  ", "dim white"),
        ("[A]", "bold bright_yellow"),
        (" All  ", "dim white"),
        ("[N]", "bold bright_yellow"),
        (" None  ", "dim white"),
        ("[I]", "bold bright_yellow"),
        (" Invert  ", "dim white"),
        ("[/]", "bold bright_yellow"),
        (" #s  ", "dim white"),
        ("[Enter]", "bold bright_green"),
        (" Confirm  ", "dim white"),
        ("[Q/Esc]", "bold red"),
        (" Cancel", "dim white"),
        no_wrap=True,
        overflow="ellipsis",
    )

    body = Table.grid(expand=True)
    if subtitle:
        body.add_row(Text(subtitle, style="dim white", no_wrap=True, overflow="ellipsis"))
    body.add_row(table)
    body.add_row(controls)

    return Panel(
        body,
        title=f"[bold cyan]{title}[/bold cyan]",
        border_style="bright_cyan",
        box=box.ROUNDED,
    )


def select_albums_checklist(
    groups: List[AlbumGroup],
    title: str = "Select Albums to Edit",
    default_checked: bool = False,
    subtitle: str = "",
) -> Optional[List[AlbumGroup]]:
    if not groups:
        return []

    checked = [default_checked] * len(groups)

    if not sys.stdin.isatty():
        console.print(_render_checklist_panel(groups, checked, 0, title, subtitle))
        raw = Prompt.ask("Enter album numbers to select (e.g. 1,3,5-8 or all, 0 to cancel)", default="0").strip()
        if raw == "0":
            return None
        idxs = parse_index_selection(raw, len(groups))
        return [groups[i - 1] for i in idxs]

    cursor = 0
    with Live(
        _render_checklist_panel(groups, checked, cursor, title, subtitle),
        console=console,
        screen=True,
        auto_refresh=False,
    ) as live:
        live.refresh()
        while True:
            key = _read_keypress()
            if key in ("UP", "k", "K"):
                cursor = max(0, cursor - 1)
            elif key in ("DOWN", "j", "J"):
                cursor = min(len(groups) - 1, cursor + 1)
            elif key == "PGUP":
                cursor = max(0, cursor - 12)
            elif key == "PGDN":
                cursor = min(len(groups) - 1, cursor + 12)
            elif key in ("HOME", "g"):
                cursor = 0
            elif key in ("END", "G"):
                cursor = len(groups) - 1
            elif key in ("SPACE", "x", "X"):
                checked[cursor] = not checked[cursor]
            elif key in ("a", "A"):
                checked = [True] * len(groups)
            elif key in ("n", "N"):
                checked = [False] * len(groups)
            elif key in ("i", "I"):
                checked = [not c for c in checked]
            elif key == "/":
                live.stop()
                try:
                    raw = Prompt.ask(
                        "Toggle album numbers/ranges (e.g. 1,3,5-8 or all/none, blank to return)",
                        default="",
                    ).strip().lower()
                    if raw == "all":
                        checked = [True] * len(groups)
                    elif raw == "none":
                        checked = [False] * len(groups)
                    elif raw:
                        for n in parse_index_selection(raw, len(groups)):
                            checked[n - 1] = not checked[n - 1]
                finally:
                    live.start()
            elif key == "ENTER":
                selected = [g for g, c in zip(groups, checked) if c]
                if not selected:
                    live.stop()
                    try:
                        if Confirm.ask("No albums are checked. Cancel selection?", default=True):
                            return None
                    finally:
                        live.start()
                else:
                    return selected
            elif key in ("ESC", "q", "Q"):
                return None

            live.update(_render_checklist_panel(groups, checked, cursor, title, subtitle), refresh=True)


# ---------------------------------------------------------------------------
# Online Metadata, Cover Art & Multi-Source Lyrics Search (MB, iTunes, Discogs)
# ---------------------------------------------------------------------------

@dataclass
class OnlineRelease:
    source: str
    release_id: str
    artist: str
    album: str
    year: str
    genre: str
    track_count: int
    country_or_format: str
    art_url: str = ""
    tracks: List[Dict[str, str]] = field(default_factory=list)


@dataclass
class OnlineLyricsResult:
    source: str
    artist: str
    track_name: str
    album_name: str
    duration: int
    synced_lyrics: str
    plain_lyrics: str

    @property
    def best_lyrics(self) -> str:
        return (self.synced_lyrics or self.plain_lyrics or "").strip()

    @property
    def is_synced(self) -> bool:
        return bool(self.synced_lyrics and self.synced_lyrics.strip())


def search_musicbrainz(query: str, limit: int = 5) -> List[OnlineRelease]:
    results: List[OnlineRelease] = []
    url = "https://musicbrainz.org/ws/2/release/"
    params = {"query": query, "fmt": "json", "limit": limit}
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return results

    for rel in data.get("releases", []):
        mbid = rel.get("id", "")
        title = rel.get("title", "")
        ac = rel.get("artist-credit") or []
        artist = "".join(
            (c.get("name") or c.get("artist", {}).get("name", "")) + c.get("joinphrase", "")
            for c in ac
        ).strip()
        date = (rel.get("date") or "")[:4]
        country = rel.get("country") or ""
        media = rel.get("media") or []
        fmt = media[0].get("format", "") if media else ""
        t_count = sum(m.get("track-count", 0) for m in media)
        has_caa = rel.get("cover-art-archive", {}).get("front", False)
        art_url = f"https://coverartarchive.org/release/{mbid}/front" if (mbid and has_caa) else ""

        rel_tags = rel.get("tags") or []
        valid_tags = [
            t.get("name", "")
            for t in sorted(rel_tags, key=lambda x: x.get("count", 0), reverse=True)
            if t.get("name", "").lower() not in IGNORED_MB_TAGS
        ]
        preview_genre = valid_tags[0].title() if valid_tags else ""

        results.append(
            OnlineRelease(
                source="MusicBrainz",
                release_id=mbid,
                artist=artist,
                album=title,
                year=date,
                genre=preview_genre,
                track_count=t_count,
                country_or_format=f"{country} {fmt}".strip() or "Release",
                art_url=art_url,
            )
        )
    return results


def _extract_best_mb_genre(data: dict) -> str:
    rg = data.get("release-group") or {}
    for bucket in (data.get("genres") or [], rg.get("genres") or []):
        if bucket:
            ranked = sorted(bucket, key=lambda g: g.get("count", 0), reverse=True)
            name = (ranked[0].get("name") or "").strip()
            if name:
                return name.title()
    for bucket in (data.get("tags") or [], rg.get("tags") or []):
        if bucket:
            ranked = sorted(bucket, key=lambda t: t.get("count", 0), reverse=True)
            for item in ranked:
                name = (item.get("name") or "").strip()
                if name and name.lower() not in IGNORED_MB_TAGS:
                    return name.title()
    return ""


def fetch_musicbrainz_details(rel: OnlineRelease) -> OnlineRelease:
    url = f"https://musicbrainz.org/ws/2/release/{rel.release_id}"
    params = {"inc": "recordings+artist-credits+genres+tags+release-groups", "fmt": "json"}
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return rel

    extracted_genre = _extract_best_mb_genre(data)
    if extracted_genre:
        rel.genre = extracted_genre

    tracks_out: List[Dict[str, str]] = []
    media_list = data.get("media") or []
    total_discs = len(media_list)
    for m_idx, medium in enumerate(media_list, start=1):
        disc_num = str(medium.get("position") or m_idx)
        m_tracks = medium.get("tracks") or []
        for t_idx, tr in enumerate(m_tracks, start=1):
            t_num = str(tr.get("number") or t_idx)
            t_title = tr.get("title") or tr.get("recording", {}).get("title", "")
            tracks_out.append(
                {
                    "disc": disc_num,
                    "total_discs": str(total_discs),
                    "track": t_num,
                    "total_tracks": str(len(m_tracks)),
                    "title": t_title,
                }
            )
    rel.tracks = tracks_out
    if not rel.art_url:
        rel.art_url = f"https://coverartarchive.org/release/{rel.release_id}/front"
    return rel


def search_itunes(query: str, limit: int = 5) -> List[OnlineRelease]:
    results: List[OnlineRelease] = []
    url = "https://itunes.apple.com/search"
    params = {"term": query, "entity": "album", "limit": limit}
    try:
        resp = requests.get(url, params=params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return results

    for item in data.get("results", []):
        cid = str(item.get("collectionId", ""))
        art_100 = item.get("artworkUrl100", "")
        art_hi = art_100.replace("100x100bb", "1200x1200bb") if art_100 else ""
        results.append(
            OnlineRelease(
                source="iTunes",
                release_id=cid,
                artist=item.get("artistName", ""),
                album=item.get("collectionName", ""),
                year=(item.get("releaseDate") or "")[:4],
                genre=item.get("primaryGenreName", ""),
                track_count=int(item.get("trackCount", 0) or 0),
                country_or_format=item.get("country", "Digital"),
                art_url=art_hi,
            )
        )
    return results


def fetch_itunes_details(rel: OnlineRelease) -> OnlineRelease:
    url = "https://itunes.apple.com/lookup"
    params = {"id": rel.release_id, "entity": "song"}
    try:
        resp = requests.get(url, params=params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return rel

    songs = [r for r in data.get("results", []) if r.get("wrapperType") == "track"]
    tracks_out: List[Dict[str, str]] = []
    for s in songs:
        tracks_out.append(
            {
                "disc": str(s.get("discNumber") or 1),
                "total_discs": str(s.get("discCount") or 1),
                "track": str(s.get("trackNumber") or ""),
                "total_tracks": str(s.get("trackCount") or len(songs)),
                "title": s.get("trackName") or "",
            }
        )
    rel.tracks = tracks_out
    return rel


def _clean_discogs_artist(name: str) -> str:
    return re.sub(r"\s*\(\d+\)$", "", name or "").strip()


def search_discogs(query: str, limit: int = 5) -> List[OnlineRelease]:
    global DISCOGS_AUTH_WARNED
    token = get_discogs_token()
    if not token:
        return []
    results: List[OnlineRelease] = []
    url = "https://api.discogs.com/database/search"
    params = {"q": query, "type": "release", "per_page": limit}
    headers = {
        "User-Agent": USER_AGENT,
        "Authorization": f"Discogs token={token}",
    }
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=HTTP_TIMEOUT)
        if resp.status_code == 401:
            if not DISCOGS_AUTH_WARNED:
                console.print("[bold red]⚠ Discogs API returned 401 Unauthorized — check your token with [D].[/bold red]")
                DISCOGS_AUTH_WARNED = True
            return []
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return results

    for item in data.get("results", []):
        rel_id = str(item.get("id", ""))
        raw_title = item.get("title", "")
        if " - " in raw_title:
            raw_art, raw_alb = raw_title.split(" - ", 1)
        else:
            raw_art, raw_alb = "", raw_title

        artist = _clean_discogs_artist(raw_art)
        album = raw_alb.strip()
        year = str(item.get("year") or "")[:4]

        combined_genres: List[str] = []
        for g in list(item.get("genre") or []) + list(item.get("style") or []):
            gc = str(g).strip()
            if gc and gc not in combined_genres:
                combined_genres.append(gc)
        genre_str = ", ".join(combined_genres[:3])

        country = item.get("country") or ""
        fmts = ", ".join((item.get("format") or [])[:2])
        cover_url = item.get("cover_image") or ""
        if "spacer.gif" in cover_url:
            cover_url = ""

        results.append(
            OnlineRelease(
                source="Discogs",
                release_id=rel_id,
                artist=artist,
                album=album,
                year=year,
                genre=genre_str,
                track_count=0,
                country_or_format=f"{country} {fmts}".strip() or "Discogs",
                art_url=cover_url,
            )
        )
    return results


def fetch_discogs_details(rel: OnlineRelease) -> OnlineRelease:
    global DISCOGS_AUTH_WARNED
    token = get_discogs_token()
    if not token:
        return rel
    url = f"https://api.discogs.com/releases/{rel.release_id}"
    headers = {
        "User-Agent": USER_AGENT,
        "Authorization": f"Discogs token={token}",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        if resp.status_code == 401:
            if not DISCOGS_AUTH_WARNED:
                console.print("[bold red]⚠ Discogs API returned 401 Unauthorized — check your token with [D].[/bold red]")
                DISCOGS_AUTH_WARNED = True
            return rel
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return rel

    artists = data.get("artists") or []
    if artists:
        art_parts = []
        for a in artists:
            nm = _clean_discogs_artist(a.get("name", ""))
            join = a.get("join", "")
            art_parts.append(f"{nm} {join}".strip() if join else nm)
        joined_art = " ".join(art_parts).strip()
        if joined_art:
            rel.artist = joined_art

    if data.get("title"):
        rel.album = data["title"].strip()
    if data.get("year"):
        rel.year = str(data["year"])[:4]

    combined_genres: List[str] = []
    for g in list(data.get("genres") or []) + list(data.get("styles") or []):
        gc = str(g).strip()
        if gc and gc not in combined_genres:
            combined_genres.append(gc)
    if combined_genres:
        rel.genre = ", ".join(combined_genres[:3])

    images = data.get("images") or []
    if images:
        primary = next((im for im in images if im.get("type") == "primary"), images[0])
        hi_url = primary.get("uri") or primary.get("resource_url") or ""
        if hi_url and "spacer.gif" not in hi_url:
            rel.art_url = hi_url

    raw_tracks = [t for t in (data.get("tracklist") or []) if t.get("type_") == "track"]
    tracks_out: List[Dict[str, str]] = []
    discs_seen: List[str] = []
    parsed_items: List[Tuple[str, str, str]] = []

    for idx, tr in enumerate(raw_tracks, start=1):
        pos = str(tr.get("position") or "").strip()
        title = str(tr.get("title") or "").strip()
        m = re.match(r"^(?:CD)?(\d+)[-–.](\d+)$", pos, re.IGNORECASE)
        if m:
            d_num, t_num = m.group(1), str(int(m.group(2)))
        else:
            d_num = "1"
            t_num = str(int(pos)) if pos.isdigit() else str(idx)
        if d_num not in discs_seen:
            discs_seen.append(d_num)
        parsed_items.append((d_num, t_num, title))

    total_discs = max(1, len(discs_seen))
    per_disc_counts: Dict[str, int] = {}
    for d_num, _, _ in parsed_items:
        per_disc_counts[d_num] = per_disc_counts.get(d_num, 0) + 1

    for d_num, t_num, title in parsed_items:
        tracks_out.append(
            {
                "disc": d_num,
                "total_discs": str(total_discs),
                "track": t_num,
                "total_tracks": str(per_disc_counts.get(d_num, len(parsed_items))),
                "title": title,
            }
        )

    rel.tracks = tracks_out
    rel.track_count = len(tracks_out)
    return rel


def fetch_release_details(rel: OnlineRelease) -> OnlineRelease:
    if rel.source == "MusicBrainz":
        return fetch_musicbrainz_details(rel)
    if rel.source == "Discogs":
        return fetch_discogs_details(rel)
    return fetch_itunes_details(rel)


def search_all_databases(
    query: str,
    progress: Optional[Progress] = None,
    sub_task_id: Optional[TaskID] = None,
) -> List[OnlineRelease]:
    has_discogs = bool(get_discogs_token())
    short_q = _short(query, 24)

    if progress is not None and sub_task_id is not None:
        progress.update(sub_task_id, description=f"Querying MusicBrainz: '{short_q}'")
        mb = search_musicbrainz(query, limit=5)
        progress.update(sub_task_id, description=f"Querying iTunes: '{short_q}'")
        it = search_itunes(query, limit=5)
        dg: List[OnlineRelease] = []
        if has_discogs:
            progress.update(sub_task_id, description=f"Querying Discogs: '{short_q}'")
            dg = search_discogs(query, limit=5)
        return mb + it + dg

    with console.status(f"[cyan]Querying MusicBrainz for '{query}'...[/cyan]") as status:
        mb = search_musicbrainz(query, limit=5)
        status.update(f"[cyan]Querying iTunes for '{query}'...[/cyan]")
        it = search_itunes(query, limit=5)
        dg = []
        if has_discogs:
            status.update(f"[cyan]Querying Discogs for '{query}'...[/cyan]")
            dg = search_discogs(query, limit=5)
    return mb + it + dg


def download_artwork(url: str) -> Optional[bytes]:
    if not url:
        return None
    headers = {"User-Agent": USER_AGENT}
    token = get_discogs_token()
    if "discogs.com" in url and token:
        headers["Authorization"] = f"Discogs token={token}"
    try:
        resp = requests.get(url, headers=headers, timeout=(5, 12), allow_redirects=True)
        if resp.status_code == 200 and resp.content and len(resp.content) > 512:
            ctype = resp.headers.get("Content-Type", "")
            if "image" in ctype or resp.content[:2] == b"\xff\xd8" or resp.content[:8] == b"\x89PNG\r\n\x1a\n":
                return resp.content
    except Exception:
        pass
    return None


def _parse_lrclib_item(item: dict) -> OnlineLyricsResult:
    return OnlineLyricsResult(
        source="LRCLIB",
        artist=item.get("artistName") or "",
        track_name=item.get("trackName") or "",
        album_name=item.get("albumName") or "",
        duration=int(round(float(item.get("duration") or 0))),
        synced_lyrics=item.get("syncedLyrics") or "",
        plain_lyrics=item.get("plainLyrics") or "",
    )


def search_lrclib_candidates(query: str = "", artist: str = "", title: str = "") -> List[OnlineLyricsResult]:
    headers = {"User-Agent": USER_AGENT}
    params: Dict[str, str] = {}
    if query.strip():
        params["q"] = query.strip()
    else:
        if title.strip():
            params["track_name"] = title.strip()
        if artist.strip():
            params["artist_name"] = artist.strip()
    if not params:
        return []

    try:
        resp = requests.get("https://lrclib.net/api/search", params=params, headers=headers, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        return [_parse_lrclib_item(item) for item in data if isinstance(item, dict)]
    except Exception:
        return []


def fetch_lrclib(artist: str, title: str, album: str = "", duration_sec: float = 0.0) -> Optional[OnlineLyricsResult]:
    if not artist.strip() or not title.strip():
        return None
    headers = {"User-Agent": USER_AGENT}

    params: Dict[str, object] = {"artist_name": artist.strip(), "track_name": title.strip()}
    if album.strip():
        params["album_name"] = album.strip()
    if duration_sec > 0:
        params["duration"] = int(round(duration_sec))

    try:
        resp = requests.get("https://lrclib.net/api/get", params=params, headers=headers, timeout=HTTP_TIMEOUT)
        if resp.status_code == 200:
            parsed = _parse_lrclib_item(resp.json())
            if parsed.best_lyrics:
                return parsed
    except Exception:
        pass

    results = search_lrclib_candidates(artist=artist, title=title)
    valid = [r for r in results if r.best_lyrics]
    if not valid:
        return None

    if duration_sec > 0:
        valid.sort(key=lambda r: (not r.is_synced, abs(r.duration - round(duration_sec))))
    else:
        valid.sort(key=lambda r: not r.is_synced)
    return valid[0]


def fetch_lyrics_ovh(artist: str, title: str) -> Optional[OnlineLyricsResult]:
    if not artist.strip() or not title.strip():
        return None
    url = f"https://api.lyrics.ovh/v1/{quote(artist.strip())}/{quote(title.strip())}"
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, headers=headers, timeout=(4, 6))
        if resp.status_code != 200:
            return None
        data = resp.json()
        raw_lyr = (data.get("lyrics") or "").replace("\r\n", "\n").strip()
        lines = raw_lyr.splitlines()
        if lines and lines[0].lower().startswith("paroles de la chanson"):
            raw_lyr = "\n".join(lines[1:]).strip()
        if raw_lyr:
            return OnlineLyricsResult(
                source="Lyrics.ovh",
                artist=artist.strip(),
                track_name=title.strip(),
                album_name="",
                duration=0,
                synced_lyrics="",
                plain_lyrics=raw_lyr,
            )
    except Exception:
        pass
    return None


def fetch_chartlyrics(artist: str, title: str) -> Optional[OnlineLyricsResult]:
    if not artist.strip() or not title.strip():
        return None
    url = "http://api.chartlyrics.com/apiv1.asmx/SearchLyricDirect"
    params = {"artist": artist.strip(), "song": title.strip()}
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=(4, 6))
        if resp.status_code != 200 or not resp.text:
            return None
        root = ET.fromstring(resp.text)
        lyric_text = ""
        found_artist = artist.strip()
        found_song = title.strip()
        for elem in root.iter():
            tag_name = elem.tag.split("}")[-1]
            if tag_name == "Lyric" and elem.text:
                lyric_text = elem.text.strip()
            elif tag_name == "LyricArtist" and elem.text:
                found_artist = elem.text.strip()
            elif tag_name == "LyricSong" and elem.text:
                found_song = elem.text.strip()
        if lyric_text:
            return OnlineLyricsResult(
                source="ChartLyrics",
                artist=found_artist,
                track_name=found_song,
                album_name="",
                duration=0,
                synced_lyrics="",
                plain_lyrics=lyric_text,
            )
    except Exception:
        pass
    return None


def fetch_lyrics_with_fallbacks(
    artist: str,
    title: str,
    album: str = "",
    duration_sec: float = 0.0,
    progress: Optional[Progress] = None,
    sub_task_id: Optional[TaskID] = None,
    step_prefix: str = "Lyrics",
) -> Optional[OnlineLyricsResult]:
    short_t = _short(title, 22)

    if progress is not None and sub_task_id is not None:
        progress.update(sub_task_id, description=f"{step_prefix} [LRCLIB]: {short_t}")
    res = fetch_lrclib(artist=artist, title=title, album=album, duration_sec=duration_sec)
    if res and res.best_lyrics:
        return res

    if progress is not None and sub_task_id is not None:
        progress.update(sub_task_id, description=f"{step_prefix} [Lyrics.ovh]: {short_t}")
    res = fetch_lyrics_ovh(artist=artist, title=title)
    if res and res.best_lyrics:
        return res

    if progress is not None and sub_task_id is not None:
        progress.update(sub_task_id, description=f"{step_prefix} [ChartLyrics]: {short_t}")
    res = fetch_chartlyrics(artist=artist, title=title)
    if res and res.best_lyrics:
        return res

    return None


# ---------------------------------------------------------------------------
# UI Rendering Helpers
# ---------------------------------------------------------------------------

def render_track_table(group: AlbumGroup):
    has_any_dr = any(t.dr_score is not None for t in group.tracks)

    table = Table(
        box=box.SIMPLE_HEAVY,
        show_header=True,
        header_style="bold white",
        expand=True,
        padding=(0, 1),
    )
    table.add_column("#", style="dim", width=6, justify="right")
    table.add_column("File", ratio=3)
    table.add_column("Ext", width=5, justify="center")
    table.add_column("Track Title", ratio=2)
    table.add_column("Genre", width=14, style="yellow")
    table.add_column("Time", width=6, justify="right", style="bright_white")
    table.add_column("Bitrate", width=9, justify="right", style="cyan")
    table.add_column("Format", width=12, justify="right", style="magenta")
    if has_any_dr:
        table.add_column("DR", width=5, justify="center")
    table.add_column("Lyrics", width=6, justify="center")
    table.add_column("Art", width=4, justify="center")

    for idx, t in enumerate(group.tracks, start=1):
        ext_style = EXT_COLORS.get(t.ext, "white")
        num_label = (
            f"{t.disc_num}-{int(t.track_num):02d}"
            if (t.disc_num and t.track_num.isdigit())
            else (f"{int(t.track_num):02d}" if t.track_num.isdigit() else f"({idx:02d})")
        )
        rel_name = str(t.path.relative_to(group.folder)) if not group.is_loose_root else t.path.name
        file_text = Text(rel_name, style=ext_style)
        ext_badge = Text(t.ext.lstrip(".").upper(), style=ext_style)
        title_text = Text(t.title or "[missing title]", style="white" if t.title else "dim red")
        genre_text = Text(t.genre or "-", style="yellow" if t.genre else "dim")

        if t.has_lyrics:
            lyr_mark = Text("Sync", style="bold green") if t.lyrics_synced else Text("Plain", style="cyan")
        else:
            lyr_mark = Text("✗", style="red")

        art_mark = Text("✓", style="bold green") if t.has_embedded_art else Text("✗", style="red")

        row: List[Any] = [
            num_label,
            file_text,
            ext_badge,
            title_text,
            genre_text,
            format_duration_minutes(t.duration_sec),
            format_bitrate(t.bitrate_bps),
            format_audio_spec(t.bit_depth, t.sample_rate),
        ]
        if has_any_dr:
            if t.dr_score is not None:
                dr_style = "bold green" if t.dr_score >= 11 else ("yellow" if t.dr_score >= 8 else "bold red")
                row.append(Text(f"DR{t.dr_score}", style=dr_style))
            else:
                row.append(Text("-", style="dim"))
        row.extend([lyr_mark, art_mark])
        table.add_row(*row)

    console.print(table)


def render_main_screen(base_dir: Path, groups: List[AlbumGroup], show_all_files: bool, sort_label: str):
    console.clear()
    discogs_status = (
        ("Discogs: Active", "bold green")
        if get_discogs_token()
        else ("Discogs: No Token (press [D])", "dim yellow")
    )
    header = Panel(
        Text.assemble(
            ("Working Directory: ", "bold white"),
            (str(base_dir), "bold bright_yellow"),
            (f"  |  Albums: {len(groups)}  |  Sort: ", "dim white"),
            (sort_label, "bold cyan"),
            ("  |  ", "dim white"),
            discogs_status,
        ),
        border_style="bright_blue",
        box=box.ROUNDED,
    )
    console.print(header)

    if not groups:
        console.print("\n[yellow]No supported audio files found under the current directory.[/yellow]\n")
        return

    for idx, grp in enumerate(groups, start=1):
        art_text, art_style = grp.art_summary()
        total_min = format_duration_minutes(grp.total_duration_sec)
        folder_label = "./ (current dir)" if grp.is_loose_root else f"./{grp.folder.name}/"
        conflicts = detect_group_conflicts(grp)

        line1 = Text.assemble(
            (f"[{idx}] ", "bold bright_white"),
            (grp.display_album, "bold bright_cyan"),
            ("  —  ", "dim"),
            (grp.display_artist, "bold bright_green"),
            (f"  ({len(grp.tracks)} tracks, {total_min} min)", "bright_white"),
            (f"  [{folder_label}]", "dim"),
        )
        line2 = Text.assemble(
            ("     Metadata: ", "bold white"),
            (grp.metadata_summary(), "white"),
        )
        line3 = Text.assemble(
            ("     Album Art: ", "bold white"),
            (art_text, art_style),
            ("   |   Options: ", "dim"),
            (f"[{idx}] Manage / Tags, Genre, Art, Lyrics, FLAC/RG/DR", "bright_yellow"),
        )

        console.print(line1)
        console.print(line2)
        console.print(line3)

        if conflicts:
            console.print(
                Text.assemble(
                    ("     ⚠ Conflict: ", "bold red"),
                    (f"{len(conflicts)} duplicate/mixed-format warning(s) — open [{idx}] to inspect", "yellow"),
                )
            )

        if show_all_files:
            render_track_table(grp)
        console.print("[dim]" + "─" * min(console.width, 100) + "[/dim]")


# ---------------------------------------------------------------------------
# Sort Selection Menu
# ---------------------------------------------------------------------------

def action_select_sort(current_sort_key: str) -> Tuple[str, str]:
    console.print("\n[bold cyan]--- Sort Albums / Collections ---[/bold cyan]")
    for num, (s_key, s_label) in SORT_OPTIONS.items():
        marker = " [bold green](Active)[/bold green]" if s_key == current_sort_key else ""
        console.print(f"  [bold bright_yellow][{num}][/bold bright_yellow] {s_label}{marker}")
    console.print("  [bold bright_yellow][0][/bold bright_yellow] Cancel")

    choice = Prompt.ask("Select sort order", choices=["0"] + list(SORT_OPTIONS.keys()), default="0").strip()
    if choice in SORT_OPTIONS:
        return SORT_OPTIONS[choice]
    for s_key, s_label in SORT_OPTIONS.values():
        if s_key == current_sort_key:
            return (s_key, s_label)
    return SORT_OPTIONS["1"]


# ---------------------------------------------------------------------------
# Artwork, Metadata, Genre, Track, FLAC, ReplayGain, DR & Lyrics Actions
# ---------------------------------------------------------------------------

def apply_artwork_to_group(
    group: AlbumGroup,
    img_bytes: bytes,
    base_dir: Path,
    save_undo: bool = True,
    progress: Optional[Progress] = None,
    sub_task_id: Optional[TaskID] = None,
):
    if not is_within_base(group.folder, base_dir):
        console.print("[bold red]Safety block: target folder is outside current directory.[/bold red]")
        return

    if save_undo:
        save_undo_snapshot(
            base_dir,
            description=f"Update Cover Art on '{group.display_album}'",
            tracks=group.tracks,
            include_art_bytes=True,
            cover_folder=group.folder,
        )

    mime, w, h = get_image_info(img_bytes)
    ext = ".png" if mime == "image/png" else ".jpg"
    cover_path = group.folder / f"cover{ext}"

    for old_name in ("cover.jpg", "cover.jpeg", "cover.png"):
        old_p = group.folder / old_name
        if old_p.exists() and old_p != cover_path:
            try:
                old_p.unlink()
            except OSError:
                pass

    cover_path.write_bytes(img_bytes)

    def _embed_one(tr: TrackInfo) -> bool:
        existing = extract_embedded_art_bytes(tr.path)
        if existing == img_bytes:
            return True
        return write_track_metadata(tr.path, {}, cover_bytes=img_bytes)

    ok_count = 0
    if progress is not None and sub_task_id is not None:
        progress.reset(sub_task_id, total=len(group.tracks), description=f"Embedding {cover_path.name}...")
        for tr in group.tracks:
            progress.update(sub_task_id, description=f"Embed {cover_path.name}: {_short(tr.path.name, 26)}")
            if _embed_one(tr):
                ok_count += 1
            progress.advance(sub_task_id)
    else:
        with make_progress(transient=True) as local_prog:
            task = local_prog.add_task(f"Embedding {cover_path.name}...", total=len(group.tracks))
            for tr in group.tracks:
                local_prog.update(task, description=f"Embed {cover_path.name}: {_short(tr.path.name, 26)}")
                if _embed_one(tr):
                    ok_count += 1
                local_prog.advance(task)

    dim_info = f" ({w}x{h})" if w and h else ""
    console.print(
        f"[bold green]✓ Saved {cover_path.name}{dim_info} and embedded artwork into {ok_count}/{len(group.tracks)} files.[/bold green]"
    )


def batch_download_lyrics_for_group(
    group: AlbumGroup,
    base_dir: Path,
    overwrite_existing: bool = False,
    save_undo: bool = True,
    progress: Optional[Progress] = None,
    sub_task_id: Optional[TaskID] = None,
):
    targets = group.tracks if overwrite_existing else [t for t in group.tracks if not t.has_lyrics]
    if not targets:
        if progress is None:
            console.print("[green]All tracks already have lyrics.[/green]")
        return

    if save_undo:
        save_undo_snapshot(
            base_dir,
            description=f"Download Lyrics on '{group.display_album}'",
            tracks=targets,
        )

    own_progress = progress is None
    if own_progress:
        progress = make_progress(transient=True)
        progress.start()
        sub_task_id = progress.add_task("Fetching lyrics...", total=len(targets))
    elif sub_task_id is not None:
        progress.reset(sub_task_id, total=len(targets), description="Fetching lyrics...")

    saved_count = 0
    try:
        for idx, tr in enumerate(targets, start=1):
            artist = (tr.artist or tr.album_artist or group.display_artist).strip()
            title = (tr.title or tr.path.stem).strip()
            album = (tr.album or group.display_album).strip()

            if artist == "Unknown Artist":
                artist = ""

            prefix = f"Lyrics ({idx}/{len(targets)})"
            res = fetch_lyrics_with_fallbacks(
                artist=artist,
                title=title,
                album=album,
                duration_sec=tr.duration_sec,
                progress=progress,
                sub_task_id=sub_task_id,
                step_prefix=prefix,
            )
            time.sleep(0.15)

            if res and res.best_lyrics:
                if progress is not None and sub_task_id is not None:
                    progress.update(sub_task_id, description=f"{prefix} [Writing .lrc]: {_short(tr.path.name, 20)}")
                if write_track_metadata(tr.path, {}, lyrics_text=res.best_lyrics, save_lrc_sidecar=True):
                    kind = "Synced LRC" if res.is_synced else "Plain"
                    console.print(
                        f"  [green]✓[/green] {tr.path.name}  ([cyan]{kind}[/cyan] via [bold]{res.source}[/bold])"
                    )
                    saved_count += 1
            else:
                console.print(f"  [yellow]✗[/yellow] {tr.path.name}  [dim](not found in any lyrics database)[/dim]")

            if progress is not None and sub_task_id is not None:
                progress.advance(sub_task_id)
    finally:
        if own_progress and progress is not None:
            progress.stop()

    console.print(f"[bold green]✓ Downloaded & embedded lyrics for {saved_count}/{len(targets)} tracks.[/bold green]")


def action_manage_lyrics(group: AlbumGroup, base_dir: Path):
    console.print("\n[bold cyan]--- Manage & Download Lyrics (LRCLIB + Lyrics.ovh + ChartLyrics) ---[/bold cyan]")
    missing_count = sum(1 for t in group.tracks if not t.has_lyrics)
    console.print(f"  Status: {len(group.tracks) - missing_count}/{len(group.tracks)} tracks have lyrics.")
    console.print("  [1] Download missing lyrics automatically (LRCLIB -> Lyrics.ovh -> ChartLyrics)")
    console.print("  [2] Re-download / overwrite lyrics for ALL tracks")
    console.print("  [3] Manual search across online databases for a specific track")
    console.print("  [4] Import lyrics from a local .lrc or .txt file for a track")
    console.print("  [5] View existing lyrics for a track")
    console.print("  [0] Cancel")

    mode = Prompt.ask("Choose option", choices=["0", "1", "2", "3", "4", "5"], default="1")
    if mode == "0":
        return

    if mode == "1":
        batch_download_lyrics_for_group(group, base_dir, overwrite_existing=False, save_undo=True)
        return

    if mode == "2":
        batch_download_lyrics_for_group(group, base_dir, overwrite_existing=True, save_undo=True)
        return

    raw_idx = Prompt.ask(f"Enter track number (1-{len(group.tracks)})").strip()
    if not raw_idx.isdigit() or not (1 <= int(raw_idx) <= len(group.tracks)):
        console.print("[red]Invalid track number.[/red]")
        return
    tr = group.tracks[int(raw_idx) - 1]

    if mode == "5":
        if not tr.has_lyrics:
            console.print(f"[yellow]No lyrics embedded or saved for {tr.path.name}.[/yellow]")
            return
        kind = "Synced LRC" if tr.lyrics_synced else "Plain"
        console.print(
            Panel(
                tr.lyrics_text,
                title=f"[bold cyan]{tr.title or tr.path.name}[/bold cyan] ({kind})",
                border_style="green",
            )
        )
        return

    if mode == "4":
        src = Prompt.ask("Enter path to local .lrc or .txt file").strip()
        if not src:
            return
        p = Path(src).expanduser()
        if not p.is_absolute():
            p = (base_dir / p).resolve()
        if not p.is_file():
            console.print("[bold red]File not found.[/bold red]")
            return
        text = p.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            console.print("[yellow]File is empty.[/yellow]")
            return
        save_undo_snapshot(base_dir, description=f"Import Lyrics on '{tr.path.name}'", tracks=[tr])
        if write_track_metadata(tr.path, {}, lyrics_text=text, save_lrc_sidecar=True):
            console.print(f"[bold green]✓ Imported lyrics into {tr.path.name}.[/bold green]")
        return

    default_artist = (tr.artist or group.display_artist).replace("Unknown Artist", "").strip()
    default_title = (tr.title or tr.path.stem).strip()
    artist_q = Prompt.ask("Artist name", default=default_artist).strip()
    title_q = Prompt.ask("Track title", default=default_title).strip()
    if not artist_q and not title_q:
        return

    with console.status("[cyan]Querying LRCLIB for lyrics...[/cyan]") as status:
        candidates: List[OnlineLyricsResult] = [
            c for c in search_lrclib_candidates(artist=artist_q, title=title_q) if c.best_lyrics
        ]
        if not candidates and artist_q and title_q:
            candidates = [
                c for c in search_lrclib_candidates(query=f"{artist_q} {title_q}") if c.best_lyrics
            ]
        status.update("[cyan]Querying Lyrics.ovh for lyrics...[/cyan]")
        ovh_res = fetch_lyrics_ovh(artist=artist_q, title=title_q)
        if ovh_res and ovh_res.best_lyrics:
            candidates.append(ovh_res)
        status.update("[cyan]Querying ChartLyrics for lyrics...[/cyan]")
        cl_res = fetch_chartlyrics(artist=artist_q, title=title_q)
        if cl_res and cl_res.best_lyrics:
            candidates.append(cl_res)

    if not candidates:
        console.print("[yellow]No lyrics found across LRCLIB, Lyrics.ovh, or ChartLyrics.[/yellow]")
        return

    table = Table(box=box.SIMPLE_HEAVY, header_style="bold white")
    table.add_column("#", width=4, justify="right")
    table.add_column("Source", width=12)
    table.add_column("Artist", ratio=2, style="bold bright_green")
    table.add_column("Track", ratio=2, style="bold bright_cyan")
    table.add_column("Album", ratio=2)
    table.add_column("Duration", width=9, justify="right")
    table.add_column("Type", width=8, justify="center")

    for i, c in enumerate(candidates[:12], start=1):
        t_badge = "[green]Synced[/green]" if c.is_synced else "[cyan]Plain[/cyan]"
        table.add_row(
            str(i),
            c.source,
            c.artist,
            c.track_name,
            c.album_name or "-",
            format_duration_minutes(c.duration),
            t_badge,
        )

    console.print(table)
    sel = Prompt.ask("Select lyrics result (or 0 to cancel)", default="1").strip()
    if not sel.isdigit() or not (1 <= int(sel) <= min(len(candidates), 12)):
        return

    chosen = candidates[int(sel) - 1]
    save_undo_snapshot(base_dir, description=f"Save Lyrics on '{tr.path.name}'", tracks=[tr])
    if write_track_metadata(tr.path, {}, lyrics_text=chosen.best_lyrics, save_lrc_sidecar=True):
        console.print(f"[bold green]✓ Saved lyrics from {chosen.source} to {tr.path.name}.[/bold green]")


def select_online_release_interactive(default_query: str) -> Optional[OnlineRelease]:
    query = Prompt.ask("Search query (Artist - Album)", default=default_query).strip()
    if not query:
        return None

    results = search_all_databases(query)
    if not results:
        console.print("[yellow]No matching releases found on MusicBrainz, iTunes, or Discogs.[/yellow]")
        return None

    table = Table(box=box.SIMPLE_HEAVY, header_style="bold white")
    table.add_column("#", width=4, justify="right")
    table.add_column("Source", width=12)
    table.add_column("Artist", ratio=2, style="bold bright_green")
    table.add_column("Album Title", ratio=2, style="bold bright_cyan")
    table.add_column("Year", width=6)
    table.add_column("Genre", width=16, style="yellow")
    table.add_column("Tracks", width=6, justify="right")
    table.add_column("Art", width=5, justify="center")

    source_styles = {"MusicBrainz": "cyan", "iTunes": "magenta", "Discogs": "bold yellow"}
    for i, r in enumerate(results, start=1):
        src_style = source_styles.get(r.source, "white")
        art_flag = "[green]Yes[/green]" if r.art_url else "[dim]No[/dim]"
        table.add_row(
            str(i),
            Text(r.source, style=src_style),
            r.artist,
            r.album,
            r.year or "-",
            r.genre or "-",
            str(r.track_count or "-"),
            art_flag,
        )

    console.print(table)
    choice = Prompt.ask("Select release number (or 0 to cancel)", default="0").strip()
    if not choice.isdigit():
        return None
    idx = int(choice)
    if idx < 1 or idx > len(results):
        return None

    chosen = results[idx - 1]
    with console.status(f"[cyan]Fetching tracklist, genres & art URL from {chosen.source} ({chosen.album})...[/cyan]"):
        chosen = fetch_release_details(chosen)
    return chosen


def action_edit_genre(group: AlbumGroup, base_dir: Path):
    console.print("\n[bold cyan]--- Edit / Fetch Genre Metadata ---[/bold cyan]")
    console.print(f"  Current Genre: [yellow]{group.display_genre or 'Missing'}[/yellow]")
    console.print("  [1] Enter Genre manually (or pick from quick presets)")
    console.print("  [2] Fetch Genre from MusicBrainz / iTunes / Discogs online search")
    console.print("  [3] Clear Genre tag from all tracks")
    console.print("  [0] Cancel")

    mode = Prompt.ask("Choose option", choices=["0", "1", "2", "3"], default="1")
    if mode == "0":
        return

    if mode == "3":
        if Confirm.ask("Remove Genre tag from all tracks in this album?", default=False):
            save_undo_snapshot(base_dir, description=f"Clear Genre on '{group.display_album}'", tracks=group.tracks)
            count = sum(1 for tr in group.tracks if write_track_metadata(tr.path, {"genre": ""}))
            console.print(f"[bold green]✓ Cleared Genre on {count}/{len(group.tracks)} tracks.[/bold green]")
        return

    chosen_genre = ""
    if mode == "1":
        preset_line = "  Presets: " + ", ".join(f"[{i}] {g}" for i, g in enumerate(COMMON_GENRES, start=1))
        console.print(f"[dim]{preset_line}[/dim]")
        raw = Prompt.ask(
            "Type Genre name (or preset number 1-12)",
            default=group.display_genre or "",
        ).strip()
        if not raw:
            return
        if raw.isdigit() and 1 <= int(raw) <= len(COMMON_GENRES):
            chosen_genre = COMMON_GENRES[int(raw) - 1]
        else:
            chosen_genre = raw
    else:
        default_q = f"{group.display_artist if group.display_artist != 'Unknown Artist' else ''} {group.display_album}".strip()
        rel = select_online_release_interactive(default_q)
        if not rel:
            return
        if not rel.genre:
            console.print("[yellow]Selected release had no genre tag in the online database.[/yellow]")
            return
        chosen_genre = rel.genre
        console.print(f"Found Genre: [bold yellow]{chosen_genre}[/bold yellow]")

    only_missing = False
    if any(t.genre.strip() for t in group.tracks) and any(not t.genre.strip() for t in group.tracks):
        only_missing = Confirm.ask("Fill ONLY tracks missing a genre (keep existing track genres)?", default=False)

    save_undo_snapshot(base_dir, description=f"Set Genre '{chosen_genre}' on '{group.display_album}'", tracks=group.tracks)
    count = 0
    with make_progress(transient=True) as progress:
        task = progress.add_task(f"Writing genre '{chosen_genre}'...", total=len(group.tracks))
        for tr in group.tracks:
            progress.update(task, description=f"Genre '{chosen_genre}': {_short(tr.path.name, 26)}")
            if not (only_missing and tr.genre.strip()):
                if write_track_metadata(tr.path, {"genre": chosen_genre}):
                    count += 1
            progress.advance(task)

    console.print(f"[bold green]✓ Applied Genre '{chosen_genre}' to {count}/{len(group.tracks)} tracks.[/bold green]")


def action_edit_single_track(group: AlbumGroup, base_dir: Path):
    console.print("\n[bold cyan]--- Edit Individual Track Tags ---[/bold cyan]")
    raw_idx = Prompt.ask(f"Enter track number (1-{len(group.tracks)})").strip()
    if not raw_idx.isdigit() or not (1 <= int(raw_idx) <= len(group.tracks)):
        console.print("[red]Invalid track number.[/red]")
        return

    tr = group.tracks[int(raw_idx) - 1]
    console.print(f"Editing: [bold bright_cyan]{tr.path.name}[/bold bright_cyan]  [dim](type '-' to clear a field)[/dim]")

    def _ask_field(label: str, current: str) -> Optional[str]:
        val = Prompt.ask(label, default=current).strip()
        if val == "-":
            return ""
        if val == current:
            return None
        return val

    updates: Dict[str, Optional[str]] = {}
    u_title = _ask_field("Title", tr.title)
    if u_title is not None:
        updates["title"] = u_title
    u_artist = _ask_field("Artist", tr.artist)
    if u_artist is not None:
        updates["artist"] = u_artist
    u_alb_artist = _ask_field("Album Artist", tr.album_artist)
    if u_alb_artist is not None:
        updates["album_artist"] = u_alb_artist
    u_track = _ask_field("Track #", tr.track_num)
    if u_track is not None:
        updates["track_num"] = u_track
    u_disc = _ask_field("Disc #", tr.disc_num)
    if u_disc is not None:
        updates["disc_num"] = u_disc
    u_year = _ask_field("Year", tr.date)
    if u_year is not None:
        updates["date"] = u_year
    u_genre = _ask_field("Genre", tr.genre)
    if u_genre is not None:
        updates["genre"] = u_genre

    if not updates:
        console.print("[dim]No changes made.[/dim]")
        return

    save_undo_snapshot(base_dir, description=f"Edit Track Tags on '{tr.path.name}'", tracks=[tr])
    if write_track_metadata(tr.path, updates):
        console.print(f"[bold green]✓ Updated tags on {tr.path.name}.[/bold green]")
    else:
        console.print(f"[bold red]Failed to update {tr.path.name}.[/bold red]")


def action_verify_flac_integrity(group: AlbumGroup):
    console.print("\n[bold cyan]--- FLAC Stream & MD5 Integrity Check (flac -t) ---[/bold cyan]")
    flac_tracks = [t for t in group.tracks if t.ext == ".flac"]
    if not flac_tracks:
        console.print("[yellow]No .flac files in this album to verify.[/yellow]")
        return

    flac_bin = shutil.which("flac")
    if not flac_bin:
        console.print("[bold red]The 'flac' CLI tool is not installed on this system.[/bold red]")
        console.print("Install it with: [bold bright_yellow]sudo apt update && sudo apt install -y flac[/bold bright_yellow]")
        return

    table = Table(box=box.SIMPLE_HEAVY, header_style="bold white")
    table.add_column("#", width=5, justify="right")
    table.add_column("File", ratio=3)
    table.add_column("Internal MD5", width=16, justify="center")
    table.add_column("Stream Status", ratio=2)

    passed = 0
    failed = 0
    with make_progress(transient=True) as progress:
        task = progress.add_task("Verifying FLAC streams...", total=len(flac_tracks))
        for idx, tr in enumerate(flac_tracks, start=1):
            progress.update(task, description=f"flac -t: {_short(tr.path.name, 34)}")
            try:
                f_obj = FLAC(str(tr.path))
                md5_val = getattr(f_obj.info, "md5_signature", 0)
                md5_state = "[green]Present[/green]" if md5_val else "[yellow]Unset (0)[/yellow]"
            except Exception:
                md5_state = "[red]Header Err[/red]"

            res = subprocess.run([flac_bin, "-t", "--silent", str(tr.path)], capture_output=True, text=True)

            if res.returncode == 0:
                status_cell = "[bold green]PASS (Bit-Perfect)[/bold green]"
                passed += 1
            else:
                err_msg = (res.stderr or "Corrupt FLAC frame / MD5 mismatch").strip().splitlines()[-1]
                status_cell = f"[bold red]FAIL: {err_msg}[/bold red]"
                failed += 1

            table.add_row(str(idx), tr.path.name, md5_state, status_cell)
            progress.advance(task)

    console.print(table)
    if failed == 0:
        console.print(f"[bold green]✓ All {passed}/{len(flac_tracks)} FLAC files verified with zero errors.[/bold green]")
    else:
        console.print(f"[bold red]⚠ {failed} of {len(flac_tracks)} FLAC files failed verification![/bold red]")


def action_apply_replaygain(group: AlbumGroup, base_dir: Path, save_undo: bool = True):
    console.print(f"\n[bold cyan]--- Apply ReplayGain Tags: {group.display_album} ---[/bold cyan]")
    rsgain_bin = shutil.which("rsgain")
    metaflac_bin = shutil.which("metaflac")
    all_flac = all(t.ext == ".flac" for t in group.tracks)

    if not rsgain_bin and not (all_flac and metaflac_bin):
        console.print("[bold red]Neither 'rsgain' nor 'metaflac' is installed on this server.[/bold red]")
        console.print("Install rsgain (recommended for FLAC/MP3/M4A/Opus): [bold bright_yellow]sudo apt update && sudo apt install -y rsgain[/bold bright_yellow]")
        return

    if save_undo:
        save_undo_snapshot(base_dir, description=f"Apply ReplayGain Tags on '{group.display_album}'", tracks=group.tracks)
    paths = [str(t.path) for t in group.tracks]

    if rsgain_bin:
        with console.status(f"[cyan]Calculating EBU R128 Album & Track ReplayGain via rsgain ({len(paths)} tracks)...[/cyan]"):
            proc = subprocess.run([rsgain_bin, "custom", "-s", "i", *paths], capture_output=True, text=True)
        if proc.returncode == 0:
            console.print(f"[bold green]✓ Applied ReplayGain album & track tags to {len(paths)} files via rsgain.[/bold green]")
        else:
            err = (proc.stderr or proc.stdout or "Unknown error").strip()
            console.print(f"[bold red]rsgain error:[/bold red] {err}")
    elif metaflac_bin and all_flac:
        with console.status(f"[cyan]Calculating ReplayGain via metaflac ({len(paths)} FLAC tracks)...[/cyan]"):
            proc = subprocess.run([metaflac_bin, "--add-replay-gain", *paths], capture_output=True, text=True)
        if proc.returncode == 0:
            console.print(f"[bold green]✓ Applied ReplayGain tags to {len(paths)} FLAC files via metaflac.[/bold green]")
        else:
            err = (proc.stderr or "Unknown error").strip()
            console.print(f"[bold red]metaflac error:[/bold red] {err}")


def action_analyze_dynamic_range(group: AlbumGroup):
    console.print(f"\n[bold cyan]--- Analyze Dynamic Range (DR): {group.display_album} ---[/bold cyan]")
    if not shutil.which("ffmpeg") and not shutil.which("flac"):
        console.print("[bold red]Install 'ffmpeg' or 'flac' to decode audio for DR analysis:[/bold red]")
        console.print("  [bold bright_yellow]sudo apt update && sudo apt install -y ffmpeg[/bold bright_yellow]")
        return

    scores: List[int] = []
    with make_progress(transient=True) as progress:
        task = progress.add_task("Analyzing Dynamic Range...", total=len(group.tracks))
        for tr in group.tracks:
            progress.update(task, description=f"Decoding PCM for DR: {_short(tr.path.name, 26)}")
            dr = compute_track_dynamic_range(tr.path, tr.sample_rate)
            if dr is not None:
                DR_CACHE[str(tr.path.resolve())] = dr
                scores.append(dr)
                color = "green" if dr >= 11 else ("yellow" if dr >= 8 else "red")
                console.print(f"  [{color}]DR{dr:<2}[/{color}]  {tr.path.name}")
            else:
                console.print(f"  [dim]N/A [/dim]  {tr.path.name}")
            progress.advance(task)

    if scores:
        avg_dr = int(round(sum(scores) / len(scores)))
        console.print(f"\n[bold green]✓ Album Average Dynamic Range: DR{avg_dr}[/bold green] [dim](cached in table view)[/dim]")


def run_auto_complete_for_group(
    group: AlbumGroup,
    base_dir: Path,
    interactive: bool = True,
    progress: Optional[Progress] = None,
    sub_task_id: Optional[TaskID] = None,
) -> str:
    """
    Core auto-complete routine used by single-album [1], batch [B], and checklist [C].
    When interactive=True, never runs a competing Live progress bar across Prompt.ask().
    Returns 'applied' or 'skipped'.
    """
    default_q = f"{group.display_artist if group.display_artist != 'Unknown Artist' else ''} {group.display_album}".strip()

    if progress is not None and sub_task_id is not None:
        progress.reset(sub_task_id, total=4, description=f"Searching databases: {_short(group.folder.name, 24)}")
        results = search_all_databases(default_q, progress=progress, sub_task_id=sub_task_id)
        progress.advance(sub_task_id)
    else:
        results = search_all_databases(default_q)

    chosen: Optional[OnlineRelease] = None
    if results:
        exact_track_matches = [r for r in results if r.track_count == len(group.tracks)]
        candidate = exact_track_matches[0] if exact_track_matches else results[0]
        if progress is not None and sub_task_id is not None:
            progress.update(sub_task_id, description=f"Fetching {candidate.source}: {_short(candidate.album, 24)}")
            chosen = fetch_release_details(candidate)
            progress.advance(sub_task_id)
        else:
            with console.status(f"[cyan]Fetching release details from {candidate.source} ({candidate.album})...[/cyan]"):
                chosen = fetch_release_details(candidate)

        console.print(
            f"Best match for [bold]{group.folder.name}[/bold]: [bold green]{chosen.artist}[/bold green] — "
            f"[bold cyan]{chosen.album}[/bold cyan] ({chosen.year or 'N/A'}"
            f"{f', {chosen.genre}' if chosen.genre else ''}) via {chosen.source}"
        )
        if interactive:
            ans = Prompt.ask(
                "Apply this match? [y] Yes  [n] Search/select another  [s] Skip this album",
                choices=["y", "n", "s"],
                default="y",
            ).strip().lower()
            if ans == "s":
                console.print(f"[yellow]⏭ Skipped '{group.folder.name}'.[/yellow]")
                return "skipped"
            if ans == "n":
                chosen = select_online_release_interactive(default_q)
                if chosen is None:
                    if not Confirm.ask("No release selected. Still search & download missing lyrics for this album?", default=False):
                        console.print(f"[yellow]⏭ Skipped '{group.folder.name}'.[/yellow]")
                        return "skipped"
    else:
        console.print(f"[yellow]No automatic release match found for '{group.folder.name}'.[/yellow]")
        if interactive:
            ans = Prompt.ask(
                "No match found: [n] Search manually  [s] Skip this album",
                choices=["n", "s"],
                default="n",
            ).strip().lower()
            if ans == "s":
                console.print(f"[yellow]⏭ Skipped '{group.folder.name}'.[/yellow]")
                return "skipped"
            chosen = select_online_release_interactive(default_q)
            if chosen is None:
                if not Confirm.ask("No release selected. Still search & download missing lyrics for this album?", default=False):
                    console.print(f"[yellow]⏭ Skipped '{group.folder.name}'.[/yellow]")
                    return "skipped"

    own_progress = progress is None
    if own_progress:
        progress = make_progress(transient=True)
        progress.start()
        sub_task_id = progress.add_task("Applying metadata...", total=len(group.tracks))

    try:
        if chosen:
            if progress is not None and sub_task_id is not None:
                progress.reset(sub_task_id, total=len(group.tracks), description="Writing missing tags...")

            updated_files = 0
            for idx, tr in enumerate(group.tracks, start=1):
                if progress is not None and sub_task_id is not None:
                    progress.update(sub_task_id, description=f"Tagging ({idx}/{len(group.tracks)}): {_short(tr.path.name, 24)}")

                rel_tr = chosen.tracks[idx - 1] if idx <= len(chosen.tracks) else {}
                updates: Dict[str, Optional[str]] = {}

                if not tr.artist.strip() and chosen.artist:
                    updates["artist"] = chosen.artist
                if not tr.album_artist.strip() and chosen.artist:
                    updates["album_artist"] = chosen.artist
                if not tr.album.strip() and chosen.album:
                    updates["album"] = chosen.album
                if not tr.date.strip() and chosen.year:
                    updates["date"] = chosen.year
                if not tr.genre.strip() and chosen.genre:
                    updates["genre"] = chosen.genre
                if not tr.title.strip() and rel_tr.get("title"):
                    updates["title"] = rel_tr["title"]
                if not tr.track_num.strip():
                    updates["track_num"] = rel_tr.get("track") or str(idx)
                    updates["total_tracks"] = rel_tr.get("total_tracks") or str(len(group.tracks))
                if not tr.disc_num.strip() and rel_tr.get("disc"):
                    updates["disc_num"] = rel_tr["disc"]
                    updates["total_discs"] = rel_tr.get("total_discs") or "1"

                if updates:
                    if write_track_metadata(tr.path, updates):
                        updated_files += 1

                if progress is not None and sub_task_id is not None:
                    progress.advance(sub_task_id)

            console.print(f"[green]✓ Filled missing tags on {updated_files}/{len(group.tracks)} tracks.[/green]")

            needs_art = (not group.cover_file) or any(not t.has_embedded_art for t in group.tracks)
            if needs_art and chosen.art_url:
                if progress is not None and sub_task_id is not None:
                    progress.update(sub_task_id, description=f"Downloading cover art ({chosen.source})...")
                img = download_artwork(chosen.art_url)
                if img:
                    apply_artwork_to_group(
                        group,
                        img,
                        base_dir,
                        save_undo=False,
                        progress=progress,
                        sub_task_id=sub_task_id,
                    )
                else:
                    console.print("[yellow]Could not download artwork from this release.[/yellow]")

        if progress is not None and sub_task_id is not None:
            progress.update(sub_task_id, description=f"Refreshing track metadata: {_short(group.folder.name, 22)}")
        current = rescan_single_group(group, base_dir) or group

        if any(not t.has_lyrics for t in current.tracks):
            batch_download_lyrics_for_group(
                current,
                base_dir,
                overwrite_existing=False,
                save_undo=False,
                progress=progress,
                sub_task_id=sub_task_id,
            )
    finally:
        if own_progress and progress is not None:
            progress.stop()

    return "applied"


def action_auto_complete_missing(group: AlbumGroup, base_dir: Path):
    console.print("\n[bold cyan]--- Auto-Complete Missing Metadata, Genre, Album Art & Lyrics ---[/bold cyan]")
    save_undo_snapshot(
        base_dir,
        description=f"Auto-Complete Missing on '{group.display_album}'",
        tracks=group.tracks,
        include_art_bytes=True,
        cover_folder=group.folder,
    )
    run_auto_complete_for_group(group, base_dir, interactive=True)


def _execute_batch_auto_complete(base_dir: Path, target_groups: List[AlbumGroup]):
    if not target_groups:
        console.print("[yellow]No albums selected.[/yellow]")
        return

    console.print(f"\nQueued [bold bright_green]{len(target_groups)}[/bold bright_green] album(s) for batch auto-complete:")
    for i, g in enumerate(target_groups, start=1):
        console.print(f"  {i}. [bold bright_cyan]{g.display_album}[/bold bright_cyan] — {g.display_artist} ({len(g.tracks)} tracks)")

    console.print("\nChoose batch mode:")
    console.print("  [1] Unattended Automatic (apply top match per album, fill ONLY missing fields)")
    console.print("  [2] Interactive Confirmation (confirm [y], search manually [n], or skip [s] each album)")
    console.print("  [0] Cancel")
    mode = Prompt.ask("Select mode", choices=["0", "1", "2"], default="2")
    if mode == "0":
        return

    all_tracks = [t for g in target_groups for t in g.tracks]
    save_undo_snapshot(
        base_dir,
        description=f"Batch Auto-Complete ({len(target_groups)} albums)",
        tracks=all_tracks,
        include_art_bytes=True,
        cover_folders=[g.folder for g in target_groups],
    )

    interactive = mode == "2"
    applied_count = 0
    skipped_count = 0

    if interactive:
        # Interactive mode: avoid persistent Live progress bars so Prompt.ask() is never overwritten
        for idx, g in enumerate(target_groups, start=1):
            console.print(f"\n[bold white]=== [{idx}/{len(target_groups)}] {g.folder.name} ===[/bold white]")
            outcome = run_auto_complete_for_group(
                g,
                base_dir,
                interactive=True,
                progress=None,
                sub_task_id=None,
            )
            if outcome == "skipped":
                skipped_count += 1
            else:
                applied_count += 1
            time.sleep(0.15)
    else:
        # Unattended mode: continuous transient Progress bar with zero stop()/start() interruptions
        with make_progress(transient=True) as progress:
            album_task = progress.add_task("Batch Albums", total=len(target_groups))
            sub_task = progress.add_task("Initializing...", total=4)

            for idx, g in enumerate(target_groups, start=1):
                progress.update(
                    album_task,
                    description=f"Album ({idx}/{len(target_groups)}): {_short(g.folder.name, 26)}",
                )
                console.print(f"\n[bold white]=== [{idx}/{len(target_groups)}] {g.folder.name} ===[/bold white]")
                outcome = run_auto_complete_for_group(
                    g,
                    base_dir,
                    interactive=False,
                    progress=progress,
                    sub_task_id=sub_task,
                )
                if outcome == "skipped":
                    skipped_count += 1
                else:
                    applied_count += 1
                progress.advance(album_task)
                time.sleep(0.15)

    console.print(
        f"\n[bold green]✓ Batch complete: processed {applied_count} album(s), skipped {skipped_count} album(s).[/bold green]"
    )


def action_batch_auto_complete_all(base_dir: Path, groups: List[AlbumGroup]):
    console.print("\n[bold cyan]--- Batch Auto-Complete Across Incomplete Albums ---[/bold cyan]")
    if not groups:
        console.print("[yellow]No albums found in current directory.[/yellow]")
        return

    incomplete: List[AlbumGroup] = []
    for g in groups:
        missing_tags = any(
            not (t.artist or t.album_artist).strip()
            or not t.album.strip()
            or not t.title.strip()
            or not t.track_num.strip()
            or not t.date.strip()
            or not t.genre.strip()
            for t in g.tracks
        )
        missing_art = (not g.cover_file) or any(not t.has_embedded_art for t in g.tracks)
        missing_lyr = any(not t.has_lyrics for t in g.tracks)
        if missing_tags or missing_art or missing_lyr:
            incomplete.append(g)

    if not incomplete:
        console.print("[bold green]✓ Every album in this directory already has complete tags, cover art, and lyrics![/bold green]")
        return

    selected = select_albums_checklist(
        incomplete,
        title=f"Batch Auto-Complete Checklist ({len(incomplete)} Incomplete Albums)",
        default_checked=True,
        subtitle="Uncheck any album you want to exclude, then press Enter to start.",
    )
    if not selected:
        console.print("[yellow]Batch cancelled.[/yellow]")
        return

    _execute_batch_auto_complete(base_dir, selected)


def action_checklist_batch_edit(base_dir: Path, groups: List[AlbumGroup]):
    if not groups:
        console.print("[yellow]No albums found in current directory.[/yellow]")
        return

    selected = select_albums_checklist(
        groups,
        title="Check Albums to Edit",
        default_checked=False,
        subtitle="Use ↑/↓ to navigate, Space to check [✓] albums you want to edit, then Enter.",
    )
    if not selected:
        console.print("[yellow]Selection cancelled.[/yellow]")
        return

    console.print(f"\n[bold cyan]--- Batch Edit {len(selected)} Selected Album(s) ---[/bold cyan]")
    for i, g in enumerate(selected, start=1):
        console.print(f"  [green]✓[/green] {i}. [bold bright_cyan]{g.display_album}[/bold bright_cyan] — {g.display_artist} ({len(g.tracks)} tracks)")

    console.print("\nChoose action to apply to checked albums:")
    console.print("  [1] Auto-complete missing tags, genre, cover art & lyrics")
    console.print("  [2] Set / Fetch Genre across all checked albums")
    console.print("  [3] Fetch / Apply Cover Art per checked album")
    console.print("  [4] Download missing lyrics across all checked albums")
    console.print("  [5] Apply ReplayGain loudness tags (rsgain / metaflac)")
    console.print("  [6] Verify FLAC integrity (flac -t + MD5)")
    console.print("  [7] Analyze Dynamic Range (DR Crest Factor)")
    console.print("  [8] Rename files on disk (01 - Title.ext, preview first)")
    console.print("  [0] Cancel")

    op = Prompt.ask("Select batch action", choices=["0", "1", "2", "3", "4", "5", "6", "7", "8"], default="1")
    if op == "0":
        return

    all_tracks = [t for g in selected for t in g.tracks]

    if op == "1":
        _execute_batch_auto_complete(base_dir, selected)

    elif op == "2":
        preset_line = "  Presets: " + ", ".join(f"[{i}] {g}" for i, g in enumerate(COMMON_GENRES, start=1))
        console.print(f"[dim]{preset_line}[/dim]")
        raw = Prompt.ask("Enter Genre name to apply to all checked albums (or preset 1-12)").strip()
        if not raw:
            return
        chosen_genre = COMMON_GENRES[int(raw) - 1] if (raw.isdigit() and 1 <= int(raw) <= len(COMMON_GENRES)) else raw
        only_missing = Confirm.ask("Fill ONLY tracks missing a genre?", default=False)
        save_undo_snapshot(
            base_dir,
            description=f"Batch Set Genre '{chosen_genre}' ({len(selected)} albums)",
            tracks=all_tracks,
        )
        updated = 0
        with make_progress(transient=True) as progress:
            task = progress.add_task(f"Applying genre '{chosen_genre}'...", total=len(all_tracks))
            for g in selected:
                for tr in g.tracks:
                    progress.update(task, description=f"[{_short(g.folder.name, 14)}] {_short(tr.path.name, 24)}")
                    if not (only_missing and tr.genre.strip()):
                        if write_track_metadata(tr.path, {"genre": chosen_genre}):
                            updated += 1
                    progress.advance(task)
        console.print(f"[bold green]✓ Applied Genre '{chosen_genre}' to {updated}/{len(all_tracks)} tracks across {len(selected)} album(s).[/bold green]")

    elif op == "3":
        save_undo_snapshot(
            base_dir,
            description=f"Batch Update Cover Art ({len(selected)} albums)",
            tracks=all_tracks,
            include_art_bytes=True,
            cover_folders=[g.folder for g in selected],
        )
        for idx, g in enumerate(selected, start=1):
            console.print(f"\n[bold white]=== [{idx}/{len(selected)}] Cover Art: {g.display_album} ===[/bold white]")
            default_q = f"{g.display_artist if g.display_artist != 'Unknown Artist' else ''} {g.display_album}".strip()
            chosen = select_online_release_interactive(default_q)
            if chosen and chosen.art_url:
                with console.status(f"[cyan]Downloading cover art from {chosen.source}...[/cyan]"):
                    img = download_artwork(chosen.art_url)
                if img:
                    apply_artwork_to_group(g, img, base_dir, save_undo=False)
                else:
                    console.print("[yellow]Failed to download image bytes.[/yellow]")
            else:
                console.print(f"[yellow]Skipped cover art for '{g.display_album}'.[/yellow]")

    elif op == "4":
        overwrite = Confirm.ask("Overwrite existing lyrics too (default: only download missing)?", default=False)
        save_undo_snapshot(
            base_dir,
            description=f"Batch Download Lyrics ({len(selected)} albums)",
            tracks=all_tracks,
        )
        with make_progress(transient=True) as progress:
            alb_task = progress.add_task("Albums", total=len(selected))
            sub_task = progress.add_task("Fetching lyrics...", total=1)
            for idx, g in enumerate(selected, start=1):
                progress.update(alb_task, description=f"Album ({idx}/{len(selected)}): {_short(g.folder.name, 24)}")
                batch_download_lyrics_for_group(
                    g,
                    base_dir,
                    overwrite_existing=overwrite,
                    save_undo=False,
                    progress=progress,
                    sub_task_id=sub_task,
                )
                progress.advance(alb_task)

    elif op == "5":
        save_undo_snapshot(
            base_dir,
            description=f"Batch Apply ReplayGain ({len(selected)} albums)",
            tracks=all_tracks,
        )
        for g in selected:
            action_apply_replaygain(g, base_dir, save_undo=False)

    elif op == "6":
        for g in selected:
            console.print(f"\n[bold white]=== {g.folder.name} ===[/bold white]")
            action_verify_flac_integrity(g)

    elif op == "7":
        for g in selected:
            action_analyze_dynamic_range(g)

    elif op == "8":
        all_renames: List[Tuple[Path, Path]] = []
        for g in selected:
            console.print(f"\n[bold white]=== {g.folder.name} ===[/bold white]")
            renames = action_explicit_rename_files(g, base_dir, save_undo=False)
            all_renames.extend(renames)
        if all_renames:
            save_undo_snapshot(
                base_dir,
                description=f"Batch Rename {len(all_renames)} files across {len(selected)} album(s)",
                rename_pairs=all_renames,
            )


def action_change_album_art(group: AlbumGroup, base_dir: Path):
    console.print("\n[bold cyan]--- Update Album Art (Embed + Save cover.jpg) ---[/bold cyan]")
    console.print("  [1] Search online databases (MusicBrainz, iTunes & Discogs)")
    console.print("  [2] Enter local image path or direct image URL manually")
    console.print("  [0] Cancel")
    mode = Prompt.ask("Choose option", choices=["0", "1", "2"], default="1")

    if mode == "0":
        return

    img_bytes: Optional[bytes] = None
    if mode == "1":
        default_q = f"{group.display_artist if group.display_artist != 'Unknown Artist' else ''} {group.display_album}".strip()
        chosen = select_online_release_interactive(default_q)
        if not chosen or not chosen.art_url:
            console.print("[yellow]No artwork URL available for selection.[/yellow]")
            return
        with console.status(f"[cyan]Downloading cover art from {chosen.source}...[/cyan]"):
            img_bytes = download_artwork(chosen.art_url)
    else:
        src = Prompt.ask("Enter local image file path or http(s) URL").strip()
        if not src:
            return
        if src.startswith(("http://", "https://")):
            with console.status("[cyan]Downloading image from URL...[/cyan]"):
                img_bytes = download_artwork(src)
        else:
            p = Path(src).expanduser()
            if not p.is_absolute():
                p = (base_dir / p).resolve()
            if p.is_file():
                img_bytes = p.read_bytes()

    if not img_bytes:
        console.print("[bold red]Failed to load valid image data.[/bold red]")
        return

    apply_artwork_to_group(group, img_bytes, base_dir, save_undo=True)


def action_edit_artist_album(group: AlbumGroup, base_dir: Path):
    console.print("\n[bold cyan]--- Edit Artist / Album Title / Year / Genre ---[/bold cyan]")
    console.print("  [1] Type Artist / Album Title / Year / Genre manually")
    console.print("  [2] Search online database (MusicBrainz, iTunes & Discogs) and select from list")
    console.print("  [0] Cancel")
    mode = Prompt.ask("Choose option", choices=["0", "1", "2"], default="2")

    if mode == "0":
        return

    if mode == "1":
        new_album = Prompt.ask("Album Title", default=group.display_album).strip()
        new_artist = Prompt.ask("Artist", default=group.display_artist).strip()
        new_year = Prompt.ask("Year (blank to keep)", default=group.display_year).strip()
        new_genre = Prompt.ask("Genre (blank to keep)", default=group.display_genre).strip()

        updates: Dict[str, Optional[str]] = {
            "album": new_album,
            "artist": new_artist,
            "album_artist": new_artist,
        }
        if new_year:
            updates["date"] = new_year
        if new_genre:
            updates["genre"] = new_genre

        save_undo_snapshot(base_dir, description=f"Edit Album Metadata on '{group.display_album}'", tracks=group.tracks)
        count = 0
        with make_progress(transient=True) as progress:
            task = progress.add_task("Updating tags...", total=len(group.tracks))
            for tr in group.tracks:
                progress.update(task, description=f"Writing tags: {_short(tr.path.name, 30)}")
                if write_track_metadata(tr.path, updates):
                    count += 1
                progress.advance(task)
        console.print(f"[bold green]✓ Updated metadata on {count}/{len(group.tracks)} files.[/bold green]")
        return

    default_q = f"{group.display_artist if group.display_artist != 'Unknown Artist' else ''} {group.display_album}".strip()
    chosen = select_online_release_interactive(default_q)
    if not chosen:
        return

    apply_track_titles = False
    if chosen.tracks and len(chosen.tracks) == len(group.tracks):
        apply_track_titles = Confirm.ask(
            f"Release has {len(chosen.tracks)} tracks matching your file count. Also apply track titles & numbers?",
            default=True,
        )

    save_undo_snapshot(
        base_dir,
        description=f"Apply '{chosen.artist} — {chosen.album}' via {chosen.source}",
        tracks=group.tracks,
        include_art_bytes=True,
        cover_folder=group.folder,
    )

    count = 0
    with make_progress(transient=True) as progress:
        task = progress.add_task("Writing release metadata...", total=len(group.tracks))
        for idx, tr in enumerate(group.tracks, start=1):
            progress.update(task, description=f"Writing release tags: {_short(tr.path.name, 26)}")
            updates = {
                "album": chosen.album,
                "artist": chosen.artist,
                "album_artist": chosen.artist,
            }
            if chosen.year:
                updates["date"] = chosen.year
            if chosen.genre:
                updates["genre"] = chosen.genre

            if apply_track_titles and idx <= len(chosen.tracks):
                rt = chosen.tracks[idx - 1]
                if rt.get("title"):
                    updates["title"] = rt["title"]
                if rt.get("track"):
                    updates["track_num"] = rt["track"]
                    updates["total_tracks"] = rt.get("total_tracks") or str(len(group.tracks))
                if rt.get("disc"):
                    updates["disc_num"] = rt["disc"]
                    updates["total_discs"] = rt.get("total_discs") or "1"

            if write_track_metadata(tr.path, updates):
                count += 1
            progress.advance(task)

    console.print(f"[bold green]✓ Applied '{chosen.artist} — {chosen.album}' to {count}/{len(group.tracks)} files.[/bold green]")

    if chosen.art_url and Confirm.ask("Also download & apply cover art from this release?", default=True):
        with console.status(f"[cyan]Downloading cover art from {chosen.source}...[/cyan]"):
            img = download_artwork(chosen.art_url)
        if img:
            apply_artwork_to_group(group, img, base_dir, save_undo=False)


def action_explicit_rename_files(
    group: AlbumGroup,
    base_dir: Path,
    save_undo: bool = True,
) -> List[Tuple[Path, Path]]:
    console.print("\n[bold yellow]--- Explicit File Rename (Preview First) ---[/bold yellow]")
    discs = {t.disc_num for t in group.tracks if t.disc_num}
    multi_disc = len(discs) > 1

    plan: List[Tuple[Path, Path]] = []
    for idx, tr in enumerate(group.tracks, start=1):
        t_num = int(tr.track_num) if tr.track_num.isdigit() else idx
        d_num = int(tr.disc_num) if tr.disc_num.isdigit() else 1
        title_part = sanitize_filename(tr.title) if tr.title.strip() else tr.path.stem
        prefix = f"{d_num}-{t_num:02d}" if multi_disc else f"{t_num:02d}"
        new_name = f"{prefix} - {title_part}{tr.ext}"
        target = tr.path.parent / new_name
        if target != tr.path:
            plan.append((tr.path, target))

    if not plan:
        console.print("[green]All files already match standard track naming.[/green]")
        return []

    for old_p, new_p in plan:
        console.print(f"  [dim]{old_p.name}[/dim]  →  [bold bright_cyan]{new_p.name}[/bold bright_cyan]")

    if not Confirm.ask(f"Rename these {len(plan)} files on disk?", default=False):
        console.print("[yellow]Rename cancelled — original filenames untouched.[/yellow]")
        return []

    actual_renames: List[Tuple[Path, Path]] = []
    with make_progress(transient=True) as progress:
        task = progress.add_task("Renaming files...", total=len(plan))
        for old_p, new_p in plan:
            progress.update(task, description=f"Renaming: {_short(old_p.name, 32)}")
            if not is_within_base(old_p, base_dir) or not is_within_base(new_p, base_dir):
                progress.advance(task)
                continue
            if new_p.exists():
                console.print(f"[red]Skipped (already exists): {new_p.name}[/red]")
                progress.advance(task)
                continue
            old_p.rename(new_p)
            old_lrc = old_p.with_suffix(".lrc")
            if old_lrc.is_file():
                try:
                    old_lrc.rename(new_p.with_suffix(".lrc"))
                except OSError:
                    pass
            actual_renames.append((old_p, new_p))
            progress.advance(task)

    if actual_renames and save_undo:
        save_undo_snapshot(
            base_dir,
            description=f"Rename {len(actual_renames)} files in '{group.display_album}'",
            rename_pairs=actual_renames,
        )

    console.print(f"[bold green]✓ Renamed {len(actual_renames)} files.[/bold green]")
    return actual_renames


# ---------------------------------------------------------------------------
# Group / Cumulate Multiple Tracks or Folders into One Album / Collection
# ---------------------------------------------------------------------------

def action_group_into_collection(base_dir: Path):
    console.print("\n[bold cyan]--- Group Tracks / Folders into a Single Album or Collection ---[/bold cyan]")

    entries: List[Path] = []
    for item in sorted(base_dir.iterdir()):
        if item.name.startswith("."):
            continue
        if item.is_dir():
            has_audio = any(
                Path(r, f).suffix.lower() in SUPPORTED_EXTS
                for r, _, files in os.walk(item)
                for f in files
            )
            if has_audio:
                entries.append(item)
        elif item.is_file() and item.suffix.lower() in SUPPORTED_EXTS:
            entries.append(item)

    if len(entries) < 2:
        console.print("[yellow]Need at least 2 folders or audio tracks in the current directory to group.[/yellow]")
        return

    table = Table(box=box.SIMPLE, header_style="bold white")
    table.add_column("#", width=4, justify="right")
    table.add_column("Type", width=8)
    table.add_column("Name", style="bold white")

    for i, ent in enumerate(entries, start=1):
        kind = "[cyan]Folder[/cyan]" if ent.is_dir() else "[green]Track[/green]"
        table.add_row(str(i), kind, ent.name)

    console.print(table)
    raw_sel = Prompt.ask("Select items to merge (e.g., 1,2,3 or 1-4 or all)").strip()
    indices = parse_index_selection(raw_sel, len(entries))
    if len(indices) < 1:
        console.print("[yellow]No valid items selected.[/yellow]")
        return

    selected_entries = [entries[i - 1] for i in indices]

    album_title = Prompt.ask("Unified Album / Collection Title").strip()
    if not album_title:
        console.print("[yellow]Album title is required.[/yellow]")
        return
    album_artist = Prompt.ask("Unified Artist / Album Artist", default="Various Artists").strip()
    year = Prompt.ask("Year (optional)", default="").strip()
    genre = Prompt.ask("Genre (optional)", default="").strip()

    console.print("\nHow should Disc & Track numbers be assigned?")
    console.print("  [1] Multi-disc album (each selected folder/batch = Disc 1, Disc 2, ...)")
    console.print("  [2] Single continuous album / compilation (Disc 1, Tracks 1..N)")
    disc_mode = Prompt.ask("Choose numbering mode", choices=["1", "2"], default="1")

    target_dir = (base_dir / sanitize_filename(album_title)).resolve()
    if not is_within_base(target_dir, base_dir):
        console.print("[bold red]Safety block: invalid target path.[/bold red]")
        return

    batches: List[List[Path]] = []
    for ent in selected_entries:
        if ent.is_file():
            batches.append([ent])
        else:
            batch_files: List[Path] = []
            for r, dirs, files in os.walk(ent):
                dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")]
                for f in sorted(files):
                    fp = Path(r) / f
                    if fp.suffix.lower() in SUPPORTED_EXTS:
                        batch_files.append(fp)
            batch_tracks = [read_track(p) for p in batch_files]
            valid_tracks = [t for t in batch_tracks if t is not None]
            valid_tracks.sort(key=track_sort_key)
            batches.append([t.path for t in valid_tracks])

    move_plan: List[Tuple[Path, int, int, int, int]] = []
    total_discs = len(batches) if disc_mode == "1" else 1
    flat_total = sum(len(b) for b in batches)
    flat_counter = 1

    for b_idx, batch in enumerate(batches, start=1):
        for t_idx, src_path in enumerate(batch, start=1):
            if disc_mode == "1":
                move_plan.append((src_path, b_idx, total_discs, t_idx, len(batch)))
            else:
                move_plan.append((src_path, 1, 1, flat_counter, flat_total))
                flat_counter += 1

    console.print(f"\nTarget merged folder: [bold bright_cyan]{target_dir}[/bold bright_cyan]")
    console.print(f"Total tracks to merge & tag: [bold white]{len(move_plan)}[/bold white]")
    if not Confirm.ask("Proceed with moving files into merged folder and unifying tags?", default=True):
        return

    target_dir.mkdir(parents=True, exist_ok=True)

    existing_cover_bytes: Optional[bytes] = None
    for ent in selected_entries:
        if ent.is_dir():
            c = find_folder_cover(ent)
            if c and c.is_file():
                existing_cover_bytes = c.read_bytes()
                break

    moved_count = 0
    with make_progress(transient=True) as progress:
        task = progress.add_task("Merging & tagging tracks...", total=len(move_plan))
        for src_path, d_num, d_tot, t_num, t_tot in move_plan:
            progress.update(task, description=f"Moving & tagging [D{d_num}-{t_num:02d}]: {_short(src_path.name, 20)}")
            if is_within_base(src_path, base_dir):
                dest_path = target_dir / src_path.name
                if dest_path != src_path and dest_path.exists():
                    dest_path = target_dir / f"D{d_num}_{src_path.name}"

                if src_path.resolve() != dest_path.resolve():
                    shutil.move(str(src_path), str(dest_path))
                    old_lrc = src_path.with_suffix(".lrc")
                    if old_lrc.is_file():
                        try:
                            shutil.move(str(old_lrc), str(dest_path.with_suffix(".lrc")))
                        except OSError:
                            pass

                tr_info = read_track(dest_path)
                updates: Dict[str, Optional[str]] = {
                    "album": album_title,
                    "album_artist": album_artist,
                    "disc_num": str(d_num),
                    "total_discs": str(d_tot),
                    "track_num": str(t_num),
                    "total_tracks": str(t_tot),
                }
                if not tr_info or not tr_info.artist.strip():
                    updates["artist"] = album_artist
                if year:
                    updates["date"] = year
                if genre:
                    updates["genre"] = genre

                write_track_metadata(dest_path, updates, cover_bytes=existing_cover_bytes)
                moved_count += 1
            progress.advance(task)

    if existing_cover_bytes:
        mime, _, _ = get_image_info(existing_cover_bytes)
        ext = ".png" if mime == "image/png" else ".jpg"
        (target_dir / f"cover{ext}").write_bytes(existing_cover_bytes)

    for ent in selected_entries:
        if ent.is_dir() and ent.resolve() != target_dir.resolve() and is_within_base(ent, base_dir):
            for root, dirs, files in os.walk(ent, topdown=False):
                rp = Path(root)
                if not any(rp.iterdir()):
                    try:
                        rp.rmdir()
                    except OSError:
                        pass

    console.print(f"[bold green]✓ Merged {moved_count} tracks into '{target_dir.name}' and unified metadata.[/bold green]")


# ---------------------------------------------------------------------------
# Album Sub-Menu & Main Loop
# ---------------------------------------------------------------------------

def manage_album_menu(group: AlbumGroup, base_dir: Path):
    while True:
        with console.status(f"[cyan]Refreshing metadata for '{group.folder.name}'...[/cyan]"):
            current = rescan_single_group(group, base_dir)
        if not current:
            return
        group = current

        console.clear()
        art_text, art_style = group.art_summary()
        conflicts = detect_group_conflicts(group)

        panel_parts: List[Any] = [
            ("Album: ", "bold white"),
            (group.display_album, "bold bright_cyan"),
            ("\nArtist: ", "bold white"),
            (group.display_artist, "bold bright_green"),
            ("\nMetadata: ", "bold white"),
            (group.metadata_summary(), "white"),
            ("\nAlbum Art: ", "bold white"),
            (art_text, art_style),
            ("\nTotal Duration: ", "bold white"),
            (f"{format_duration_minutes(group.total_duration_sec)} min ({len(group.tracks)} tracks)", "bright_white"),
        ]
        if conflicts:
            panel_parts.append(("\n⚠ Conflicts:\n  • " + "\n  • ".join(conflicts), "bold red"))

        info_panel = Panel(
            Text.assemble(*panel_parts),
            title=f"[bold yellow]{group.folder.name}[/bold yellow]",
            border_style="red" if conflicts else "cyan",
        )
        console.print(info_panel)
        render_track_table(group)

        undo_info = get_undo_summary(base_dir)
        console.print("[bold white]Actions:[/bold white]")
        console.print("  [bold cyan][1][/bold cyan]  Auto-complete anything missing (Tags + Genre + Cover Art + Lyrics)")
        console.print("  [bold cyan][2][/bold cyan]  Change / Fetch Album Art (MusicBrainz, iTunes, Discogs or Path/URL)")
        console.print("  [bold cyan][3][/bold cyan]  Edit Artist / Album Title / Year / Genre (Manual or Online Search)")
        console.print("  [bold cyan][4][/bold cyan]  Edit / Fetch Genre Only (Presets, Custom Input, or Online Lookup)")
        console.print("  [bold cyan][5][/bold cyan]  Edit Individual Track Tags (Title, Artist, Track#, Disc#, Year, Genre)")
        console.print("  [bold cyan][6][/bold cyan]  Fetch / Import / View Lyrics (LRCLIB + Lyrics.ovh + ChartLyrics)")
        console.print("  [bold cyan][7][/bold cyan]  Verify FLAC Integrity (flac -t + Internal MD5 Check)")
        console.print("  [bold cyan][8][/bold cyan]  Apply ReplayGain Loudness Tags (rsgain / metaflac)")
        console.print("  [bold cyan][9][/bold cyan]  Analyze Dynamic Range (DR Crest Factor)")
        console.print("  [bold cyan][10][/bold cyan] Explicitly Rename Files on Disk (Preview First)")
        if undo_info:
            console.print(f"  [bold yellow][U][/bold yellow]  Undo Last Change ({undo_info[0]})")
        console.print("  [bold cyan][0][/bold cyan]  Back to Main Screen")

        choice = Prompt.ask("Select action", default="0").strip().lower()
        if choice == "0":
            return
        elif choice == "1":
            action_auto_complete_missing(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "2":
            action_change_album_art(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "3":
            action_edit_artist_album(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "4":
            action_edit_genre(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "5":
            action_edit_single_track(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "6":
            action_manage_lyrics(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "7":
            action_verify_flac_integrity(group)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "8":
            action_apply_replaygain(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "9":
            action_analyze_dynamic_range(group)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "10":
            action_explicit_rename_files(group, base_dir)
            Prompt.ask("\nPress Enter to continue")
        elif choice == "u" and undo_info:
            action_perform_undo(base_dir)
            Prompt.ask("\nPress Enter to continue")


def main():
    base_dir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd().resolve()
    if not base_dir.is_dir():
        console.print(f"[bold red]Invalid directory: {base_dir}[/bold red]")
        sys.exit(1)

    show_all_files = False
    sort_key, sort_label = SORT_OPTIONS["1"]
    groups: List[AlbumGroup] = []
    need_rescan = True

    while True:
        if need_rescan:
            groups = scan_base_dir(base_dir, show_progress=True)
            need_rescan = False

        sorted_groups = sort_album_groups(groups, sort_key)
        render_main_screen(base_dir, sorted_groups, show_all_files, sort_label)
        undo_info = get_undo_summary(base_dir)

        console.print("[bold white]Main Commands:[/bold white]")
        if sorted_groups:
            console.print(f"  [bold bright_yellow][1-{len(sorted_groups)}][/bold bright_yellow] Open single album (tags, genre, track editor, art, lyrics, FLAC/RG/DR, rename)")
            console.print("  [bold bright_yellow][C][/bold bright_yellow]   Checklist: check [✓] which albums to batch edit (tags, genre, art, lyrics, RG, FLAC, DR, rename)")
            console.print("  [bold bright_yellow][B][/bold bright_yellow]   Batch auto-complete missing tags, genres, art & lyrics (with checklist filter)")
            console.print(f"  [bold bright_yellow][S][/bold bright_yellow]   Sort albums (current: [cyan]{sort_label}[/cyan])")
        console.print(f"  [bold bright_yellow][L][/bold bright_yellow]   {'Hide' if show_all_files else 'List'} all track files inline (bit depth, sample rate, bitrate, genre, lyrics, DR)")
        console.print("  [bold bright_yellow][G][/bold bright_yellow]   Group / merge multiple tracks or folders into one album/collection")
        console.print("  [bold bright_yellow][D][/bold bright_yellow]   Configure / verify Discogs API token")
        if undo_info:
            console.print(f"  [bold bright_yellow][U][/bold bright_yellow]   Undo last change ({undo_info[0]})")
        console.print("  [bold bright_yellow][R][/bold bright_yellow]   Rescan current directory")
        console.print("  [bold bright_yellow][Q][/bold bright_yellow]   Quit")

        cmd = Prompt.ask("\nEnter choice", default="q").strip().lower()

        if cmd == "q":
            break
        elif cmd == "r":
            need_rescan = True
        elif cmd == "l":
            show_all_files = not show_all_files
        elif cmd == "d":
            action_configure_discogs_token()
            Prompt.ask("\nPress Enter to continue")
        elif cmd == "s" and sorted_groups:
            sort_key, sort_label = action_select_sort(sort_key)
        elif cmd == "c" and sorted_groups:
            action_checklist_batch_edit(base_dir, sorted_groups)
            need_rescan = True
            Prompt.ask("\nPress Enter to continue")
        elif cmd == "b" and sorted_groups:
            action_batch_auto_complete_all(base_dir, sorted_groups)
            need_rescan = True
            Prompt.ask("\nPress Enter to continue")
        elif cmd == "g":
            action_group_into_collection(base_dir)
            need_rescan = True
            Prompt.ask("\nPress Enter to continue")
        elif cmd == "u" and undo_info:
            action_perform_undo(base_dir)
            need_rescan = True
            Prompt.ask("\nPress Enter to continue")
        elif cmd.isdigit():
            idx = int(cmd)
            if 1 <= idx <= len(sorted_groups):
                manage_album_menu(sorted_groups[idx - 1], base_dir)
                need_rescan = True
            else:
                console.print("[red]Invalid album number.[/red]")
                time.sleep(0.8)


if __name__ == "__main__":
    main()
