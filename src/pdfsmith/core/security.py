"""Passwords (AES-256), permissions, metadata, and sanitising risky content."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from .document import open_pike


def encrypt(src: Path | str, out: Path | str, user_password: str, owner_password: str = "", allow_print: bool = True,
            allow_copy: bool = False, allow_edit: bool = False, password: str = "") -> Path:
    """AES-256 encryption. The user password opens the file; the owner password controls permissions."""
    if not user_password and not owner_password:
        raise ValueError("Set at least one password")
    perms = pikepdf.Permissions(print_lowres=allow_print, print_highres=allow_print, extract=allow_copy,
                                accessibility=True, modify_other=allow_edit, modify_annotation=allow_edit,
                                modify_form=allow_edit, modify_assembly=allow_edit)
    with open_pike(src, password) as pdf:
        pdf.save(str(out), encryption=pikepdf.Encryption(user=user_password, owner=owner_password or user_password,
                                                         R=6, allow=perms))
    return Path(out)


def decrypt(src: Path | str, out: Path | str, password: str) -> Path:
    with open_pike(src, password) as pdf:
        pdf.save(str(out))
    return Path(out)


def read_metadata(src: Path | str, password: str = "") -> dict[str, str]:
    with open_pike(src, password) as pdf:
        return {str(k).lstrip("/"): str(v) for k, v in pdf.docinfo.items()}


def write_metadata(src: Path | str, out: Path | str, values: dict[str, str], password: str = "") -> Path:
    """Set (or with an empty value, remove) Title, Author, Subject, Keywords..."""
    with open_pike(src, password) as pdf:
        with pdf.open_metadata() as xmp:
            mapping = {"Title": "dc:title", "Author": "dc:creator", "Subject": "dc:description",
                       "Keywords": "pdf:Keywords"}
            for k, v in values.items():
                if k in mapping:
                    if v:
                        xmp[mapping[k]] = [v] if k == "Author" else v
                    elif mapping[k] in xmp:
                        del xmp[mapping[k]]
        for k, v in values.items():
            key = pikepdf.Name("/" + k)
            if v:
                pdf.docinfo[key] = v
            elif key in pdf.docinfo:
                del pdf.docinfo[key]
        pdf.save(str(out))
    return Path(out)


@dataclass
class SanitizeReport:
    removed: dict[str, int] = field(default_factory=dict)

    def add(self, what: str, n: int = 1) -> None:
        if n:
            self.removed[what] = self.removed.get(what, 0) + n


def sanitize(src: Path | str, out: Path | str, javascript: bool = True, attachments: bool = True,
             metadata: bool = True, links_actions: bool = True, password: str = "") -> SanitizeReport:
    """Remove JavaScript, auto-run actions, embedded files and identifying metadata."""
    rep = SanitizeReport()
    with open_pike(src, password) as pdf:
        root = pdf.Root
        if javascript:
            names = root.get("/Names")
            if names is not None and "/JavaScript" in names:
                del names["/JavaScript"]
                rep.add("document JavaScript")
            for key in ("/OpenAction", "/AA"):
                if key in root:
                    del root[key]
                    rep.add("auto-run actions")
            acro = root.get("/AcroForm")
            if acro is not None and "/XFA" in acro:
                del acro["/XFA"]
                rep.add("XFA forms")
        for page in pdf.pages:
            if javascript and "/AA" in page.obj:
                del page.obj["/AA"]
                rep.add("auto-run actions")
            for annot in page.obj.get("/Annots", []):
                if javascript and "/AA" in annot:
                    del annot["/AA"]
                    rep.add("auto-run actions")
                a = annot.get("/A")
                if links_actions and a is not None and a.get("/S") in ("/JavaScript", "/Launch", "/SubmitForm",
                                                                      "/ImportData"):
                    del annot["/A"]
                    rep.add("risky link actions")
                if attachments and annot.get("/Subtype") == "/FileAttachment":
                    annot.Subtype = pikepdf.Name("/Square")  # neutralise; keeps the page layout
                    if "/FS" in annot:
                        del annot["/FS"]
                    rep.add("attachment annotations")
        if attachments:
            n = len(pdf.attachments)
            for name in list(pdf.attachments.keys()):
                del pdf.attachments[name]
            rep.add("embedded files", n)
        if metadata:
            n = len(pdf.docinfo)
            for k in list(pdf.docinfo.keys()):
                del pdf.docinfo[k]
            rep.add("metadata fields", n)
            if "/Metadata" in root:
                del root["/Metadata"]
                rep.add("XMP metadata")
        pdf.remove_unreferenced_resources()
        pdf.save(str(out))
    return rep
