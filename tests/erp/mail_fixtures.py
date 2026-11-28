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


# A complete 1×1 PNG and a one-page PDF with no text or personal data.
INVOICE_PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMw8SgCAAGiAO9/uN6RAAAAAElFTkSuQmCC"
)


def invoice_pdf():
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 4\n0000000000 65535 f \n")
    pdf.extend("".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode())
    pdf.extend(f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


def invoice_upload(filename, media_type, content):
    return {
        "filename": filename,
        "media_type": media_type,
        "content_base64": b64encode(content).decode(),
    }
