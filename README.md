<p align="center">
  <img src="assets/albumz-logo.png" alt="albumz retro pixel logo" width="320">
</p>

# albumz

A terminal-based music library manager written in Python with a [Rich](https://github.com/Textualize/rich) TUI. Inspect, tag, fetch cover art, embed synced lyrics, verify lossless audio integrity, analyze dynamic range, and organize multi-disc albums directly from your terminal.

---

## Features

* **Multi-Format Audio Support:** Reads and writes tags, embedded cover art, and lyrics across `.flac`, `.mp3`, `.m4a`, `.aac`, `.ogg`, `.opus`, `.wav`, `.aiff`, `.dsf`, `.dff`, `.wv`, and `.ape`.
* **Multi-Database Metadata & Artwork Lookup:** Searches **MusicBrainz**, **iTunes**, and **Discogs** simultaneously to populate artist, album, release year, genre/style, tracklists, disc numbers, and high-resolution cover art (`cover.jpg` / `cover.png` + embedded tags).
* **Multi-Source Synced & Plain Lyrics:** Automatically fetches time-synced `.lrc` lyrics and plain lyrics from **LRCLIB**, with automatic fallbacks to **Lyrics.ovh** and **ChartLyrics**. Saves both embedded lyrics tags and `.lrc` sidecar files.
* **Batch Auto-Complete (`[B]`):** Scans all album subfolders in the working directory and fills missing tags, genres, cover art, and lyrics in either unattended automatic mode or interactive confirmation mode.
* **Checklist Batch Editing (`[C]`):** Select individual albums interactively, then batch-edit genres, cover art, lyrics, ReplayGain, FLAC integrity, Dynamic Range, and filenames.
* **Collection Sorting (`[S]`):** Sorts the main album view by folder name, track count, artist, album title, year, duration, or amount of missing metadata.
* **In-App Discogs Configuration (`[D]`):** Validates and securely stores a Discogs Personal Access Token, tests the current token, or removes saved credentials.
* **Audio Integrity & Mastering Analysis:**
  * **FLAC Verification (`flac -t`):** Tests every `.flac` stream for frame corruption and checks internal PCM MD5 signatures.
  * **Non-Destructive ReplayGain (`rsgain` / `metaflac`):** Calculates and writes EBU R128 `REPLAYGAIN_ALBUM_GAIN` and `REPLAYGAIN_TRACK_GAIN` tags without altering audio samples.
  * **Dynamic Range (`DR`) Analyzer:** Computes Crest-Factor DR scores (`DR12`, `DR8`, etc.) per track and album.
* **Collection & Multi-Disc Merger (`[G]`):** Combines loose tracks or separate disc folders into a unified album directory with automatic `Disc#` and `Track#` numbering.
* **Conflict Detection & Safe Rollback (`[U]`):** Flags duplicate track numbers or mixed-format duplicates (e.g., `.flac` and `.mp3` copies in the same folder), locks all file operations strictly to the launch directory, and saves `.albumz-undo.json` snapshots before edits or renames.

---

## Requirements

* **Python:** 3.8 or newer
* **Python Packages:** `mutagen`, `requests`, `rich`
* **Optional System CLI Tools** *(for FLAC verification, ReplayGain, and Dynamic Range analysis)*:
  * `flac` (FLAC stream & MD5 verification)
  * `rsgain` (ReplayGain loudness tagging)
  * `ffmpeg` (Dynamic Range PCM decoding)

---

## Installation

### 1. Install System Dependencies

**Debian / Ubuntu:**
```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv flac rsgain ffmpeg
```

**Fedora:**
```bash
sudo dnf install -y python3 python3-pip flac rsgain ffmpeg
```

**Arch Linux:**
```bash
sudo pacman -S python python-pip flac rsgain ffmpeg
```

**macOS (Homebrew):**
```bash
brew install python flac rsgain ffmpeg
```

### 2. Download the Script & Install Python Libraries

Create a directory for the script (for example, `~/scripts`):

```bash
mkdir -p ~/scripts
cd ~/scripts
```

Place `album_mgr.py` inside `~/scripts/` and make it executable:

```bash
chmod +x ~/scripts/album_mgr.py
```

#### Option A: Install Python packages in a dedicated virtual environment (Recommended on modern Linux distros)
```bash
python3 -m venv ~/scripts/.venv
~/scripts/.venv/bin/pip install --upgrade pip
~/scripts/.venv/bin/pip install mutagen requests rich
```

#### Option B: Install Python packages for your user account
```bash
pip install --user mutagen requests rich
```

---

## Creating the `albumz` Alias

Add an alias to your shell configuration file so you can launch `albumz` from any music folder.

### For Bash (`~/.bashrc`)

If you used **Option A (virtual environment)**:
```bash
echo "alias albumz='~/scripts/.venv/bin/python ~/scripts/album_mgr.py'" >> ~/.bashrc
source ~/.bashrc
```

If you used **Option B (system/user Python)**:
```bash
echo "alias albumz='python3 ~/scripts/album_mgr.py'" >> ~/.bashrc
source ~/.bashrc
```

### For Zsh (`~/.zshrc`)

Replace `~/.bashrc` with `~/.zshrc` in the commands above and run `source ~/.zshrc`.

---

## Optional: Discogs API Setup (Free)

MusicBrainz, iTunes, LRCLIB, Lyrics.ovh, and ChartLyrics work out of the box with no configuration. To enable **Discogs** search (useful for physical CD/vinyl pressings, catalog numbers, and granular genre/style tags), press **`D`** in the main menu and enter the token through the in-app configuration screen.

The in-app screen validates the token, tests the current credentials, and stores it with owner-only permissions at `~/.config/albumz/discogs_token`. You can also configure it manually:

1. Log in to a free account at [discogs.com](https://www.discogs.com).
2. Navigate to **Settings → Developers** (`https://www.discogs.com/settings/developers`).
3. Click **Generate new token** and copy the 40-character token.
4. Export it in your `~/.bashrc` or `~/.zshrc` (recommended so you never accidentally commit your token to Git):

```bash
echo 'export DISCOGS_TOKEN="your_40_character_discogs_token_here"' >> ~/.bashrc
source ~/.bashrc
```

You can also export `DISCOGS_TOKEN` in your shell or paste the token into `DISCOGS_TOKEN = ""` near the top of `album_mgr.py`.

---

## Usage

Navigate to any directory containing album folders or loose audio files and run:

```bash
albumz
```

Or pass a target directory path directly:

```bash
albumz /path/to/music/folder
```

### Main Screen Commands

| Key | Action |
| :--- | :--- |
| **`1–N`** | Open the selected album's management menu |
| **`B`** | Batch auto-complete missing tags, genres, cover art, and lyrics across all albums or a checklist-filtered selection |
| **`C`** | Open the interactive album checklist and apply a batch action to selected albums |
| **`S`** | Sort the album/collection view |
| **`L`** | Toggle inline track file tables (shows bit depth, sample rate, bitrate, genre, lyrics, DR) |
| **`G`** | Group/merge multiple tracks or folders into a single album or multi-disc collection |
| **`D`** | Configure, test, or remove the Discogs API token |
| **`U`** | Undo the last metadata, cover art, lyrics, ReplayGain, or rename operation |
| **`R`** | Rescan the current directory |
| **`Q`** | Quit |

### Checklist Batch Editing (`C`)

Move through the list with **Up/Down**, check or uncheck an album with **Space**, and confirm with **Enter**. **A**, **N**, and **I** select all, none, or invert the selection. Press `/` to toggle multiple albums by number or range.

The checklist can apply these actions to every selected album:

| Action | Result |
| :--- | :--- |
| **Auto-complete** | Fill missing tags, genre, cover art, and lyrics |
| **Set genre** | Apply a preset or custom genre, optionally only to tracks with missing genres |
| **Cover art** | Search online releases and embed/download cover art for each selected album |
| **Lyrics** | Download missing lyrics or overwrite existing lyrics |
| **ReplayGain** | Apply loudness tags to selected albums |
| **FLAC integrity** | Test FLAC streams and MD5 signatures |
| **Dynamic Range** | Analyze track and album DR scores |
| **Rename** | Preview and rename files using `01 - Title.ext` or `Disc-Track - Title.ext` |

In non-interactive terminals, the checklist falls back to a number/range prompt such as `1,3,5-8`.

---

## Architecture

```mermaid
flowchart LR
    CLI[Terminal UI / Rich] --> Scanner[Library Scanner]
    Scanner --> Groups[Album Groups]
    Groups --> Menu[Album / Batch Actions]
    Menu --> Tags[Mutagen Metadata]
    Menu --> Art[Cover Art]
    Menu --> Lyrics[LRCLIB / Lyrics.ovh / ChartLyrics]
    Menu --> Analysis[FLAC / ReplayGain / DR]
    Menu --> Undo[.albumz-undo.json]
    Menu --> Databases[MusicBrainz / iTunes / Discogs]
```

### Album Management Menu

| Option | Action |
| :--- | :--- |
| **`[1]`** | Auto-complete missing tags, genre, cover art, and lyrics |
| **`[2]`** | Change or fetch album art (MusicBrainz, iTunes, Discogs, local file, or URL) |
| **`[3]`** | Edit Artist, Album Title, Year, and Genre (manual or online release match) |
| **`[4]`** | Edit or fetch Genre only (presets, custom input, or online lookup) |
| **`[5]`** | Edit individual track tags (`Title`, `Artist`, `Album Artist`, `Track#`, `Disc#`, `Year`, `Genre`) |
| **`[6]`** | Fetch, import (`.lrc`/`.txt`), or view lyrics |
| **`[7]`** | Verify FLAC stream integrity and internal MD5 checksums (`flac -t`) |
| **`[8]`** | Apply non-destructive ReplayGain loudness tags (`rsgain` / `metaflac`) |
| **`[9]`** | Analyze album and track Dynamic Range (`DR` Crest Factor) |
| **`[10]`** | Explicitly rename audio files on disk (shows full preview before confirming) |
| **`[U]`** | Undo last change |
| **`[0]`** | Return to main screen |

---

## Safety & Non-Destructive Behavior

* **Directory Sandbox:** `albumz` refuses to modify, move, or rename any file outside the directory it was launched in.
* **No Silent Renames:** Updating tags never renames files on disk unless you explicitly run **`[10]`** and confirm the preview.
* **Undo Snapshots:** Before modifying tags, embedding artwork, writing lyrics, applying ReplayGain, or renaming files, `albumz` writes a `.albumz-undo.json` snapshot in the working directory so you can revert your last action with **`[U]`**.

---

## License

MIT License