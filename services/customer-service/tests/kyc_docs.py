"""Fictional identity documents for KYC tests. Every card says SPECIMEN and uses made-up people and numbers."""

import io
import itertools
import zlib
from datetime import date

from PIL import Image, ImageDraw, ImageFont

from app.kyc_checks import verhoeff_check_digit

PAN = "ZZQPV4821K"  # 4th letter P = individual
AADHAAR_BASE = "99990000412"
AADHAAR = AADHAAR_BASE + verhoeff_check_digit(AADHAAR_BASE)
AADHAAR_BAD = AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)
PASSPORT = "W9876543"
LICENCE = "XX99 2015 0001234"

# Tests share one database, and a number seen on another account is (correctly) flagged as ID_IN_USE.
# These give each document its own fictional number unless a test passes one explicitly.
_seq = itertools.count(1000)


def new_pan() -> str:
    return f"ZZQPV{next(_seq):04d}K"


def new_aadhaar() -> str:
    base = f"9999{next(_seq):07d}"
    return base + verhoeff_check_digit(base)


def new_passport() -> str:
    return f"W9{next(_seq):06d}"


def new_licence() -> str:
    return f"XX99 2015 {next(_seq):07d}"


def pan_lines(name="ASHA VERMA", number=None, dob="15/08/1990") -> list[str]:
    number = number or new_pan()
    return [
        "SPECIMEN - FICTIONAL TEST DOCUMENT",
        "INCOME TAX DEPARTMENT (SAMPLE)",
        "Permanent Account Number Card",
        number,
        "Name",
        name,
        "Father's Name",
        "RAMESH VERMA",
        "Date of Birth",
        dob,
    ]


def aadhaar_lines(name="Asha Verma", number=None, dob_line="DOB: 15/08/1990") -> list[str]:
    number = number or new_aadhaar()
    spaced = f"{number[:4]} {number[4:8]} {number[8:]}"
    return ["SPECIMEN - FICTIONAL TEST DOCUMENT", "Unique ID (sample)", name, dob_line, "FEMALE", spaced]


def passport_lines(name="ASHA VERMA", number=None, expiry: date | None = None) -> list[str]:
    number = number or new_passport()
    expiry = expiry or date(date.today().year + 5, 1, 31)
    return [
        "SPECIMEN - FICTIONAL TEST DOCUMENT",
        "Passport No.",
        number,
        f"Name: {name}",
        "Date of Birth: 15/08/1990",
        f"Date of Expiry: {expiry:%d/%m/%Y}",
    ]


def licence_lines(name="Asha Verma", number=None) -> list[str]:
    number = number or new_licence()
    return [
        "SPECIMEN - FICTIONAL TEST DOCUMENT",
        f"DL No: {number}",
        f"Name: {name}",
        "S/O D/O W/O: Ramesh Verma",
        "DOB: 15-08-1990",
        f"Valid Till: 01/01/{date.today().year + 3}",
    ]


def text_pdf(lines: list[str]) -> bytes:
    """A minimal valid one-page PDF with a real text layer (Helvetica)."""
    ops = [b"BT /F1 12 Tf 50 780 Td 16 TL"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1", "replace")
        ops.append(b"(" + safe + b") Tj T*")
    ops.append(b"ET")
    stream = zlib.compress(b"\n".join(ops))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> "
        b"/Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" /Filter /FlateDecode >>\nstream\n" + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def card_png(lines: list[str]) -> bytes:
    """A clean, OCR-friendly fictional ID card image."""
    font = ImageFont.load_default(size=44)
    img = Image.new("RGB", (1400, 80 + 72 * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((50, 40 + 72 * i), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
