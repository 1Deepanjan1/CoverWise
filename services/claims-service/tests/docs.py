"""Fictional test documents (no real people, hospitals or invoices)."""

import io
import zlib
from datetime import date, timedelta

from PIL import Image, ImageDraw, ImageFont


def invoice_lines(
    name="Asha Verma",
    number="SH-INV-20417",
    when: date | None = None,
    amount="45,000.00",
    provider="Sunrise Multispeciality Hospital (fictional)",
) -> list[str]:
    when = when or date.today() - timedelta(days=1)
    return [
        provider,
        "12 Lake View Road, Pune (fictional address)",
        "TAX INVOICE",
        f"Invoice No: {number}",
        f"Invoice Date: {when:%d/%m/%Y}",
        f"Patient Name: {name}",
        "Date of Birth: 14/02/1990",
        "Room charges (3 days)      18,000.00",
        "Medicines and consumables  12,500.00",
        "Doctor consultation        14,500.00",
        f"Grand Total: Rs. {amount}",
    ]


def invoice_text(**kw) -> str:
    return "\n".join(invoice_lines(**kw))


def invoice_png(**kw) -> bytes:
    """A clean, OCR-friendly fictional invoice image."""
    lines = invoice_lines(**kw)
    font = ImageFont.load_default(size=30)
    img = Image.new("L", (1400, 120 + 56 * len(lines)), 255)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((60, 60 + 56 * i), line, fill=0, font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def png_to_jpeg(png: bytes) -> bytes:
    buf = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def scanned_pdf(png: bytes) -> bytes:
    """An image-only PDF (no text layer), like a scanned bill."""
    buf = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(buf, format="PDF", resolution=150)
    return buf.getvalue()


def text_pdf(lines: list[str], extra_catalog: bytes = b"") -> bytes:
    """A minimal valid one-page PDF with a real text layer (Helvetica)."""
    ops = [b"BT /F1 12 Tf 50 780 Td 16 TL"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1", "replace")
        ops.append(b"(" + safe + b") Tj T*")
    ops.append(b"ET")
    stream = zlib.compress(b"\n".join(ops))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R " + extra_catalog + b">>",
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


def javascript_pdf() -> bytes:
    """PDF that runs JavaScript on open: must be rejected."""
    return text_pdf(["Invoice"], extra_catalog=b"/OpenAction << /S /JavaScript /JS (app.alert\\(1\\)) >> ")


def encrypted_pdf() -> bytes:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(text_pdf(["Invoice No: X-1"]))))
    writer.encrypt(user_password="", owner_password="owner-secret-for-test")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def huge_dimension_png() -> bytes:
    """Tiny file, huge pixel count (decompression-bomb style): must be rejected."""
    buf = io.BytesIO()
    Image.new("1", (9000, 9000), 1).save(buf, format="PNG", optimize=True)
    return buf.getvalue()
