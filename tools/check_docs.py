# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Verify internal HTML links and fragments after a strict docs build."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fragments = set()
        self.references = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.fragments.add(attrs["id"])
        for key in ("href", "src"):
            if attrs.get(key):
                self.references.append(attrs[key])


def main():
    repo = Path(__file__).resolve().parents[1]
    site = repo / "site"
    if not (site / "index.html").is_file():
        raise SystemExit("Run mkdocs build --strict --clean first")
    pages = {}
    for path in site.rglob("*.html"):
        page = Page()
        page.feed(path.read_text(encoding="utf-8"))
        pages[path] = page
    links = fragments = 0
    for path, page in pages.items():
        for ref in page.references:
            url = urlsplit(ref)
            if url.scheme or url.netloc:
                continue
            relative = unquote(url.path)
            if relative.startswith("/"):
                target = site / relative.lstrip("/")
            else:
                target = path.parent / relative if relative else path
            target = target.resolve()
            if target.is_dir():
                target /= "index.html"
            if not target.is_file() or not target.is_relative_to(site):
                raise SystemExit(f"Missing or external file in {path.name}: {ref}")
            if url.fragment and target in pages:
                if unquote(url.fragment) not in pages[target].fragments:
                    raise SystemExit(f"Missing fragment in {path.name}: {ref}")
                fragments += 1
            links += 1
    print(
        f"Verified {len(pages)} HTML pages, {links} local links and assets and {fragments} fragments."
    )


if __name__ == "__main__":
    main()
