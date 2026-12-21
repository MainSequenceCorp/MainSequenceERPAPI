"""Build literal source passages for owner-only test fixtures."""

from base64 import b64decode, b64encode

from erp_mail_contracts import ImportCommand


def evidenced(assertion):
    citations = []

    def visit(path, value):
        if isinstance(value, dict):
            for k, v in value.items():
                visit(f"{path}/{k}", v)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                visit(f"{path}/{i}", v)
        elif value is not None:
            citations.append({"path": path, "part": "fixture", "quote": str(value)})

    for key in ("classification", "source_facts", "record"):
        visit("/" + key, assertion[key])
    return {**assertion, "evidence": citations}


def command(**kwargs):
    return ImportCommand.model_validate({**kwargs, "assertion": evidenced(kwargs["assertion"])})


# A complete 1×1 PNG and a one-page PDF that can include synthetic invoice text.
INVOICE_PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMw8SgCAAGiAO9/uN6RAAAAAElFTkSuQmCC"
)


def invoice_pdf(*lines):
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] >>",
    ]
    if lines:
        objects[2] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 250] /Contents 4 0 R"
            b" /Resources << /Font << /F1 << /Type /Font /Subtype /Type1"
            b" /BaseFont /Helvetica >> >> >> >>"
        )
        text = []
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            text.append(f"({escaped}) Tj T*")
        stream = ("BT /F1 11 Tf 14 TL 24 220 Td " + " ".join(text) + " ET").encode("latin-1")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    size = len(objects) + 1
    pdf.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    pdf.extend("".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode())
    pdf.extend(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


def invoice_upload(filename, media_type, content):
    return {
        "filename": filename,
        "media_type": media_type,
        "content_base64": b64encode(content).decode(),
    }
