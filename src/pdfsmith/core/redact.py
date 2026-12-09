"""True redaction: find sensitive text, black it out, and make sure it is really gone.

Drawing a black box over text (what many tools do) leaves the text in the file: anyone can select or copy it.
PDFSmith instead **rasterises every page that has a redaction**: the page is rendered to pixels, the boxes are
painted in, and the page is replaced by that image, so no text, vector or hidden layer survives underneath.
Pages without redactions are kept untouched (still sharp and searchable). Optionally the redacted pages are
OCR'd again so the remaining text stays searchable. After saving, the output is searched again and the report
lists anything that could still be found.

Patterns include Indian identifiers: Aadhaar (12 digits, Verhoeff check), PAN, IFSC, phone numbers, plus
emails and card numbers (Luhn check).
"""
from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
from PIL import ImageDraw

from .document import PDFIUM, open_pdfium, open_pike, render_page

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points, origin bottom-left


# ---------------------------------------------------------------- checksums

_VERHOEFF_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
               [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
               [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
               [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_VERHOEFF_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
               [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
               [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


@dataclass
class Pattern:
    label: str
    regex: re.Pattern
    check: Callable[[str], bool] | None = None


PATTERNS: dict[str, Pattern] = {
    "email": Pattern("Email addresses", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    "phone": Pattern("Phone numbers", re.compile(r"(?<![\w\d])(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")),
    "aadhaar": Pattern("Aadhaar numbers", re.compile(r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)"),
                       lambda s: verhoeff_ok(re.sub(r"\D", "", s))),
    # OCR often glues the label to the number ("PANABCPE1234F"), so allow "PAN" right before it
    "pan": Pattern("PAN numbers", re.compile(r"(?:(?<=PAN)|(?<![A-Za-z0-9]))[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b")),
    "ifsc": Pattern("IFSC codes", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    "card": Pattern("Card numbers", re.compile(r"(?<!\d)[2-6]\d{3}(?:[ -]?\d{4}){2}[ -]?\d{3,4}(?!\d)"),
                    lambda s: luhn_ok(re.sub(r"\D", "", s))),
    "account": Pattern("Bank account numbers", re.compile(
        r"(?i)(?<=account )(?:no\.? |number )?\d{9,18}\b|(?<=a/c )(?:no\.? )?\d{9,18}\b")),
}


@dataclass
class Match:
    page: int
    text: str
    kind: str
    rects: list[Rect]


@dataclass
class RedactReport:
    pages_redacted: list[int]
    boxes: int
    remaining: list[str] = field(default_factory=list)   # searched-for strings still found after redaction
    verified: bool = True


def _line_rects(tp, start: int, length: int) -> list[Rect]:
    """Character boxes for text[start:start+length], merged into one rectangle per line."""
    rects: list[list[float]] = []
    for i in range(start, start + length):
        l, b, r, t = tp.get_charbox(i)
        if r - l <= 0 and t - b <= 0:
            continue  # spaces / generated characters have no box
        if rects and abs(rects[-1][1] - b) < (t - b) * 0.6 and l >= rects[-1][0] - 2:
            rects[-1][2] = max(rects[-1][2], r)
            rects[-1][1] = min(rects[-1][1], b)
            rects[-1][3] = max(rects[-1][3], t)
        else:
            rects.append([l, b, r, t])
    pad = 1.0
    return [(x0 - pad, y0 - pad, x1 + pad, y1 + pad) for x0, y0, x1, y1 in rects]


def find(path: Path | str, query: str = "", kinds: list[str] | None = None, regex: bool = False,
         case: bool = False, password: str = "") -> list[Match]:
    """Find text to redact: a literal string / regex and/or built-in pattern kinds."""
    doc = open_pdfium(path, password)
    out: list[Match] = []
    lock = PDFIUM
    lock.acquire()
    try:
        for pi in range(len(doc)):
            page = doc[pi]
            tp = page.get_textpage()
            text = tp.get_text_range()
            specs: list[tuple[str, re.Pattern, Callable | None]] = []
            if query:
                flags = 0 if case else re.I
                specs.append(("search", re.compile(query if regex else re.escape(query), flags), None))
            for k in kinds or []:
                specs.append((k, PATTERNS[k].regex, PATTERNS[k].check))
            for kind, rx, check in specs:
                for m in rx.finditer(text):
                    if check and not check(m.group(0)):
                        continue
                    rects = _line_rects(tp, m.start(), m.end() - m.start())
                    if rects:
                        out.append(Match(pi, m.group(0), kind, rects))
            tp.close()
            page.close()
    finally:
        doc.close()
        lock.release()
    return out


def apply(src: Path | str, out: Path | str, boxes: dict[int, list[Rect]], dpi: int = 200,
          searchable: bool = False, scrub_metadata: bool = True, check_terms: list[str] | None = None,
          password: str = "", progress: Callable[[int, int, str], None] | None = None) -> RedactReport:
    """Rasterise pages that have boxes, paint the boxes black, write ``out`` and verify."""
    src, out = Path(src), Path(out)
    pages = sorted(p for p, rs in boxes.items() if rs)
    doc = open_pdfium(src, password)
    images = {}
    try:
        for k, pi in enumerate(pages):
            if progress:
                progress(k, len(pages), f"Redacting page {pi + 1}")
            img = render_page(src, pi, dpi, doc=doc)
            with PDFIUM:
                page = doc[pi]
                w_pt, h_pt = page.get_size()
                page.close()
            sx, sy = img.width / w_pt, img.height / h_pt
            draw = ImageDraw.Draw(img)
            for x0, y0, x1, y1 in boxes[pi]:
                draw.rectangle([x0 * sx, (h_pt - y1) * sy, x1 * sx, (h_pt - y0) * sy], fill="black")
            images[pi] = (img, w_pt, h_pt)
    finally:
        with PDFIUM:
            doc.close()
    with open_pike(src, password) as pdf:
        for pi, (img, w_pt, h_pt) in images.items():
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=88)
            xobj = pikepdf.Stream(pdf, buf.getvalue())
            xobj.Type, xobj.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
            xobj.Width, xobj.Height = img.width, img.height
            xobj.ColorSpace, xobj.BitsPerComponent, xobj.Filter = pikepdf.Name.DeviceRGB, 8, pikepdf.Name.DCTDecode
            new = pikepdf.Dictionary(
                Type=pikepdf.Name.Page, MediaBox=[0, 0, w_pt, h_pt],
                Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=xobj)),
                Contents=pikepdf.Stream(pdf, f"q {w_pt:.3f} 0 0 {h_pt:.3f} 0 0 cm /Im0 Do Q".encode()))
            # PDFium renders the *visible* page (rotation and crop applied), so the new page needs neither
            pdf.pages[pi] = pikepdf.Page(new)
        if scrub_metadata:
            _scrub(pdf)
        pdf.remove_unreferenced_resources()
        pdf.save(str(out), compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    if searchable and pages:
        from .ocr import ocr_pdf

        tmp = out.with_suffix(".ocr.tmp.pdf")
        ocr_pdf(out, tmp, dpi=dpi)
        tmp.replace(out)
    rep = RedactReport(pages, sum(len(boxes[p]) for p in pages))
    if check_terms:
        from .document import extract_text

        text = "\n".join(extract_text(out)).lower()
        squashed = re.sub(r"\s+", "", text)
        rep.remaining = [t for t in check_terms if t.lower() in text or re.sub(r"\s+", "", t.lower()) in squashed]
        rep.verified = not rep.remaining
    return rep


def _scrub(pdf: pikepdf.Pdf) -> None:
    """Remove document metadata that often leaks names and edit history."""
    if "/Metadata" in pdf.Root:
        del pdf.Root.Metadata
    for k in list(pdf.docinfo.keys()):
        del pdf.docinfo[k]
