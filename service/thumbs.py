"""Small picker thumbnails next to the full route pictures (Spree RTL device test, Dec 21, 2026: the app's route picker
loaded every full 1080 px PNG, ~1 MB each, ~23 MB for the catalogue).

thumb/<id>.png is the route's png/<id>.png scaled to THUMB_WIDTH px wide (same aspect), and routes.json gets a
"thumb" URL next to "png" (which stays: the full view uses it). Run after anything that writes png/ or routes.json:

    uv run -q --with pillow python3 service/thumbs.py [repo dir]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

THUMB_WIDTH = 360


def thumb_url(png_url: str) -> str:
    """The thumbnail's URL for a route's png URL: .../png/<id>.png -> .../thumb/<id>.png."""
    head, sep, name = png_url.rpartition("/png/")
    if not sep:
        raise ValueError(f"not a png/ URL: {png_url}")
    return f"{head}/thumb/{name}"


def make_thumb(png: Path, out: Path, width: int = THUMB_WIDTH) -> None:
    """Writes [png] scaled to [width] px wide, same aspect, as an optimised palette PNG."""
    from PIL import Image

    with Image.open(png) as im:
        h = max(1, round(im.height * width / im.width))
        small = im.convert("RGB").resize((width, h), Image.LANCZOS)
    out.parent.mkdir(parents=True, exist_ok=True)
    small.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(out, optimize=True)


def update(repo: Path) -> list[tuple[str, int]]:
    """Thumbnails for every route with a png, routes.json's "thumb" fields to match. Returns (id, bytes) per thumb."""
    path = repo / "routes.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    done = []
    for r in data.get("routes", []):
        png = r.get("png")
        if not png:
            r.pop("thumb", None)
            continue
        src = repo / "png" / png.rpartition("/png/")[2]
        out = repo / "thumb" / src.name
        if not src.exists():
            raise FileNotFoundError(src)
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            make_thumb(src, out)
        # the key right after "png", so the entry reads gpx, png, thumb
        items = list(r.items())
        r.clear()
        for k, v in items:
            if k == "thumb":
                continue
            r[k] = v
            if k == "png":
                r["thumb"] = thumb_url(png)
        done.append((str(r["id"]), out.stat().st_size))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return done


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
    for rid, size in update(root):
        print(f"{rid}: {size // 1024} KB")
