"""Opening, inspecting and rendering PDFs (pypdfium2 for pixels and text positions, pikepdf for structure)."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
from PIL import Image


# PDFium is not thread-safe: every call into it (open, render, text, close) must hold this lock. The UI renders
# previews on the main thread while tools run in worker threads, so without it the process can crash.
PDFIUM = threading.RLock()


class PasswordRequired(Exception):
    pass


@dataclass
class DocInfo:
    path: Path
    pages: int
    size_bytes: int
    encrypted: bool
    pdf_version: str
    title: str = ""
    author: str = ""
    producer: str = ""
    page_size_pt: tuple[float, float] = (0.0, 0.0)
    images: int = 0
    text_pages: int = 0
    form_fields: int = 0
    signatures: int = 0
    has_javascript: bool = False
    attachments: int = 0
    metadata: dict = field(default_factory=dict)


def page_images(page: pikepdf.Page) -> dict[str, pikepdf.Object]:
    """Image XObjects used directly by a page, by resource name."""
    res = page.obj.get("/Resources")
    xobjs = res.get("/XObject") if res is not None else None
    if xobjs is None:
        return {}
    return {str(k): v for k, v in xobjs.items() if v.get("/Subtype") == "/Image"}


def open_pike(path: Path | str, password: str = "") -> pikepdf.Pdf:
    try:
        return pikepdf.open(str(path), password=password)
    except pikepdf.PasswordError as e:
        raise PasswordRequired(str(path)) from e


def open_pdfium(path: Path | str, password: str = "") -> pdfium.PdfDocument:
    try:
        with PDFIUM:
            return pdfium.PdfDocument(str(path), password=password or None)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise PasswordRequired(str(path)) from e
        raise


def page_count(path: Path | str, password: str = "") -> int:
    doc = open_pdfium(path, password)
    with PDFIUM:
        try:
            return len(doc)
        finally:
            doc.close()


def render_page(path: Path | str, index: int, dpi: float = 100, password: str = "", doc=None) -> Image.Image:
    """Render one page to a PIL image (RGB) at ``dpi``."""
    own = doc is None
    doc = doc or open_pdfium(path, password)
    with PDFIUM:
        try:
            page = doc[index]
            img = page.render(scale=dpi / 72, may_draw_forms=True).to_pil().convert("RGB")
            page.close()
            return img
        finally:
            if own:
                doc.close()


def page_text(doc: pdfium.PdfDocument, index: int) -> str:
    with PDFIUM:
        page = doc[index]
        tp = page.get_textpage()
        try:
            return tp.get_text_range()
        finally:
            tp.close()
            page.close()


def extract_text(path: Path | str, password: str = "") -> list[str]:
    doc = open_pdfium(path, password)
    with PDFIUM:
        try:
            return [page_text(doc, i) for i in range(len(doc))]
        finally:
            doc.close()


def info(path: Path | str, password: str = "") -> DocInfo:
    path = Path(path)
    with open_pike(path, password) as pdf:
        meta = {}
        try:
            for k, v in (pdf.docinfo or {}).items():
                meta[str(k).lstrip("/")] = str(v)
        except Exception:
            pass
        images = sum(len(page_images(p)) for p in pdf.pages)
        fields = 0
        sigs = 0
        acro = pdf.Root.get("/AcroForm")
        if acro is not None and "/Fields" in acro:
            stack = list(acro.Fields)
            while stack:
                f = stack.pop()
                kids = f.get("/Kids")
                if kids is not None and any("/T" in k for k in kids):
                    stack.extend(kids)
                    continue
                fields += 1
                if f.get("/FT") == "/Sig":
                    sigs += 1
        names = pdf.Root.get("/Names")
        js = bool(names is not None and "/JavaScript" in names) or "/OpenAction" in pdf.Root
        att = len(pdf.attachments)
        w, h = (float(x) for x in pdf.pages[0].mediabox[2:]) if len(pdf.pages) else (0.0, 0.0)
        enc = pdf.is_encrypted
        version = pdf.pdf_version
        n = len(pdf.pages)
    doc = open_pdfium(path, password)
    with PDFIUM:
        try:
            text_pages = sum(1 for i in range(len(doc)) if len(page_text(doc, i).strip()) > 20)
        finally:
            doc.close()
    return DocInfo(path, n, path.stat().st_size, enc, version, meta.get("Title", ""), meta.get("Author", ""),
                   meta.get("Producer", ""), (w, h), images, text_pages, fields, sigs, js, att, meta)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
