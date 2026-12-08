"""Signatures and form filling.

* **Visual signature / stamp**: a PNG (drawn, typed or imported, transparency kept) placed on a page.
* **Digital signature**: PAdES-style signing with pyHanko using a PKCS#12 (.pfx/.p12) certificate. Users without
  one can create a self-signed certificate here. It proves the file was not changed after signing, but other
  people will see the signer as "untrusted" unless they trust that certificate.
* **Forms**: list AcroForm fields, fill them, optionally flatten (pypdf).
"""
from __future__ import annotations

import datetime as dt
import io
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image

from .document import open_pike

Rect = tuple[float, float, float, float]


# ---------------------------------------------------------------- visual stamp

def stamp_image(src: Path | str, out: Path | str, page: int, rect: Rect, image: Image.Image | Path | str,
                password: str = "") -> Path:
    """Place ``image`` inside ``rect`` (PDF points, bottom-left origin) on ``page``, keeping its aspect ratio."""
    img = image if isinstance(image, Image.Image) else Image.open(image)
    img = img.convert("RGBA")
    x0, y0, x1, y1 = rect
    s = min((x1 - x0) / img.width, (y1 - y0) / img.height)
    w, h = img.width * s, img.height * s
    x, y = x0 + ((x1 - x0) - w) / 2, y0 + ((y1 - y0) - h) / 2
    with open_pike(src, password) as pdf:
        rgb = Image.new("RGB", img.size, "white")
        rgb.paste(img, mask=img.split()[3])
        buf = io.BytesIO()
        rgb.save(buf, "PNG")
        alpha = img.split()[3]
        smask = pikepdf.Stream(pdf, alpha.tobytes())
        smask.Type, smask.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        smask.Width, smask.Height, smask.ColorSpace, smask.BitsPerComponent = img.width, img.height, \
            pikepdf.Name.DeviceGray, 8
        xobj = pikepdf.Stream(pdf, rgb.tobytes())
        xobj.Type, xobj.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        xobj.Width, xobj.Height, xobj.ColorSpace, xobj.BitsPerComponent = img.width, img.height, \
            pikepdf.Name.DeviceRGB, 8
        xobj.SMask = smask
        pg = pdf.pages[page]
        name = pg.add_resource(pdf.make_indirect(xobj), pikepdf.Name.XObject, prefix="Sig")
        pg.contents_add(pikepdf.Stream(pdf, f"q {w:.3f} 0 0 {h:.3f} {x:.3f} {y:.3f} cm {name} Do Q".encode()),
                        prepend=False)
        pdf.save(str(out), compress_streams=True)
    return Path(out)


def typed_signature(name: str, font_path: str | None = None, height: int = 160, color=(20, 40, 120)) -> Image.Image:
    """Render a typed name as a transparent signature image (uses a script/italic font if available)."""
    from PIL import ImageDraw, ImageFont

    candidates = [font_path] if font_path else []
    candidates += ["C:/Windows/Fonts/segoesc.ttf", "C:/Windows/Fonts/LHANDW.TTF", "C:/Windows/Fonts/ariali.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf", "DejaVuSans-Oblique.ttf"]
    font = None
    for c in candidates:
        try:
            font = ImageFont.truetype(c, int(height * 0.55))
            break
        except (OSError, TypeError):
            continue
    font = font or ImageFont.load_default()
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = tmp.textbbox((0, 0), name, font=font)
    img = Image.new("RGBA", (r - l + 40, max(height, b - t + 40)), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((20 - l, (img.height - (b - t)) / 2 - t), name, font=font, fill=color + (255,))
    return img


# ---------------------------------------------------------------- digital signatures

def create_self_signed(common_name: str, out_pfx: Path | str, password: str, email: str = "", days: int = 3 * 365,
                       org: str = "") -> Path:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, common_name)]
    if org:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
    if email:
        attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email))
    name = x509.Name(attrs)
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
            .sign(key, hashes.SHA256()))
    data = pkcs12.serialize_key_and_certificates(common_name.encode(), key, cert, None,
                                                 serialization.BestAvailableEncryption(password.encode()))
    Path(out_pfx).write_bytes(data)
    return Path(out_pfx)


def sign_digital(src: Path | str, out: Path | str, pfx: Path | str, pfx_password: str, reason: str = "",
                 location: str = "", page: int = 0, rect: Rect | None = None, field_name: str = "Signature1") -> Path:
    """Sign with a PKCS#12 certificate. With ``rect`` the signature is visible on ``page``."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers

    import logging

    logging.getLogger("pyhanko").setLevel(logging.CRITICAL)  # a wrong password otherwise logs a traceback
    signer = signers.SimpleSigner.load_pkcs12(str(pfx), passphrase=pfx_password.encode())
    if signer is None:
        raise ValueError("Could not open the certificate (wrong password?)")
    with open(src, "rb") as fh:
        w = IncrementalPdfFileWriter(fh, strict=False)
        spec = None
        if rect is not None:
            spec = fields.SigFieldSpec(sig_field_name=field_name, on_page=page, box=tuple(int(v) for v in rect))
        meta = signers.PdfSignatureMetadata(field_name=field_name, reason=reason or None, location=location or None)
        pdf_signer = signers.PdfSigner(meta, signer=signer, new_field_spec=spec)
        buf = io.BytesIO()
        pdf_signer.sign_pdf(w, output=buf)
    Path(out).write_bytes(buf.getvalue())
    return Path(out)


@dataclass
class SignatureStatus:
    field: str
    signer: str
    signed_at: str
    intact: bool          # bytes covered by the signature are unchanged
    valid: bool           # cryptographic signature checks out
    trusted: bool         # chains to a trusted root (self-signed: no)
    covers_whole_file: bool
    summary: str


def verify(path: Path | str) -> list[SignatureStatus]:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    import logging
    import warnings

    warnings.filterwarnings("ignore", message="Relying on the operating system's trust list")
    for name in ("pyhanko", "pyhanko_certvalidator"):  # self-signed certificates log long tracebacks
        logging.getLogger(name).setLevel(logging.CRITICAL)
    out = []
    with open(path, "rb") as fh:
        r = PdfFileReader(fh, strict=False)
        for sig in r.embedded_signatures:
            st = validate_pdf_signature(sig, ValidationContext(allow_fetching=False))
            cert = sig.signer_cert
            out.append(SignatureStatus(
                sig.field_name, cert.subject.human_friendly if cert else "?",
                str(sig.self_reported_timestamp or ""), bool(st.intact), bool(st.valid), bool(st.trusted),
                sig.coverage.name == "ENTIRE_FILE" if sig.coverage else False, st.summary()))
    return out


# ---------------------------------------------------------------- forms

@dataclass
class FormField:
    name: str
    kind: str          # text | checkbox | radio | choice | signature
    value: str
    options: list[str]


def form_fields(path: Path | str) -> list[FormField]:
    from pypdf import PdfReader

    fields = PdfReader(str(path)).get_fields() or {}
    out = []
    for name, f in fields.items():
        ft = f.get("/FT")
        kind = {"/Tx": "text", "/Btn": "checkbox", "/Ch": "choice", "/Sig": "signature"}.get(ft, "text")
        opts = [str(o) for o in (f.get("/_States_") or [])] if kind == "checkbox" else \
            [str(o[1] if isinstance(o, list) else o) for o in (f.get("/Opt") or [])]
        if kind == "checkbox" and len([o for o in opts if o != "/Off"]) > 1:
            kind = "radio"
        out.append(FormField(name, kind, str(f.get("/V") or ""), opts))
    return out


def fill_form(src: Path | str, out: Path | str, values: dict[str, str], flatten: bool = False) -> Path:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(src))
    writer = PdfWriter(clone_from=reader)
    writer.set_need_appearances_writer(True)
    for page in writer.pages:
        if "/Annots" in page:
            writer.update_page_form_field_values(page, values, auto_regenerate=False, flatten=flatten)
    if flatten:
        writer.remove_annotations(subtypes="/Widget")
        if "/AcroForm" in writer._root_object:
            del writer._root_object["/AcroForm"]
    with open(out, "wb") as fh:
        writer.write(fh)
    return Path(out)
