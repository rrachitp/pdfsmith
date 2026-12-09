import pikepdf
import pytest
from PIL import Image

from conftest import AADHAAR, PAN, scan_image, text_pdf
from pdfsmith.config import output_path
from pdfsmith.core import compress, document, ocr, organize, redact, security, sign


def test_info_and_text(tpdf):
    d = document.info(tpdf)
    assert d.pages == 3 and d.text_pages == 3 and d.author == "Secret Author" and not d.encrypted
    assert PAN in document.extract_text(tpdf)[0]


def test_assemble_reorder_rotate_delete(tpdf, tmp_path):
    refs = organize.all_pages(tpdf)
    out = organize.assemble([refs[2], organize.PageRef(tpdf, 0, 90)], tmp_path / "o.pdf")
    text = document.extract_text(out)
    assert len(text) == 2 and "Page three" in text[0] and "Rental" in text[1]
    with pikepdf.open(out) as pdf:
        assert int(pdf.pages[1].obj.get("/Rotate", 0)) == 90


def test_merge_split_ranges(tpdf, tmp_path):
    merged = organize.merge([tpdf, tpdf], tmp_path / "m.pdf")
    assert document.page_count(merged) == 6
    parts = organize.split(merged, tmp_path / "parts", "1-2, 3, 5-")
    assert [document.page_count(p) for p in parts] == [2, 1, 2]
    assert len(organize.split(merged, tmp_path / "each", every=4)) == 2
    assert organize.parse_ranges("2-, 1", 3) == [[1, 2], [0]]
    with pytest.raises(ValueError):
        organize.parse_ranges("0-9", 3)


def test_images_roundtrip(tmp_path):
    img = scan_image(["Hello"], size=(800, 600))
    img.save(tmp_path / "a.png")
    out = organize.images_to_pdf([tmp_path / "a.png"], tmp_path / "img.pdf")
    with pikepdf.open(out) as pdf:
        w, h = (float(x) for x in pdf.pages[0].mediabox[2:])
    assert w > h  # landscape image -> landscape A4
    pngs = organize.pdf_to_images(out, tmp_path / "png", dpi=72)
    assert Image.open(pngs[0]).size[0] == round(w)


def test_find_patterns_and_checksums(tpdf):
    assert redact.verhoeff_ok(AADHAAR.replace(" ", "")) and not redact.verhoeff_ok("234567890123")
    assert redact.luhn_ok("4111111111111111") and not redact.luhn_ok("4111111111111112")
    pan = redact.PATTERNS["pan"].regex
    assert pan.search("PANABCPE1234F").group(0) == "ABCPE1234F"           # label glued on by OCR
    assert pan.search("PAN: ABCPE1234F") and not pan.search("XABCPE1234F")
    found = [(m.page, m.kind, m.text) for m in redact.find(tpdf, kinds=["aadhaar", "pan", "phone", "email"])]
    assert sorted(found) == sorted([(0, "aadhaar", AADHAAR), (0, "pan", PAN), (0, "phone", "+91 98765 43210"),
                                    (0, "email", "ravi.kumar@example.com"), (2, "email", "asha@example.org")])
    assert len(redact.find(tpdf, "example", case=False)) == 2
    assert redact.find(tpdf, r"Rs [\d,]+", regex=True)[0].text == "Rs 25,000"


def test_redaction_removes_text_and_overlay_does_not(tpdf, tmp_path):
    ms = redact.find(tpdf, kinds=["aadhaar", "pan"])
    # the naive approach: a black rectangle drawn on top. The text is still in the file.
    naive = tmp_path / "naive.pdf"
    with pikepdf.open(tpdf) as pdf:
        ops = " ".join(f"{x0} {y0} {x1 - x0} {y1 - y0} re" for m in ms for x0, y0, x1, y1 in m.rects)
        pdf.pages[0].contents_add(pikepdf.Stream(pdf, f"q 0 g {ops} f Q".encode()), prepend=False)
        pdf.save(naive)
    assert PAN in document.extract_text(naive)[0]
    boxes = {0: [r for m in ms for r in m.rects]}
    rep = redact.apply(tpdf, tmp_path / "r.pdf", boxes, check_terms=[m.text for m in ms])
    assert rep.verified and rep.pages_redacted == [0]
    text = document.extract_text(tmp_path / "r.pdf")
    assert text[0] == "" and "Page two" in text[1]          # untouched pages keep their text
    assert security.read_metadata(tmp_path / "r.pdf") == {}  # author scrubbed


def test_ocr_makes_scan_searchable(tmp_path):
    img = scan_image(["Invoice number 4471", "Total amount Rs 12,500", f"PAN {PAN}"])
    img.save(tmp_path / "scan.png")
    scan = organize.images_to_pdf([tmp_path / "scan.png"], tmp_path / "scan.pdf", page="fit")
    assert document.extract_text(scan)[0].strip() == ""
    rep = ocr.ocr_pdf(scan, tmp_path / "ocr.pdf")
    assert rep.pages_ocrd == [0] and rep.words >= 8
    text = document.extract_text(tmp_path / "ocr.pdf")[0]
    assert "Invoice" in text and PAN in text
    found = redact.find(tmp_path / "ocr.pdf", kinds=["pan"])     # the OCR layer has usable positions
    assert found and found[0].rects[0][2] > found[0].rects[0][0]
    again = ocr.ocr_pdf(tmp_path / "ocr.pdf", tmp_path / "ocr2.pdf")
    assert again.pages_ocrd == [] and again.pages_skipped == [0]


def test_compress_shrinks_scan_and_never_grows(tmp_path):
    img = scan_image(["Some text"] * 5)
    pdf = organize.images_to_pdf([img.save(tmp_path / "s.png") or tmp_path / "s.png"], tmp_path / "s.pdf", quality=95)
    rep = compress.compress(pdf, tmp_path / "c.pdf", "screen")
    assert rep.images_recompressed == 1 and rep.after < rep.before * 0.5
    tiny = text_pdf(tmp_path / "t.pdf", [["hi"]])
    rep2 = compress.compress(tiny, tmp_path / "t2.pdf", "ebook")
    assert rep2.after <= rep2.before


def test_encrypt_decrypt_and_sanitize(tpdf, tmp_path):
    enc = security.encrypt(tpdf, tmp_path / "e.pdf", "s3cret")
    with pytest.raises(document.PasswordRequired):
        document.info(enc)
    assert document.info(enc, "s3cret").encrypted
    dec = security.decrypt(enc, tmp_path / "d.pdf", "s3cret")
    assert not document.info(dec).encrypted
    with pikepdf.open(tpdf) as pdf:
        pdf.Root.OpenAction = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert(1)"))
        pdf.attachments["secret.txt"] = pikepdf.AttachedFileSpec(pdf, b"hidden")
        pdf.save(tmp_path / "js.pdf")
    d = document.info(tmp_path / "js.pdf")
    assert d.has_javascript and d.attachments == 1
    rep = security.sanitize(tmp_path / "js.pdf", tmp_path / "clean.pdf")
    assert rep.removed["auto-run actions"] == 1 and rep.removed["embedded files"] == 1
    c = document.info(tmp_path / "clean.pdf")
    assert not c.has_javascript and c.attachments == 0 and not c.author
    meta = security.write_metadata(tpdf, tmp_path / "m.pdf", {"Title": "New title", "Author": ""})
    assert security.read_metadata(meta).get("Title") == "New title" and "Author" not in security.read_metadata(meta)


def test_stamp_sign_verify_and_tamper(tpdf, tmp_path):
    st = sign.stamp_image(tpdf, tmp_path / "st.pdf", 0, (300, 100, 500, 160), sign.typed_signature("Ravi Kumar"))
    with pikepdf.open(st) as pdf:
        assert any(k.startswith("/Sig") for k in pdf.pages[0].Resources.XObject.keys())
    pfx = sign.create_self_signed("Ravi Kumar", tmp_path / "me.pfx", "pw", "ravi@example.com")
    signed = sign.sign_digital(st, tmp_path / "signed.pdf", pfx, "pw", reason="Agreed", rect=(300, 40, 500, 90))
    [s] = sign.verify(signed)
    assert s.intact and s.valid and not s.trusted and s.covers_whole_file and "Ravi Kumar" in s.signer
    data = bytearray(signed.read_bytes())
    i = data.find(b"Rental agreement")
    data[i] = ord("X")                                        # change one byte of signed content
    (tmp_path / "tampered.pdf").write_bytes(bytes(data))
    [t] = sign.verify(tmp_path / "tampered.pdf")
    assert not t.intact
    with pytest.raises(ValueError, match="wrong password"):
        sign.sign_digital(st, tmp_path / "x.pdf", pfx, "wrong")


def test_forms_fill_and_flatten(tmp_path):
    from conftest import ROOT

    form = ROOT / "samples" / "admission-form.pdf"
    names = [f.name for f in sign.form_fields(form)]
    assert names == ["full_name", "roll_number", "email", "course", "agree_rules"]
    filled = sign.fill_form(form, tmp_path / "f.pdf", {"full_name": "Aarav Verma", "agree_rules": "/Yes"})
    vals = {f.name: f.value for f in sign.form_fields(filled)}
    assert vals["full_name"] == "Aarav Verma" and vals["agree_rules"] == "/Yes"
    flat = sign.fill_form(form, tmp_path / "flat.pdf", {"full_name": "Aarav Verma"}, flatten=True)
    assert sign.form_fields(flat) == [] and "Aarav Verma" in document.extract_text(flat)[0]


def test_output_path_never_overwrites(tmp_path):
    src = tmp_path / "report.pdf"
    src.write_bytes(b"x")
    a = output_path(src, "_compressed")
    assert a.name == "report_compressed.pdf"
    a.write_bytes(b"x")
    assert output_path(src, "_compressed").name == "report_compressed (2).pdf"
