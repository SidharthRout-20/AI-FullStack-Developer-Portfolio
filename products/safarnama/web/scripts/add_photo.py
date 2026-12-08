"""Add destination photos from Wikimedia Commons: the lead image of a landmark's Wikipedia article, only if Commons
lists it under a free licence (CC0, public domain, CC BY, CC BY-SA, Free Art License). Saves an 800x600 WebP to src/assets/destinations
and prints the photos.js entries (author, licence, source page) to paste in after a person has looked at each photo.

    python scripts/add_photo.py "Delhi=India Gate" "Prague=Charles Bridge"

Needs Pillow and httpx. Nothing about the person running it is sent; requests identify the tool, as Wikimedia asks.
"""

from __future__ import annotations

import io
import json
import re
import sys
from html import unescape
from pathlib import Path

import httpx
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "src" / "assets" / "destinations"
UA = "SafarnaamaPhotos/1.0 (https://www.mediawiki.org/wiki/API:Etiquette; destination photo credits) urllib"
FREE = re.compile(r"^(CC0|Public domain|PD|CC BY(-SA)? \d\.\d|FAL)", re.I)  # FAL: Free Art License (attribution)


def get(url: str, params: dict[str, str] | None = None) -> bytes:
    r = httpx.get(url, params=params, headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return r.content


def lead_image(article: str) -> str | None:
    d = json.loads(get("https://en.wikipedia.org/w/api.php", {"action": "query", "prop": "pageimages",
                                                               "piprop": "name", "titles": article, "redirects": "1",
                                                               "format": "json"}))  # fmt: skip
    page = next(iter(d["query"]["pages"].values()))
    return page.get("pageimage")


def commons_info(file: str) -> dict[str, str] | None:
    d = json.loads(get("https://commons.wikimedia.org/w/api.php", {"action": "query", "titles": f"File:{file}",
                                                                    "prop": "imageinfo", "iiprop": "url|extmetadata",
                                                                    "iiurlwidth": "1400", "format": "json"}))  # fmt: skip
    page = next(iter(d["query"]["pages"].values()))
    if "imageinfo" not in page:
        return None  # not on Commons (e.g. a non-free local file on Wikipedia): never used
    info = page["imageinfo"][0]
    meta = info.get("extmetadata") or {}
    lic = unescape((meta.get("LicenseShortName") or {}).get("value", "")).strip()
    artist = re.sub(r"<[^>]+>", "", unescape((meta.get("Artist") or {}).get("value", ""))).strip()
    return {"license": lic, "author": re.sub(r"\s+", " ", artist)[:80], "thumb": info.get("thumburl") or info["url"],
            "source": info["descriptionurl"]}  # fmt: skip


def save(img_bytes: bytes, name: str) -> Path:
    im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    w, h = im.size
    tw, th = (w, round(w * 3 / 4)) if w * 3 / 4 <= h else (round(h * 4 / 3), h)  # centre crop to 4:3
    left, top = (w - tw) // 2, (h - th) // 2
    im = im.crop((left, top, left + tw, top + th)).resize((800, 600), Image.LANCZOS)
    path = OUT / f"{name}.webp"
    im.save(path, "WEBP", quality=78, method=6)
    return path


def slug(city: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", city.lower().replace("é", "e")).strip("-")


def main(pairs: list[str]) -> int:
    entries = {}
    for pair in pairs:
        city, article = pair.split("=", 1)
        file = lead_image(article)
        info = commons_info(file) if file else None
        if not info or not FREE.match(info["license"]):
            print(f"SKIP {city}: {article} -> {file} ({info and info['license']})", file=sys.stderr)
            continue
        path = save(get(info["thumb"]), slug(city))
        entries[city] = {"src": path.name, "landmark": article, "author": info["author"] or "Unknown author",
                         "license": info["license"], "source": info["source"]}  # fmt: skip
        print(f"OK   {city}: {article} · {info['license']} · {info['author']} · {path.stat().st_size // 1024} KB",
              file=sys.stderr)  # fmt: skip
    print(json.dumps(entries, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
