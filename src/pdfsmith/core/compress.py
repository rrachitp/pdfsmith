"""Make PDFs smaller: downsample and re-encode images, de-duplicate them, pack objects into streams.

Images dominate the size of scanned and photo-heavy PDFs. For each image we estimate its effective resolution
from the page width (assuming it spans the page, which is exact for scans and conservative for smaller
pictures: those really have a *higher* resolution, so they are downsampled less than they could be).
Images above the preset's target DPI are resized, and colour/grey images are re-encoded as JPEG. A new
version is only kept if it is actually smaller. 1-bit images (fax/JBIG2 scans), palettes and images with
unusual colour spaces are left alone, so nothing is ever damaged.
"""
from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
from PIL import Image

from .document import open_pike, page_images

PRESETS = {
    "screen": {"dpi": 96, "quality": 55, "label": "Smallest (screen, 96 dpi)"},
    "ebook": {"dpi": 150, "quality": 70, "label": "Balanced (150 dpi)"},
    "print": {"dpi": 220, "quality": 82, "label": "High quality (print, 220 dpi)"},
    "lossless": {"dpi": 0, "quality": 0, "label": "Lossless (structure only)"},
}


@dataclass
class CompressReport:
    before: int
    after: int
    images_total: int = 0
    images_recompressed: int = 0
    images_deduplicated: int = 0
    skipped: dict[str, int] = field(default_factory=dict)

    @property
    def saved_pct(self) -> float:
        return 100.0 * (1 - self.after / self.before) if self.before else 0.0


def _skip(rep: CompressReport, why: str) -> None:
    rep.skipped[why] = rep.skipped.get(why, 0) + 1


def compress(src: Path | str, out: Path | str, preset: str = "ebook", password: str = "",
             progress: Callable[[int, int, str], None] | None = None) -> CompressReport:
    src, out = Path(src), Path(out)
    cfg = PRESETS[preset]
    rep = CompressReport(src.stat().st_size, 0)
    seen: dict[str, pikepdf.Object] = {}
    done: set[tuple[int, int]] = set()
    with open_pike(src, password) as pdf:
        n = len(pdf.pages)
        for pi, page in enumerate(pdf.pages):
            if progress:
                progress(pi, n, f"Page {pi + 1}/{n}")
            page_w_in = float(page.mediabox[2] - page.mediabox[0]) / 72 or 8.27
            for name, raw in list(page_images(page).items()):
                key = raw.objgen
                if key in done:
                    continue
                done.add(key)
                rep.images_total += 1
                # identical image bytes used under different objects -> keep one copy
                digest = hashlib.sha1(raw.read_raw_bytes()).hexdigest()
                if digest in seen and seen[digest].objgen != key:
                    page.Resources.XObject[name] = seen[digest]
                    rep.images_deduplicated += 1
                    continue
                seen[digest] = raw
                if preset == "lossless":
                    continue
                try:
                    pimg = pikepdf.PdfImage(raw)
                except Exception:
                    _skip(rep, "unreadable")
                    continue
                if pimg.bits_per_component == 1:
                    _skip(rep, "1-bit")
                    continue
                if pimg.indexed or pimg.colorspace not in ("/DeviceRGB", "/DeviceGray", None):
                    _skip(rep, "colour space")
                    continue
                try:
                    img = pimg.as_pil_image()
                except Exception:
                    _skip(rep, "decode")
                    continue
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                eff_dpi = img.width / page_w_in
                if eff_dpi > cfg["dpi"] * 1.1:
                    s = cfg["dpi"] / eff_dpi
                    img = img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=cfg["quality"], optimize=True, progressive=True)
                data = buf.getvalue()
                if len(data) >= len(raw.read_raw_bytes()) * 0.95:
                    _skip(rep, "already small")
                    continue
                raw.write(data, filter=pikepdf.Name.DCTDecode)
                raw.Width, raw.Height = img.width, img.height
                raw.ColorSpace = pikepdf.Name.DeviceRGB if img.mode == "RGB" else pikepdf.Name.DeviceGray
                raw.BitsPerComponent = 8
                for k in ("/DecodeParms", "/Decode"):
                    if k in raw:
                        del raw[k]
                rep.images_recompressed += 1
        pdf.remove_unreferenced_resources()
        pdf.save(str(out), compress_streams=True, recompress_flate=True,
                 object_stream_mode=pikepdf.ObjectStreamMode.generate, linearize=False)
    rep.after = out.stat().st_size
    if rep.after >= rep.before:  # never hand back a bigger file
        out.write_bytes(src.read_bytes())
        rep.after = rep.before
    return rep
