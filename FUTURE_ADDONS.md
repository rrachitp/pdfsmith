# Future add-ons

A backlog written so a contributor (human or AI) can pick an item up without extra context.

## How to work on this repo

1. Read `README.md`, then `src/pdfsmith/core/document.py` (the PDFium lock) and the module for the tool you touch.
2. Rules:
   - `core/` never imports Qt. Every tool is a function `tool(src, out, ...) -> Report` that writes a **new** file.
   - Every PDFium call (open, page access, render, text, close) must hold `document.PDFIUM`. Hold it per page,
     not for a whole long job, so the preview keeps working.
   - Anything that removes or hides data must be verified by re-reading the output (see `redact.apply`).
3. Definition of done: `ruff check src tests tools` and `pytest -q` clean; a test for the new behaviour (build test
   PDFs in code, see `tests/conftest.py`); UI flows covered in `tests/test_ui_smoke.py`; README numbers re-measured
   with `tools/benchmark.py`; screenshots regenerated.

Priorities: **P1** next release, **P2** soon, **P3** later.

## P1

### F1. Hindi and other Indian scripts for OCR
- **Why:** many Indian documents mix English and Devanagari, Tamil, Telugu and other scripts.
- **Where:** `core/ocr.py` (engine choice), Settings (language).
- **Approach:** RapidOCR / PaddleOCR publish multilingual recognition models (ONNX). Download on first use into
  `home/models/`. The text layer then needs an embedded Unicode font (Noto Sans Devanagari, OFL) as a Type0/CID
  font instead of Helvetica/WinAnsi.
- **Done when:** a generated Hindi scan is searchable for a Hindi word in Edge/Acrobat; WER is reported per script.

### F2. Text-preserving redaction (optional mode)
- **Why:** rasterised pages are larger and lose vector quality.
- **Approach:** use PDFium's page objects: remove text objects whose char boxes intersect the marks, split
  partially covered ones, then draw the black boxes. Keep rasterising as the default and as a fallback when
  verification finds leftovers.
- **Done when:** the redaction tests pass in both modes and the vector mode keeps unredacted text on the same page
  extractable.

### F3. Page-size targets for compression
- **Why:** upload portals say "max 200 KB". Users want "make it fit", not a preset.
- **Approach:** binary search over JPEG quality / DPI until the result fits, never below 72 dpi / quality 35;
  report if impossible.
- **Done when:** a test asks for a 150 KB target on the sample scan and gets ≤150 KB.

## P2

### F4. Custom signature appearance (name, date, reason, image) for digital signatures via pyHanko stamp styles
### F5. Batch mode: apply one tool to a folder (CLI + a queue in the UI)
### F6. Headers, footers, Bates numbering and text/image watermarks
### F7. PDF/A-2b conversion for archiving (requires colour profiles and font embedding checks)

## P3

### F8. Compare two PDFs (text diff + visual overlay)
### F9. Windows Explorer "Send to PDFSmith" and file association
### F10. Annotate: highlights, notes, shapes
