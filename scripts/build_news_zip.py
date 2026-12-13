"""
build_news_zip.py — builds news.zip from the news/ folder.

Usage:
    python scripts/build_news_zip.py [--news-dir news] [--out news.zip]

Every language folder of news/ (es, en, fr, pt...) has a news.json that points, with a relative
html_url, to ONE html file in the same folder. The ZIP holds, for each language, that news.json and
the html it points to, and nothing else (the other html files of the folder are older news or drafts):

    news.zip
      es/news.json
      es/2026-12-Beta.html
      en/news.json
      en/2026-12-Beta.html
      ...

The ZIP is deterministic (sorted entries, fixed timestamps), so building it twice from the same files
gives the same bytes. It fails, without writing anything, if a news.json is not valid or the html it
points to is missing. The "Release news" workflow runs it and publishes the ZIP; the Plesk script
scripts/deploy/plesk-sync-news.php copies it into files/news/ on the server.
"""

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

LANG_RE = re.compile(r"^[a-z]{2}$")
HTML_RE = re.compile(r"^[A-Za-z0-9._-]+\.html?$")
FIXED_TIME = (2020, 1, 1, 0, 0, 0)
MAX_FILE = 2 * 1024 * 1024


def collect(news_dir: Path):
    """Return [(language, news.json path, html path, data)] or raise ValueError."""
    items = []
    for folder in sorted(p for p in news_dir.iterdir() if p.is_dir()):
        if not LANG_RE.match(folder.name):
            continue  # old/, drafts, anything that is not a language folder
        json_path = folder / "news.json"
        if not json_path.is_file():
            print(f"  warning: {folder.name}/ has no news.json, skipped")
            continue
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{folder.name}/news.json is not valid JSON: {exc}")
        if not isinstance(data, dict):
            raise ValueError(f"{folder.name}/news.json is not a JSON object")
        for key in ("id", "title", "html_url"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                raise ValueError(f"{folder.name}/news.json: '{key}' is missing or empty")
        if not HTML_RE.match(data["html_url"]):
            raise ValueError(
                f"{folder.name}/news.json: html_url '{data['html_url']}' must be the name of an html file "
                "in the same folder (no path, no URL)"
            )
        html_path = folder / data["html_url"]
        if not html_path.is_file() or html_path.stat().st_size == 0:
            raise ValueError(f"{folder.name}/news.json points to {data['html_url']}, which is missing or empty")
        for path in (json_path, html_path):
            if path.stat().st_size > MAX_FILE:
                raise ValueError(f"{folder.name}/{path.name} is larger than {MAX_FILE // 1024} KB")
        items.append((folder.name, json_path, html_path, data))
    if not items:
        raise ValueError(f"no language folder with a news.json found in {news_dir}")
    return items


def build(items, out: Path):
    entries = []
    for lang, json_path, html_path, _ in items:
        entries.append((f"{lang}/news.json", json_path))
        entries.append((f"{lang}/{html_path.name}", html_path))
    entries.sort()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, path in entries:
            info = zipfile.ZipInfo(arcname, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    return [name for name, _ in entries]


def main():
    sys.stdout.reconfigure(errors="replace")  # titles have non-ASCII characters, some consoles cannot print them
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--news-dir", default="news", type=Path)
    parser.add_argument("--out", default="news.zip", type=Path)
    args = parser.parse_args()
    if not args.news_dir.is_dir():
        print(f"error: {args.news_dir} is not a folder")
        return 1
    try:
        items = collect(args.news_dir)
    except ValueError as exc:
        print(f"error: {exc}")
        return 1
    names = build(items, args.out)
    for lang, _, html_path, data in items:
        print(f"  {lang}: id={data['id']!r}  html={html_path.name}  title={data['title']!r}")
    print(f"{args.out}: {len(names)} files, {args.out.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
