# onenote-to-obsidian

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Convert Microsoft OneNote `.one` files into an [Obsidian](https://obsidian.md)-compatible markdown vault — with frontmatter, checkboxes, links, dates, and best-effort recovery for corrupted files.

---

## Features

- **Flexible input** — accepts a `.zip` export, a directory of `.one` files, or a single `.one` file
- **Automatic structure** — single-page sections become flat `.md` files; multi-page sections become folders
- **Frontmatter** — generates YAML frontmatter with `title` and `created` date for every page
- **Checkboxes** — OneNote task tags are converted to `- [ ]` / `- [x]` Obsidian checkboxes
- **Links** — hyperlinks become proper `[text](url)` markdown
- **Fallback recovery** — files that `one2html` cannot parse are recovered via `strings` extraction with a `note:` frontmatter warning
- **Recycle bin control** — `OneNote_RecycleBin/` is skipped by default; enable with `--include-recycle-bin`
- **Flat mode** — optionally write all pages as flat files with `--flat`
- **Exit codes** — `0` = full success, `1` = partial (some fallbacks used), `2` = fatal error

---

## Prerequisites

### Python 3.10+

```bash
python --version  # should be 3.10 or higher
```

### one2html

`one2html` is a Rust tool that reads the binary `.one` format and produces HTML. Install via Cargo:

```bash
cargo install one2html
```

> Don't have Cargo? Install Rust first: https://rustup.rs

Verify it's on your PATH:

```bash
one2html --version
```

### strings (Unix utility)

Used as a fallback for files that `one2html` cannot parse. Available by default on macOS and most Linux distributions (part of `binutils`).

---

## Installation

```bash
git clone https://github.com/yourusername/onenote-to-obsidian.git
cd onenote-to-obsidian
pip install -r requirements.txt
```

---

## Usage

```
usage: onenote2obsidian.py [-h] [-o DIR] [--include-recycle-bin] [--flat] input

positional arguments:
  input                 Path to a .zip file, a directory of .one files, or a single .one file

options:
  -h, --help            show this help message and exit
  -o DIR, --output DIR  Vault output directory (default: ./obsidian-vault/)
  --include-recycle-bin Also convert files inside OneNote_RecycleBin/ (skipped by default)
  --flat                Write all pages as flat .md files with no subfolders
```

### Common Examples

**Convert a OneNote export zip:**
```bash
python onenote2obsidian.py "MyNotebook.zip"
```

**Convert a folder of .one files:**
```bash
python onenote2obsidian.py ~/Downloads/OneNote/
```

**Custom output directory:**
```bash
python onenote2obsidian.py MyNotebook.zip -o ~/Vaults/MyVault
```

**Include recycle bin contents:**
```bash
python onenote2obsidian.py MyNotebook.zip --include-recycle-bin
```

**Flat output (no subfolders):**
```bash
python onenote2obsidian.py MyNotebook.zip --flat
```

**Single .one file:**
```bash
python onenote2obsidian.py "Journal.one" -o ~/Vaults/Journal
```

---

## How It Works

```
Input (.zip / dir / .one)
        │
        ▼
  ┌─────────────┐
  │  1. Locate  │  Extract zip or scan directory for .one files
  └──────┬──────┘
         │
         ▼
  ┌─────────────┐
  │  2. Convert │  Run one2html on each .one file → HTML + page directory
  │             │  If one2html fails → fall back to strings extraction
  └──────┬──────┘
         │
         ▼
  ┌─────────────┐
  │  3. Parse   │  BeautifulSoup parses HTML pages:
  │             │   - Title from <title> tag
  │             │   - Created date from date div
  │             │   - Checkboxes from SVG path signatures
  │             │   - Links from <a> tags
  └──────┬──────┘
         │
         ▼
  ┌─────────────┐
  │  4. Write   │  Build Obsidian vault with YAML frontmatter
  └─────────────┘
```

---

## Output Structure

For a notebook with a mix of single-page and multi-page sections:

```
obsidian-vault/
├── Recipes.md                  ← single-page section (flat .md)
├── Reading List.md             ← single-page section
├── Work Projects/              ← multi-page section (folder)
│   ├── Q1 Planning.md
│   ├── Q2 Planning.md
│   └── Retrospective.md
├── Daily Notes/                ← multi-page section (folder)
│   ├── 2024-01-15.md
│   ├── 2024-01-16.md
│   └── 2024-01-17.md
└── Garden.md                   ← fallback recovery (note: in frontmatter)
```

With `--flat`:
```
obsidian-vault/
├── Recipes.md
├── Reading List.md
├── Work Projects - Q1 Planning.md
├── Work Projects - Q2 Planning.md
├── Work Projects - Retrospective.md
├── Daily Notes - 2024-01-15.md
└── Garden.md
```

Each `.md` file starts with YAML frontmatter:
```yaml
---
title: "Q1 Planning"
created: 2024-01-10
---
```

---

## What Gets Converted

| OneNote Element       | Obsidian Markdown             |
|-----------------------|-------------------------------|
| Page title            | `title:` in frontmatter       |
| Created date          | `created:` in frontmatter     |
| Plain text            | Plain text                    |
| Unchecked task tag    | `- [ ] text`                  |
| Checked task tag      | `- [x] text`                  |
| Hyperlink             | `[link text](url)`            |
| Bare URL              | `url`                         |
| Non-breaking spaces   | Regular spaces                |
| Multi-page sections   | Subfolders with one file/page |

---

## Fallback Recovery

Some `.one` files cannot be parsed by `one2html` (corrupted, unsupported format version, etc.). For these files, the tool automatically falls back to the Unix `strings` utility, which extracts printable text from the binary file.

The fallback applies heuristic filtering to remove:
- Short strings (< 4 characters)
- Binary garbage and hex blobs
- Base64-encoded data
- Path fragments

Recovered files include a warning in frontmatter:
```yaml
---
title: "Garden"
note: "Best-effort recovery — one2html failed on this file"
---
```

The tool exits with code `1` (partial failure) when any fallbacks were used, so you can detect this in scripts.

---

## Limitations

- **No images** — embedded images are not extracted (one2html limitation)
- **No ink / drawings** — handwriting and drawing content is not converted
- **No embedded files** — file attachments are not extracted
- **Depends on one2html** — requires a working Rust/Cargo installation to convert `.one` format
- **Text formatting** — bold, italic, font sizes and colors are not preserved
- **Tables** — tabular content is flattened to plain text

---

## License

MIT — see [LICENSE](LICENSE)

---

## Credits

- [one2html](https://crates.io/crates/one2html) — the Rust library that handles the binary `.one` file format
- [BeautifulSoup](https://www.crummy.com/software/BeautifulSoup/) — HTML parsing
