"""Text recognition (OCR) for scanned resumes: image-only PDFs and photos of a resume.

``HRM_OCR`` chooses the engine:

- ``auto`` (default): Tesseract when it is installed (the Docker image includes it), else off.
- ``tesseract``: the open-source Tesseract engine on this server (free; runs locally).
- ``textract``: Amazon Textract (``DetectDocumentText``) in ``HRM_AWS_REGION``; needs the task
  role to allow ``textract:DetectDocumentText``. Better on poor scans; charged per page.
- ``off``: no OCR (scanned resumes are refused with a clear message).

Pages are rendered at 300 DPI with pypdfium2; at most ``HRM_OCR_MAX_PAGES`` pages (default 4)
are read. Nothing is stored: the image exists only in memory for the call.
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)
DPI = 300
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


def backend() -> str:
    choice = os.getenv("HRM_OCR", "auto").strip().lower()
    if choice == "auto":
        return "tesseract" if shutil.which(os.getenv("HRM_TESSERACT_BINARY", "tesseract")) else "off"
    return choice if choice in {"tesseract", "textract", "off"} else "off"


def available() -> bool:
    return backend() != "off"


def _max_pages() -> int:
    try:
        return max(1, min(10, int(os.getenv("HRM_OCR_MAX_PAGES", "4"))))
    except ValueError:
        return 4


def _pdf_images(path: Path) -> list[bytes]:
    import pypdfium2 as pdfium

    images: list[bytes] = []
    document = pdfium.PdfDocument(str(path))
    try:
        for index in range(min(len(document), _max_pages())):
            bitmap = document[index].render(scale=DPI / 72, grayscale=True)
            buffer = io.BytesIO()
            bitmap.to_pil().save(buffer, format="PNG")
            images.append(buffer.getvalue())
    finally:
        document.close()
    return images


def _tesseract(image: bytes) -> str:
    binary = shutil.which(os.getenv("HRM_TESSERACT_BINARY", "tesseract"))
    if not binary:
        return ""
    with tempfile.TemporaryDirectory(prefix="hrm-ocr-") as tmp:
        source = Path(tmp) / "page.png"
        source.write_bytes(image)
        try:
            result = subprocess.run([binary, str(source), "stdout", "-l", os.getenv("HRM_OCR_LANG", "eng"), "--psm", "3"],
                                    capture_output=True, timeout=60, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("Tesseract failed (%s)", type(exc).__name__)
            return ""
    return result.stdout.decode("utf-8", "replace")


def _textract(image: bytes) -> str:
    try:
        import boto3

        from ..settings import get_settings

        client = boto3.client("textract", region_name=get_settings().aws_region)
        response = client.detect_document_text(Document={"Bytes": image})
    except Exception as exc:  # no permission, unsupported region, throttling...
        log.warning("Textract failed (%s)", type(exc).__name__)
        return ""
    return "\n".join(block.get("Text", "") for block in response.get("Blocks", []) if block.get("BlockType") == "LINE")


def _recognise(image: bytes) -> str:
    engine = backend()
    if engine == "tesseract":
        return _tesseract(image)
    if engine == "textract":
        return _textract(_jpeg(image) if len(image) > 9_000_000 else image)
    return ""


def _jpeg(image: bytes) -> bytes:
    """Textract accepts images up to 10 MB; large PNG scans are re-encoded as JPEG."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.open(io.BytesIO(image)).convert("L").save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def ocr_pdf(path: str | Path) -> str:
    if not available():
        return ""
    try:
        pages = _pdf_images(Path(path))
    except Exception as exc:
        log.warning("Could not render the PDF for OCR (%s)", type(exc).__name__)
        return ""
    return "\n".join(_recognise(page) for page in pages)


def ocr_image(path: str | Path) -> str:
    if not available():
        return ""
    try:
        from PIL import Image

        with Image.open(path) as picture:
            picture = picture.convert("L")
            if max(picture.size) < 1600:  # small phone photos: upscale so letters are readable
                factor = 1600 / max(picture.size)
                picture = picture.resize((int(picture.width * factor), int(picture.height * factor)))
            buffer = io.BytesIO()
            picture.save(buffer, format="PNG")
        return _recognise(buffer.getvalue())
    except Exception as exc:
        log.warning("Could not read the image for OCR (%s)", type(exc).__name__)
        return ""
