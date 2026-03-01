#!/usr/bin/env python3
"""
onenote2obsidian — Convert OneNote .one files to an Obsidian-compatible markdown vault.

Pipeline:
  1. Unzip / locate .one files from a .zip, directory, or single .one file
  2. Convert each .one → HTML via one2html (auto-fallback to strings extraction on failure)
  3. Parse HTML pages with BeautifulSoup → Obsidian Markdown
  4. Write vault:
       - 1-page sections  → single .md named after the section
       - multi-page sections → folder with one .md per page (unless --flat)
"""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from datetime import datetime

# ── dependency checks ──────────────────────────────────────────────────────────

def check_dependencies():
    """Verify required tools are available; exit with instructions if not."""
    errors = []

    if not shutil.which("one2html"):
        errors.append(
            "  one2html not found on PATH.\n"
            "  Install via Rust/Cargo:\n"
            "    cargo install one2html\n"
            "  Or see: https://crates.io/crates/one2html"
        )

    if importlib.util.find_spec("bs4") is None:
        errors.append(
            "  beautifulsoup4 not installed.\n"
            "  Install with:\n"
            "    pip install beautifulsoup4"
        )

    if errors:
        print("ERROR: Missing dependencies:\n", file=sys.stderr)
        for msg in errors:
            print(msg, file=sys.stderr)
        sys.exit(2)


from bs4 import BeautifulSoup  # noqa: E402 — imported after dep check


# ── helpers ────────────────────────────────────────────────────────────────────

def clean_filename(name: str) -> str:
    """Strip leading/trailing whitespace and chars invalid in filenames."""
    name = name.strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name)
    return name or "Untitled"


def is_checked_svg(svg) -> str | None:
    """Return 'checked', 'unchecked', or None based on SVG path data."""
    for path in svg.find_all('path'):
        d = path.get('d', '')
        if 'L11.003 16z' in d:
            return 'checked'
        if 'H5z' in d:
            return 'unchecked'
    return None


def para_to_markdown(p) -> str:
    """
    Convert a <p> BS4 element to markdown text.
    - note-tag-icon spans are stripped (checkbox SVGs handled separately)
    - <a> tags become [text](url)
    - &nbsp; / \\xa0 becomes a regular space
    """
    parts = []
    for node in p.children:
        if node.name == 'span':
            classes = node.get('class', [])
            if 'note-tag-icon' in classes:
                continue
            parts.append(node.get_text())
        elif node.name == 'a':
            href = (node.get('href') or '').strip()
            text = node.get_text(strip=True)
            if not text or text == href:
                parts.append(href)
            else:
                parts.append(f'[{text}]({href})')
        elif node.name is None:
            parts.append(str(node))
        else:
            parts.append(node.get_text())

    return ''.join(parts).replace('\xa0', ' ').strip()


def collapse_blanks(lines: list[str]) -> list[str]:
    """Collapse consecutive blank lines to one; strip leading/trailing blanks."""
    out, prev_blank = [], False
    for line in lines:
        if line == '':
            if not prev_blank:
                out.append('')
            prev_blank = True
        else:
            out.append(line)
            prev_blank = False
    while out and out[0] == '':
        out.pop(0)
    while out and out[-1] == '':
        out.pop()
    return out


def parse_page_html(html_path: Path) -> tuple[str, str | None, list[str]]:
    """
    Parse a one2html page HTML file.
    Returns (title, created_iso_or_None, markdown_lines).
    """
    with open(html_path, encoding='utf-8') as f:
        soup = BeautifulSoup(f.read(), 'html.parser')

    # title
    title_tag = soup.find('title')
    title = title_tag.get_text(strip=True) if title_tag else html_path.stem

    # date
    created = None
    title_div = soup.find('div', class_='title')
    if title_div:
        containers = title_div.find_all('div', class_='container-outline', recursive=False)
        if len(containers) >= 2:
            date_els = containers[1].find_all('div', class_='outline-element')
            if date_els:
                date_str = date_els[0].get_text(strip=True)
                try:
                    dt = datetime.strptime(date_str, "%A, %B %d, %Y")
                    created = dt.strftime("%Y-%m-%d")
                except ValueError:
                    pass

    # content
    lines = []
    for container in soup.find_all('div', class_='container-outline'):
        if container.find_parent('div', class_='title'):
            continue

        for outline_el in container.find_all('div', class_='outline-element'):
            p = outline_el.find('p')
            if not p:
                continue

            note_tag = p.find('span', class_='note-tag-icon')
            checkbox = None
            if note_tag:
                svg = note_tag.find('svg')
                if svg:
                    checkbox = is_checked_svg(svg)

            text = para_to_markdown(p)

            if checkbox == 'checked':
                lines.append(f'- [x] {text}' if text else '- [x]')
            elif checkbox == 'unchecked':
                lines.append(f'- [ ] {text}' if text else '- [ ]')
            elif text:
                lines.append(text)
            else:
                lines.append('')

    return title, created, collapse_blanks(lines)


def build_frontmatter(title: str, created: str | None) -> str:
    safe_title = title.replace('"', '\\"')
    parts = ['---', f'title: "{safe_title}"']
    if created:
        parts.append(f'created: {created}')
    parts += ['---', '']
    return '\n'.join(parts)


# ── fallback via strings ───────────────────────────────────────────────────────

def fallback_markdown(one_path: Path) -> str:
    """Best-effort text extraction using the strings utility."""
    result = subprocess.run(
        ['strings', str(one_path)],
        capture_output=True, text=True, errors='replace'
    )
    seen, clean = set(), []
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if len(line) < 4:
            continue
        if not re.search(r'[A-Za-z]{3}', line):
            continue
        alpha_space = sum(1 for c in line if c.isalpha() or c == ' ')
        if alpha_space / len(line) < 0.55:
            continue
        if re.fullmatch(r'[A-Za-z0-9+/]{20,}={0,2}', line):
            continue
        if re.fullmatch(r'[0-9a-fA-F]{8,}', line):
            continue
        if re.search(r'/[A-Z][a-z]', line) and len(line) < 20:
            continue
        if line not in seen:
            seen.add(line)
            clean.append(line)

    section_name = one_path.stem
    fm = (
        '---\n'
        f'title: "{section_name}"\n'
        'note: "Best-effort recovery — one2html failed on this file"\n'
        '---\n\n'
    )
    return fm + '\n'.join(clean)


# ── input resolution ───────────────────────────────────────────────────────────

def resolve_input(input_path: Path, tmp_dir: Path) -> tuple[list[Path], str]:
    """
    Given the user-supplied input path, return:
      (list_of_one_files, notebook_label)

    Handles:
      - .zip  → extract to tmp_dir, find .one files inside
      - directory → scan recursively for .one files
      - single .one file → return it directly
    """
    input_path = input_path.resolve()

    if not input_path.exists():
        print(f"ERROR: Input path does not exist: {input_path}", file=sys.stderr)
        sys.exit(2)

    if input_path.suffix.lower() == '.zip':
        print(f"Extracting {input_path.name} …")
        extract_dir = tmp_dir / "extracted"
        extract_dir.mkdir()
        with zipfile.ZipFile(input_path, 'r') as z:
            z.extractall(extract_dir)
        one_files = sorted(extract_dir.rglob("*.one"))
        label = input_path.stem
        return one_files, label

    if input_path.is_dir():
        one_files = sorted(input_path.rglob("*.one"))
        label = input_path.name
        return one_files, label

    if input_path.suffix.lower() == '.one':
        return [input_path], input_path.stem

    print(f"ERROR: Input must be a .zip file, directory, or .one file. Got: {input_path}", file=sys.stderr)
    sys.exit(2)


# ── conversion ─────────────────────────────────────────────────────────────────

def convert_one_files(
    one_files: list[Path],
    html_dir: Path,
    include_recycle_bin: bool,
) -> tuple[list[Path], list[Path]]:
    """
    Run one2html on each .one file. Falls back to strings extraction on failure.
    Returns (succeeded, fallback_used).
    """
    SKIP_DIR = "OneNote_RecycleBin"

    filtered = []
    for f in one_files:
        if not include_recycle_bin and SKIP_DIR in str(f):
            continue
        # skip macOS resource fork files (._filename pattern)
        if f.name.startswith('._'):
            continue
        filtered.append(f)

    total = len(filtered)
    succeeded = []
    fallback_used = []

    print(f"\nConverting {total} .one file(s) to HTML …")

    for i, one_file in enumerate(filtered, 1):
        label = f"[{i}/{total}] {one_file.stem}"
        print(f"  {label}", end=" … ", flush=True)

        out_html = html_dir / f"{one_file.stem}.html"

        if out_html.exists():
            print("(cached)")
            succeeded.append(one_file)
            continue

        result = subprocess.run(
            ["one2html", "--input", str(one_file), "--output", str(html_dir)],
            capture_output=True, text=True
        )

        if result.returncode == 0 and out_html.exists():
            print("OK")
            succeeded.append(one_file)
        else:
            print("FAILED → fallback")
            fallback_used.append(one_file)

    return succeeded, fallback_used


# ── vault builder ──────────────────────────────────────────────────────────────

def build_vault(
    html_dir: Path,
    fallback_files: list[Path],
    vault_dir: Path,
    flat: bool,
) -> tuple[int, int]:
    """
    Convert HTML output + fallback files into the Obsidian vault.
    Returns (total_sections, total_pages).
    """
    vault_dir.mkdir(parents=True, exist_ok=True)
    total_sections = 0
    total_pages = 0

    print(f"\nBuilding vault at {vault_dir} …")

    for html_index in sorted(html_dir.glob("*.html")):
        section_name = html_index.stem
        section_dir = html_dir / section_name
        if not section_dir.is_dir():
            continue

        page_files = sorted(section_dir.glob("*.html"))
        if not page_files:
            continue

        pages = [parse_page_html(pf) for pf in page_files]
        total_sections += 1

        if len(pages) == 1 or flat:
            if len(pages) == 1:
                title, created, content_lines = pages[0]
                out_path = vault_dir / f"{clean_filename(section_name)}.md"
                text = build_frontmatter(title, created) + '\n'.join(content_lines)
                out_path.write_text(text, encoding='utf-8')
                total_pages += 1
            else:
                # flat mode: write all pages into vault root, prefixed with section name
                for title, created, content_lines in pages:
                    fname = clean_filename(f"{section_name} - {title}") or clean_filename(section_name)
                    out_path = vault_dir / f"{fname}.md"
                    counter = 1
                    while out_path.exists():
                        out_path = vault_dir / f"{fname} ({counter}).md"
                        counter += 1
                    text = build_frontmatter(title, created) + '\n'.join(content_lines)
                    out_path.write_text(text, encoding='utf-8')
                    total_pages += 1
        else:
            out_dir = vault_dir / clean_filename(section_name)
            out_dir.mkdir(exist_ok=True)
            for title, created, content_lines in pages:
                fname = clean_filename(title) or "Untitled"
                out_path = out_dir / f"{fname}.md"
                counter = 1
                while out_path.exists():
                    out_path = out_dir / f"{fname} ({counter}).md"
                    counter += 1
                text = build_frontmatter(title, created) + '\n'.join(content_lines)
                out_path.write_text(text, encoding='utf-8')
                total_pages += 1

    # fallback files
    for one_path in fallback_files:
        section_name = one_path.stem
        print(f"  Writing fallback: {section_name}")
        content = fallback_markdown(one_path)
        out_path = vault_dir / f"{clean_filename(section_name)}.md"
        out_path.write_text(content, encoding='utf-8')
        total_sections += 1
        total_pages += 1

    return total_sections, total_pages


# ── main ───────────────────────────────────────────────────────────────────────

def main():
    check_dependencies()

    parser = argparse.ArgumentParser(
        prog="onenote2obsidian",
        description="Convert OneNote .one files to an Obsidian-compatible markdown vault.",
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Path to a .zip file, a directory of .one files, or a single .one file",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=Path("./obsidian-vault"),
        metavar="DIR",
        help="Vault output directory (default: ./obsidian-vault/)",
    )
    parser.add_argument(
        "--include-recycle-bin",
        action="store_true",
        help="Also convert files inside OneNote_RecycleBin/ (skipped by default)",
    )
    parser.add_argument(
        "--flat",
        action="store_true",
        help="Write all pages as flat .md files with no subfolders",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  OneNote → Obsidian Converter")
    print("=" * 60)

    with tempfile.TemporaryDirectory(prefix="onenote2obsidian_") as tmp:
        tmp_dir = Path(tmp)
        html_dir = tmp_dir / "html"
        html_dir.mkdir()

        one_files, label = resolve_input(args.input, tmp_dir)

        if not one_files:
            print("ERROR: No .one files found in the provided input.", file=sys.stderr)
            sys.exit(2)

        print(f"Notebook: {label}")
        print(f"Found {len(one_files)} .one file(s)")

        succeeded, fallback_files = convert_one_files(
            one_files, html_dir, args.include_recycle_bin
        )

        sections, pages = build_vault(html_dir, fallback_files, args.output, args.flat)

    print()
    print("=" * 60)
    print("  Conversion complete!")
    print(f"  Vault:       {args.output.resolve()}")
    print(f"  Sections:    {sections}")
    print(f"  Pages:       {pages}")
    if fallback_files:
        print(f"  Fallbacks:   {len(fallback_files)} file(s) used strings extraction")
        for f in fallback_files:
            print(f"               - {f.name}")
    print("=" * 60)

    sys.exit(0 if not fallback_files else 1)


if __name__ == '__main__':
    main()
