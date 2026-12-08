"""OCR: make scanned PDFs searchable and selectable.

Pages are rendered with PDFium, read with RapidOCR (PP-OCR models on ONNX Runtime; the models ship inside the
pip package, so there is nothing to download) and an **invisible text layer** is written on top of the original
page (text render mode 3, horizontally scaled to each detected line), the same trick ocrmypdf uses. The
scan itself is not touched, so quality and size stay the same apart from the small text layer.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pikepdf

from .document import PDFIUM, open_pdfium, open_pike, page_text, render_page


@dataclass
class OcrLine:
    text: str
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in image pixels (top-left origin)
    score: float


@dataclass
class OcrReport:
    pages_total: int
    pages_ocrd: list[int] = field(default_factory=list)
    pages_skipped: list[int] = field(default_factory=list)
    lines: int = 0
    words: int = 0
    seconds: float = 0.0
    text: dict[int, str] = field(default_factory=dict)


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def ocr_image(img) -> list[OcrLine]:
    res, _ = _engine()(np.asarray(img.convert("RGB")))
    out = []
    for box, text, score in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        if text.strip():
            out.append(OcrLine(text.strip(), (min(xs), min(ys), max(xs), max(ys)), float(score)))
    return out


def _pdf_string(text: str) -> bytes:
    """Encode for a standard-14 font (WinAnsi); characters outside Latin-1 become '?'."""
    raw = text.encode("cp1252", errors="replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def text_layer(lines: list[OcrLine], img_size: tuple[int, int], page_box: tuple[float, float, float, float],
               font: str = "/PdfSmithOcr") -> bytes:
    """Content stream drawing ``lines`` invisibly at their positions on a page with ``page_box`` (x0, y0, x1, y1)."""
    iw, ih = img_size
    x0, y0, x1, y1 = page_box
    sx, sy = (x1 - x0) / iw, (y1 - y0) / ih
    ops = [b"q", b"BT", b"3 Tr"]
    for ln in lines:
        bx0, by0, bx1, by1 = ln.box
        h = max(1.0, (by1 - by0) * sy)
        size = h * 0.85
        w = (bx1 - bx0) * sx
        approx = 0.5 * size * max(1, len(ln.text))  # Helvetica averages ~0.5 em per character
        tz = max(10.0, min(500.0, 100.0 * w / approx))
        x = x0 + bx0 * sx
        y = y1 - by1 * sy + h * 0.15
        ops.append(f"{font} {size:.2f} Tf {tz:.1f} Tz 1 0 0 1 {x:.2f} {y:.2f} Tm".encode() + b" " + _pdf_string(ln.text)
                   + b" Tj")
    ops += [b"ET", b"Q"]
    return b"\n".join(ops)


def ocr_pdf(src: Path | str, out: Path | str, dpi: int = 300, force: bool = False, password: str = "",
            progress: Callable[[int, int, str], None] | None = None, stop: threading.Event | None = None,
            engine: Callable | None = None) -> OcrReport:
    """Add a text layer to every page without real text (or every page with ``force``)."""
    import time

    t0 = time.perf_counter()
    src, out = Path(src), Path(out)
    reader = engine or ocr_image
    doc = open_pdfium(src, password)
    n = len(doc)
    rep = OcrReport(n)
    layers: dict[int, tuple[list[OcrLine], tuple[int, int]]] = {}
    try:
        for i in range(n):
            if stop is not None and stop.is_set():
                break
            if progress:
                progress(i, n, f"Page {i + 1}/{n}")
            if not force and len(page_text(doc, i).strip()) > 20:
                rep.pages_skipped.append(i)
                continue
            img = render_page(src, i, dpi, doc=doc)
            lines = reader(img)
            layers[i] = (lines, img.size)
            rep.pages_ocrd.append(i)
            rep.lines += len(lines)
            rep.words += sum(len(ln.text.split()) for ln in lines)
            rep.text[i] = "\n".join(ln.text for ln in lines)
    finally:
        with PDFIUM:
            doc.close()
    with open_pike(src, password) as pdf:
        font = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica,
                                  Encoding=pikepdf.Name.WinAnsiEncoding)
        font_ref = pdf.make_indirect(font)
        for i, (lines, size) in layers.items():
            if not lines:
                continue
            page = pdf.pages[i]
            box = tuple(float(v) for v in (page.cropbox if "/CropBox" in page.obj else page.mediabox))
            rot = int(page.obj.get("/Rotate", 0)) % 360
            if rot in (90, 270):  # the render is rotated; map back into unrotated page space
                lines = [_unrotate(ln, size, rot) for ln in lines]
                size = (size[1], size[0])
            page.add_resource(font_ref, pikepdf.Name.Font, pikepdf.Name("/PdfSmithOcr"), replace_existing=True)
            page.contents_add(pikepdf.Stream(pdf, text_layer(lines, size, box)), prepend=False)
        pdf.save(str(out), compress_streams=True)
    rep.seconds = round(time.perf_counter() - t0, 2)
    return rep


def _unrotate(ln: OcrLine, size: tuple[int, int], rot: int) -> OcrLine:
    w, h = size
    x0, y0, x1, y1 = ln.box
    if rot == 90:   # page shown turned clockwise: unrotated x = y, y = w - x
        box = (y0, w - x1, y1, w - x0)
    else:           # 270
        box = (h - y1, x0, h - y0, x1)
    return OcrLine(ln.text, box, ln.score)
