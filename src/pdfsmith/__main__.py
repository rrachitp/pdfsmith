"""PDFSmith command line.

    python -m pdfsmith                                         # launch the desktop app
    python -m pdfsmith info file.pdf
    python -m pdfsmith merge a.pdf b.pdf photo.jpg -o all.pdf
    python -m pdfsmith split file.pdf --ranges "1-3, 4-" -o parts/
    python -m pdfsmith compress scan.pdf --preset ebook
    python -m pdfsmith ocr scan.pdf
    python -m pdfsmith redact lease.pdf --kinds aadhaar pan phone email --find "Priya Sharma"
    python -m pdfsmith fill form.pdf full_name="Aarav Verma" agree_rules=/Yes --flatten
    python -m pdfsmith stamp file.pdf --name "Aarav Verma" --page 1 --at 350 80
    python -m pdfsmith cert "Aarav Verma" --out me.pfx --password ****
    python -m pdfsmith sign file.pdf --pfx me.pfx --password **** --reason "Approved"
    python -m pdfsmith verify signed.pdf
    python -m pdfsmith protect file.pdf --password ****      |  unlock file.pdf --password ****
    python -m pdfsmith clean file.pdf
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path


def _cli(argv: list[str]) -> int:
    from .config import output_path
    from .core import compress, document, ocr, organize, redact, security, sign

    p = argparse.ArgumentParser(prog="pdfsmith", description="Offline PDF toolkit.")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("info")
    a.add_argument("file")
    a = sub.add_parser("merge")
    a.add_argument("files", nargs="+")
    a.add_argument("-o", "--out", required=True)
    a = sub.add_parser("split")
    a.add_argument("file")
    a.add_argument("--ranges", default="")
    a.add_argument("--every", type=int, default=0)
    a.add_argument("-o", "--out", default=".")
    a = sub.add_parser("compress")
    a.add_argument("file")
    a.add_argument("--preset", default="ebook", choices=list(compress.PRESETS))
    a.add_argument("-o", "--out")
    a = sub.add_parser("ocr")
    a.add_argument("file")
    a.add_argument("--dpi", type=int, default=300)
    a.add_argument("--force", action="store_true")
    a.add_argument("-o", "--out")
    a = sub.add_parser("redact")
    a.add_argument("file")
    a.add_argument("--kinds", nargs="*", default=[], choices=list(redact.PATTERNS))
    a.add_argument("--find", action="append", default=[])
    a.add_argument("--searchable", action="store_true")
    a.add_argument("-o", "--out")
    a = sub.add_parser("fill")
    a.add_argument("file")
    a.add_argument("values", nargs="*", help="name=value")
    a.add_argument("--flatten", action="store_true")
    a.add_argument("--list", action="store_true")
    a.add_argument("-o", "--out")
    a = sub.add_parser("stamp")
    a.add_argument("file")
    a.add_argument("--name", help="typed signature text")
    a.add_argument("--image", help="signature image (PNG)")
    a.add_argument("--page", type=int, default=1)
    a.add_argument("--at", nargs=2, type=float, default=[350, 80], metavar=("X", "Y"))
    a.add_argument("--width", type=float, default=180)
    a.add_argument("-o", "--out")
    a = sub.add_parser("cert")
    a.add_argument("name")
    a.add_argument("--email", default="")
    a.add_argument("--out", required=True)
    a.add_argument("--password")
    a = sub.add_parser("sign")
    a.add_argument("file")
    a.add_argument("--pfx", required=True)
    a.add_argument("--password")
    a.add_argument("--reason", default="")
    a.add_argument("-o", "--out")
    a = sub.add_parser("verify")
    a.add_argument("file")
    a = sub.add_parser("protect")
    a.add_argument("file")
    a.add_argument("--password")
    a.add_argument("-o", "--out")
    a = sub.add_parser("unlock")
    a.add_argument("file")
    a.add_argument("--password")
    a.add_argument("-o", "--out")
    a = sub.add_parser("clean")
    a.add_argument("file")
    a.add_argument("-o", "--out")
    args = p.parse_args(argv)
    pw = lambda: getattr(args, "password", None) or getpass.getpass("Password: ")
    out = lambda suffix: Path(args.out) if getattr(args, "out", None) else output_path(args.file, suffix)

    if args.cmd == "info":
        d = document.info(args.file)
        for k, v in d.__dict__.items():
            if k != "metadata":
                print(f"{k:>14}: {v}")
    elif args.cmd == "merge":
        refs = []
        for f in args.files:
            if Path(f).suffix.lower() == ".pdf":
                refs += organize.all_pages(f)
            else:
                tmp = Path(args.out).with_suffix(f".{Path(f).stem}.tmp.pdf")
                organize.images_to_pdf([f], tmp)
                refs += organize.all_pages(tmp)
        organize.assemble(refs, args.out)
        print(f"Wrote {args.out} ({len(refs)} pages)")
    elif args.cmd == "split":
        for o in organize.split(args.file, args.out, args.ranges, args.every):
            print(o)
    elif args.cmd == "compress":
        o = out("_compressed")
        r = compress.compress(args.file, o, args.preset)
        print(f"{document.human_size(r.before)} -> {document.human_size(r.after)} ({r.saved_pct:.0f}% smaller), "
              f"{r.images_recompressed}/{r.images_total} images re-encoded -> {o}")
    elif args.cmd == "ocr":
        o = out("_ocr")
        r = ocr.ocr_pdf(args.file, o, args.dpi, args.force)
        print(f"OCR'd {len(r.pages_ocrd)} pages ({len(r.pages_skipped)} already had text), {r.words} words, "
              f"{r.seconds}s -> {o}")
    elif args.cmd == "redact":
        ms = []
        for q in args.find:
            ms += redact.find(args.file, q)
        if args.kinds:
            ms += redact.find(args.file, kinds=args.kinds)
        if not ms:
            print("Nothing found to redact.")
            return 1
        boxes: dict[int, list] = {}
        for m in ms:
            boxes.setdefault(m.page, []).extend(m.rects)
            print(f"  p{m.page + 1} {m.kind:<8} {m.text}")
        o = out("_redacted")
        r = redact.apply(args.file, o, boxes, searchable=args.searchable, check_terms=[m.text for m in ms])
        print(f"Redacted {r.boxes} areas on {len(r.pages_redacted)} pages -> {o}")
        print("Verified: nothing remains." if r.verified else f"WARNING, still found: {r.remaining}")
        return 0 if r.verified else 2
    elif args.cmd == "fill":
        if args.list:
            for f in sign.form_fields(args.file):
                print(f"{f.name:<24} {f.kind:<9} {f.value!r} {f.options or ''}")
            return 0
        vals = dict(v.split("=", 1) for v in args.values)
        o = out("_filled")
        sign.fill_form(args.file, o, vals, args.flatten)
        print(f"Wrote {o}")
    elif args.cmd == "stamp":
        from PIL import Image

        img = Image.open(args.image) if args.image else sign.typed_signature(args.name or "Signature")
        x, y = args.at
        h = args.width * img.height / img.width
        o = out("_signed")
        sign.stamp_image(args.file, o, args.page - 1, (x, y, x + args.width, y + h), img)
        print(f"Wrote {o}")
    elif args.cmd == "cert":
        sign.create_self_signed(args.name, args.out, pw(), args.email)
        print(f"Wrote {args.out} (self-signed, keep it safe)")
    elif args.cmd == "sign":
        o = out("_signed")
        sign.sign_digital(args.file, o, args.pfx, pw(), args.reason)
        for s in sign.verify(o):
            print(f"{o}: {s.summary} by {s.signer}")
    elif args.cmd == "verify":
        sigs = sign.verify(args.file)
        if not sigs:
            print("No digital signatures.")
        for s in sigs:
            print(f"{s.field}: {s.signer} | intact={s.intact} valid={s.valid} trusted={s.trusted} "
                  f"whole_file={s.covers_whole_file} | {s.signed_at}")
    elif args.cmd == "protect":
        o = out("_protected")
        security.encrypt(args.file, o, pw())
        print(f"Wrote {o} (AES-256)")
    elif args.cmd == "unlock":
        o = out("_unlocked")
        security.decrypt(args.file, o, pw())
        print(f"Wrote {o}")
    elif args.cmd == "clean":
        o = out("_clean")
        r = security.sanitize(args.file, o)
        print(f"Removed: {r.removed or 'nothing'} -> {o}")
    return 0


def main() -> int:
    if len(sys.argv) > 1 and not sys.argv[1].lower().endswith(".pdf"):
        return _cli(sys.argv[1:])
    from .ui.app import main as gui_main

    return gui_main()


if __name__ == "__main__":
    sys.exit(main())
