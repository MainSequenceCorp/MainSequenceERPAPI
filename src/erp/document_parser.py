"""Single-use parser subprocess. Read bytes on stdin, emit only the page count."""

import sys
from io import BytesIO


def page_count(media_type, content):
    from PIL import Image
    from pypdf import PdfReader

    if media_type == "application/pdf":
        if not content.startswith(b"%PDF-") or not content.rstrip().endswith(b"%%EOF"):
            raise ValueError
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            raise ValueError
        for page in reader.pages:
            box = page.mediabox
            if not (0 < box.width <= 14_400 and 0 < box.height <= 14_400):
                raise ValueError
        return len(reader.pages)
    formats = ["JPEG" if media_type == "image/jpeg" else "PNG"]
    with Image.open(BytesIO(content), formats=formats) as image:
        if image.width * image.height > 25_000_000 or getattr(image, "n_frames", 1) != 1:
            raise ValueError
        image.verify()
    with Image.open(BytesIO(content), formats=formats) as image:
        image.load()
    return 1


def verified_pages(media_type, content):
    """Run isolated decoding for both Finance originals and direct uploads."""
    import subprocess
    from pathlib import Path

    result = subprocess.run(
        [sys.executable, "-I", str(Path(__file__)), media_type],
        input=content,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={},
        timeout=8,
        check=True,
    )
    return int(result.stdout)


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    print(page_count(sys.argv[1], sys.stdin.buffer.read(2_000_001)))
