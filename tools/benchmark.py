"""Measure the numbers in the README on the sample files.

    python tools/make_samples.py samples
    python tools/benchmark.py samples [--out eval/results.json]
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))


def word_error_rate(ref: str, hyp: str) -> float:
    r = re.findall(r"[\w.,-]+", ref.lower())
    h = re.findall(r"[\w.,-]+", hyp.lower())
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


def main() -> int:
    import pikepdf

    from make_samples import SCAN_PAGES
    from pdfsmith.core import compress, document, ocr, redact

    samples = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ROOT / "samples")
    out_json = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else None
    tmp = Path(tempfile.mkdtemp())
    res: dict = {}

    scan = samples / "scanned-letter.pdf"
    res["compress"] = {}
    for preset in compress.PRESETS:
        r = compress.compress(scan, tmp / f"c_{preset}.pdf", preset)
        res["compress"][preset] = {"before": r.before, "after": r.after, "saved_pct": round(r.saved_pct, 1)}

    res["ocr"] = {}
    for dpi in (200, 300):
        t0 = time.perf_counter()
        rep = ocr.ocr_pdf(scan, tmp / f"ocr{dpi}.pdf", dpi=dpi)
        secs = time.perf_counter() - t0
        text = document.extract_text(tmp / f"ocr{dpi}.pdf")
        wers = [word_error_rate(" ".join(lines), text[i]) for i, lines in enumerate(SCAN_PAGES)]
        res["ocr"][str(dpi)] = {"pages": len(rep.pages_ocrd), "words": rep.words,
                                "seconds_per_page": round(secs / len(SCAN_PAGES), 2),
                                "word_error_rate": round(sum(wers) / len(wers), 4)}

    lease = samples / "rent-agreement.pdf"
    ms = redact.find(lease, kinds=list(redact.PATTERNS))
    terms = sorted({m.text for m in ms})
    boxes: dict[int, list] = {}
    for m in ms:
        boxes.setdefault(m.page, []).extend(m.rects)
    naive = tmp / "naive.pdf"
    with pikepdf.open(lease) as pdf:
        for pg, rects in boxes.items():
            ops = " ".join(f"{x0} {y0} {x1 - x0} {y1 - y0} re" for x0, y0, x1, y1 in rects)
            pdf.pages[pg].contents_add(pikepdf.Stream(pdf, f"q 0 g {ops} f Q".encode()), prepend=False)
        pdf.save(naive)
    naive_text = "\n".join(document.extract_text(naive))
    r = redact.apply(lease, tmp / "red.pdf", boxes, check_terms=terms)
    res["redact"] = {"items_found": len(terms), "kinds": sorted({m.kind for m in ms}),
                     "still_extractable_after_black_box_overlay": sum(t in naive_text for t in terms),
                     "still_extractable_after_pdfsmith": len(r.remaining)}
    print(json.dumps(res, indent=2))
    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
