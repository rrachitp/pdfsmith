"""Merge, split, reorder, rotate, delete and extract pages; images <-> PDF."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image

from .document import PDFIUM, open_pdfium, open_pike, render_page


@dataclass
class PageRef:
    """One output page: page ``index`` of ``path`` turned by ``rotation`` extra degrees."""

    path: Path
    index: int
    rotation: int = 0
    password: str = ""


def assemble(pages: list[PageRef], out: Path | str) -> Path:
    """Build a new PDF from pages of one or more files (handles merge, reorder, rotate, delete, extract)."""
    out = Path(out)
    dst = pikepdf.new()
    opened: dict[tuple[str, str], pikepdf.Pdf] = {}
    try:
        for ref in pages:
            key = (str(ref.path), ref.password)
            if key not in opened:
                opened[key] = open_pike(ref.path, ref.password)
            if hasattr(dst, "add_pages_from"):  # pikepdf >= 10: keeps form fields working in Acrobat
                dst.add_pages_from(opened[key], [ref.index])
            else:
                dst.pages.append(opened[key].pages[ref.index])
            if ref.rotation % 360:
                p = dst.pages[-1]
                p.rotate(ref.rotation % 360, relative=True)
        dst.save(str(out), object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True)
    finally:
        for pdf in opened.values():
            pdf.close()
        dst.close()
    return out


def all_pages(path: Path | str, password: str = "") -> list[PageRef]:
    doc = open_pdfium(path, password)
    with PDFIUM:
        n = len(doc)
        doc.close()
    return [PageRef(Path(path), i, 0, password) for i in range(n)]


def merge(paths: list[Path | str], out: Path | str) -> Path:
    return assemble([p for path in paths for p in all_pages(path)], out)


def parse_ranges(spec: str, n_pages: int) -> list[list[int]]:
    """'1-3, 5, 8-' -> [[0,1,2], [4], [7..n-1]] (1-based, inclusive, open ends allowed)."""
    groups = []
    for part in re.split(r"[;,]", spec):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else n_pages
        elif part.isdigit():
            a = b = int(part)
        else:
            raise ValueError(f"Bad page range: {part!r}")
        if not (1 <= a <= b <= n_pages):
            raise ValueError(f"Range {part!r} is outside 1-{n_pages}")
        groups.append(list(range(a - 1, b)))
    return groups


def split(path: Path | str, out_dir: Path | str, spec: str = "", every: int = 0) -> list[Path]:
    """Split by ranges ('1-3, 4-6') or into chunks of ``every`` pages (1 = one file per page)."""
    path, out_dir = Path(path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    refs = all_pages(path)
    n = len(refs)
    if every:
        groups = [list(range(i, min(n, i + every))) for i in range(0, n, every)]
    else:
        groups = parse_ranges(spec, n)
    outs = []
    for g in groups:
        name = f"{path.stem}_p{g[0] + 1}" + (f"-{g[-1] + 1}" if len(g) > 1 else "") + ".pdf"
        outs.append(assemble([refs[i] for i in g], out_dir / name))
    return outs


PAGE_SIZES = {"A4": (595.28, 841.89), "Letter": (612.0, 792.0)}


def images_to_pdf(images: list[Path | str], out: Path | str, page: str = "A4", margin_pt: float = 18,
                  quality: int = 85) -> Path:
    """One image per page, fitted and centred on A4/Letter, or ``page='fit'`` for page = image size at 150 dpi."""
    out = Path(out)
    pdf = pikepdf.new()
    for p in images:
        img = Image.open(p)
        img = img.convert("RGB") if img.mode not in ("RGB", "L") else img
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        w_px, h_px = img.size
        if page == "fit":
            pw, ph = w_px * 72 / 150, h_px * 72 / 150
            box = (0, 0, pw, ph)
        else:
            pw, ph = PAGE_SIZES[page]
            if w_px > h_px:  # landscape photos get a landscape page
                pw, ph = ph, pw
            s = min((pw - 2 * margin_pt) / w_px, (ph - 2 * margin_pt) / h_px)
            bw, bh = w_px * s, h_px * s
            box = ((pw - bw) / 2, (ph - bh) / 2, bw, bh)
        xobj = pikepdf.Stream(pdf, buf.getvalue())
        xobj.Type, xobj.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        xobj.Width, xobj.Height = w_px, h_px
        xobj.ColorSpace = pikepdf.Name.DeviceRGB if img.mode == "RGB" else pikepdf.Name.DeviceGray
        xobj.BitsPerComponent = 8
        xobj.Filter = pikepdf.Name.DCTDecode
        x, y, bw, bh = box
        content = f"q {bw:.3f} 0 0 {bh:.3f} {x:.3f} {y:.3f} cm /Im0 Do Q".encode()
        pg = pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, pw, ph],
                                Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=xobj)),
                                Contents=pikepdf.Stream(pdf, content))
        pdf.pages.append(pikepdf.Page(pg))
    pdf.save(str(out))
    pdf.close()
    return out


def pdf_to_images(path: Path | str, out_dir: Path | str, dpi: int = 150, fmt: str = "png",
                  pages: list[int] | None = None) -> list[Path]:
    path, out_dir = Path(path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = open_pdfium(path)
    outs = []
    try:
        for i in pages if pages is not None else range(len(doc)):
            img = render_page(path, i, dpi, doc=doc)
            p = out_dir / f"{path.stem}_p{i + 1}.{fmt}"
            img.save(p, quality=90) if fmt in ("jpg", "jpeg") else img.save(p)
            outs.append(p)
    finally:
        with PDFIUM:
            doc.close()
    return outs
