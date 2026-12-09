# PDFSmith: the PDF toolkit that never uploads your files

PDFSmith is a Windows desktop app for everyday PDF jobs: **merge and reorder, compress, OCR scans, redact for real, fill forms, sign (by hand or digitally) and password-protect**. Everything runs on your computer, so your ID cards, bank statements and contracts never leave your PC, unlike online PDF websites.

![CI](https://github.com/rrachitp/pdfsmith/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

| Organize: merge, reorder, rotate (light) | Redact personal data (dark) |
|---|---|
| ![organize](docs/screenshots/organize.png) | ![redact](docs/screenshots/redact.png) |
| **Fill forms and sign (light)** | **Compress a scan (dark)** |
| ![sign](docs/screenshots/sign.png) | ![compress](docs/screenshots/compress.png) |

## Features

| | |
|---|---|
| **Organize** | Combine PDFs and images (PNG, JPG, WEBP…), drag pages into order, rotate, delete, extract selected pages, split by ranges (`1-3, 4-, 7`) or every N pages, and export pages as PNG. Form fields survive merging |
| **Compress** | Four presets (96 / 150 / 220 dpi, or lossless). Images are downsampled and re-encoded as JPEG, duplicate images are stored once, and objects are packed into streams. A result that would be bigger is never kept |
| **OCR** | Makes scans searchable with RapidOCR (PP-OCR on ONNX Runtime, with the models inside the pip package). An invisible text layer is placed over each scanned line, and pages that already have text are skipped |
| **True redaction** | Mark areas by dragging, by search (plain text or regex), or with **personal-data presets**: Aadhaar (Verhoeff checksum), PAN, IFSC, Indian mobile numbers, email, card numbers (Luhn), bank accounts. Marked pages are **flattened to pixels**, metadata is scrubbed, and the output is **searched again to verify** nothing is left |
| **Sign & Fill** | Fill AcroForm fields (and optionally flatten them). Draw, type or import a handwritten signature and click to place it. **Digitally sign** with a `.pfx` certificate (PAdES via pyHanko), or create your own self-signed certificate. Verify existing signatures and detect tampering |
| **Protect & clean** | AES-256 passwords with print/copy/edit permissions, unlock, edit metadata, and strip JavaScript, auto-run actions, embedded files and hidden author information |
| **Safe by default** | Results are always saved as new files (`report_compressed.pdf`, then `report_compressed (2).pdf`…), and the original is never modified |
| **Desktop UI** | PySide6 with Material You dynamic colour: light, dark or system mode, 12 accents, a custom accent or **your Windows accent colour**, and a title bar that follows the theme |

## Why "true" redaction matters

Most quick redaction methods draw a black rectangle **on top of** the text. The text is still in the file, and anyone can select it or run a text extractor. On the sample rent agreement, `tools/benchmark.py` does it both ways:

| Method | Sensitive items marked | Still extractable afterwards |
|---|---|---|
| Black box drawn over the text | 9 | **9 of 9** |
| **PDFSmith** (rasterise marked pages, paint the boxes in, scrub metadata) | 9 | **0 of 9** (verified automatically) |

Pages without redactions are left exactly as they were, so they stay sharp and searchable. You can also re-OCR the redacted pages, so the text that was *not* redacted stays searchable.

## Architecture

```mermaid
flowchart LR
    UI[PySide6 UI<br/>PdfView with overlays] --> W[Worker threads]
    W --> ORG[organize.py<br/>assemble · split · images]
    W --> CMP[compress.py<br/>downsample · JPEG · dedupe]
    W --> OCR[ocr.py<br/>render → RapidOCR → invisible text]
    W --> RED[redact.py<br/>find → rasterise → verify]
    W --> SIG[sign.py<br/>stamp · pyHanko · forms]
    W --> SEC[security.py<br/>AES-256 · metadata · sanitise]
    ORG & CMP & OCR & RED & SIG & SEC --> PIKE[pikepdf / qpdf<br/>structure + writing]
    OCR & RED & UI --> PDFIUM[PDFium<br/>rendering + text positions<br/>one global lock]
    SIG --> PYPDF[pypdf<br/>form fields]
```

## Quick start (Windows)

```bat
git clone https://github.com/rrachitp/pdfsmith.git
cd pdfsmith
setup.bat      :: creates .venv and installs dependencies (OCR models included)
run.bat        :: launches the app
```

Try it with the files in [`samples/`](samples/) (all fictional): `rent-agreement.pdf` (Redact → *Mark personal data*), `scanned-letter.pdf` (OCR and Compress) and `admission-form.pdf` (Sign & Fill). `build_exe.bat` builds `dist\PDFSmith\PDFSmith.exe`.

## CLI

```bash
python -m pdfsmith info file.pdf
python -m pdfsmith merge a.pdf b.pdf photo.jpg -o all.pdf
python -m pdfsmith split big.pdf --ranges "1-3, 4-" -o parts/
python -m pdfsmith compress scan.pdf --preset ebook
python -m pdfsmith ocr scan.pdf
python -m pdfsmith redact lease.pdf --kinds aadhaar pan phone email --find "Priya Sharma"
python -m pdfsmith fill form.pdf --list
python -m pdfsmith fill form.pdf full_name="Aarav Verma" agree_rules=/Yes --flatten
python -m pdfsmith stamp letter.pdf --name "Aarav Verma" --page 1 --at 350 80
python -m pdfsmith cert "Aarav Verma" --out me.pfx
python -m pdfsmith sign letter.pdf --pfx me.pfx --reason "Approved"
python -m pdfsmith verify letter_signed.pdf
python -m pdfsmith protect file.pdf    |    unlock file.pdf    |    clean file.pdf
```

`redact` exits with code 2 if verification finds anything left, so it can be used in scripts.

## Results

Measured with `python tools/benchmark.py samples` on the generated samples ([`eval/results.json`](eval/results.json)), on a 2 vCPU cloud VM.

**Compression** of `scanned-letter.pdf` (2 pages scanned at 300 dpi with paper grain, 1.9 MB):

| Preset | Size | Smaller by |
|---|---|---|
| Smallest (96 dpi) | 73 KB | 96.2% |
| **Balanced (150 dpi)** *(default)* | 275 KB | 85.6% |
| High quality (220 dpi) | 750 KB | 60.9% |
| Lossless (structure only) | 1.9 MB | 0.0% (the images were already JPEG) |

**OCR** of the same scan, compared with the text it was generated from (RapidOCR 1.4.4, the version pip installs on Python 3.11/3.12):

| Render resolution | Word error rate | Time per page |
|---|---|---|
| 200 dpi | 0.7% | 3.0 s |
| **300 dpi** *(default)* | **0.7%** | 2.5 s |

With the older RapidOCR 1.2.3 (the newest available for Python 3.13), 200 dpi missed a two-line paragraph (11.3% WER), which is why 300 dpi is the default. RapidOCR 1.4 sometimes drops the space after a label (`PANABCPE1234F`), so the PAN pattern accepts a "PAN" prefix glued to the number.

These samples are synthetic: clean fonts, a slight skew and paper texture. Real phone photos of documents will do worse. Hindi and other non-Latin scripts are not supported by the bundled models yet.

## Project structure

```
pdfsmith/
├── src/pdfsmith/
│   ├── core/
│   │   ├── document.py   # open/inspect/render, the PDFium lock, text extraction
│   │   ├── organize.py   # assemble (merge/reorder/rotate/delete), split, images <-> PDF
│   │   ├── compress.py   # image downsampling + re-encoding, de-duplication
│   │   ├── ocr.py        # RapidOCR + invisible text layer (render mode 3, Tz scaling)
│   │   ├── redact.py     # patterns + checksums, rasterising redaction, verification
│   │   ├── sign.py       # signature stamps, self-signed certificates, pyHanko signing/verify, forms
│   │   └── security.py   # AES-256, permissions, metadata, sanitising
│   ├── ui/               # PySide6 app: Organize, Compress, OCR, Redact, Sign & Fill, Protect, Settings
│   │   └── pdfview.py    # page viewer with rectangle / image overlays in PDF coordinates
│   └── __main__.py       # no args (or a .pdf) = GUI, otherwise CLI
├── samples/              # fictional sample PDFs (tools/make_samples.py)
├── tools/                # make_samples.py, benchmark.py, screenshots.py
└── tests/                # pytest: every tool, a tampering test, an off-screen UI run
```

## Design notes

- **Pixels for redacted pages, nothing else.** Removing text from a PDF content stream precisely is hard: fonts, kerning, Type 3 glyphs and form XObjects all get in the way, and one mistake leaks data. Rasterising only the pages that contain redactions gives a guarantee that is easy to verify (the benchmark and tests extract text afterwards). The cost is that those pages are no longer vector, which optional OCR offsets.
- **Checksums cut false positives.** Twelve-digit numbers are everywhere (order IDs, phone numbers with codes). Aadhaar matches must pass the Verhoeff checksum, and card numbers the Luhn checksum. PAN uses the real structure (the fourth letter encodes the holder type).
- **One lock around PDFium.** PDFium is not thread-safe. The preview renders on the UI thread while tools render in worker threads, and an early version crashed exactly there. Every PDFium call now goes through one re-entrant lock, held per page so the UI stays responsive.
- **Two PDF engines on purpose.** pikepdf (qpdf) is excellent at rewriting structure (merging with form fields, encryption, object streams) but does not render. PDFium renders and gives exact character boxes for search and redaction. pypdf handles form appearance streams, and pyHanko does standards-compliant signatures.
- **Digital signatures are honest about trust.** A self-signed certificate proves *integrity* (any change breaks the signature, as the tests show by flipping one byte) but not *identity*. The UI says so: "intact, self-signed / not trusted".
- **Limitations.** OCR handles Latin script and Chinese only. Compression leaves 1-bit (fax/JBIG2) images and unusual colour spaces untouched. Signature appearance is a plain box from pyHanko (see [FUTURE_ADDONS.md](FUTURE_ADDONS.md)).

## Development

```bash
pip install -r requirements-dev.txt
ruff check src tests tools
pytest -q
python tools/make_samples.py samples && python tools/benchmark.py samples && python tools/screenshots.py docs/screenshots
```

CI runs lint and tests on Windows and Ubuntu with Python 3.11 and 3.12, plus `pip-audit`. Dependabot proposes grouped minor and patch updates every month.

## Licence

MIT © rrachitp. Uses pikepdf (MPL-2.0), pypdfium2/PDFium (Apache-2.0/BSD), pypdf (BSD), pyHanko (MIT) and RapidOCR (Apache-2.0).
