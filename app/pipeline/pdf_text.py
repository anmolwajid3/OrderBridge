"""Reading text out of PDF files.

Three methods are available because the work order asks us to compare a
direct text read with a "conversion step":

* ``text``   - plain text straight from the PDF text layer (pdfplumber)
* ``layout`` - text that keeps the visual column layout (pdfplumber layout mode)
* ``vision`` - each page rendered to a PNG image for a vision-capable model

The rule-based reader always uses the word positions (``read_words``).
"""

from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass, field

import pdfplumber

log = logging.getLogger(__name__)

# pypdfium2 (PDFium) is NOT thread-safe: every use must hold this lock,
# otherwise two parallel renders can crash the whole process.
PDFIUM_LOCK = threading.Lock()

# pdfminer prints noisy warnings for some Lidl PDFs ("Can't get Fields array")
logging.getLogger("pdfminer").setLevel(logging.ERROR)


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    page: int


@dataclass
class PdfDocument:
    pages_words: list[list[Word]] = field(default_factory=list)
    plain_text: str = ""
    layout_text: str = ""
    page_count: int = 0

    def all_text(self) -> str:
        return self.plain_text


def is_pdf(data: bytes) -> bool:
    return data[:1024].lstrip().startswith(b"%PDF")


def read_pdf(data: bytes) -> PdfDocument:
    doc = PdfDocument()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        doc.page_count = len(pdf.pages)
        plain_parts, layout_parts = [], []
        for index, page in enumerate(pdf.pages):
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            doc.pages_words.append(
                [Word(w["text"], float(w["x0"]), float(w["x1"]), float(w["top"]), index) for w in words]
            )
            plain_parts.append(page.extract_text() or "")
            try:
                layout_parts.append(page.extract_text(layout=True) or "")
            except Exception:  # pragma: no cover - layout mode is best effort
                layout_parts.append(plain_parts[-1])
        doc.plain_text = "\n\n".join(plain_parts)
        doc.layout_text = "\n\n".join(_strip_layout_blank_lines(t) for t in layout_parts)
    return doc


def _strip_layout_blank_lines(text: str) -> str:
    lines = [line.rstrip() for line in text.splitlines()]
    out: list[str] = []
    blank = 0
    for line in lines:
        if not line.strip():
            blank += 1
            if blank > 1:
                continue
        else:
            blank = 0
        out.append(line)
    return "\n".join(out).strip()


def render_pages_png(data: bytes, dpi: int = 110, max_pages: int = 4) -> list[bytes]:
    """Render pages to PNG images (for the 'vision' method)."""
    import pypdfium2 as pdfium

    images: list[bytes] = []
    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(data)
        try:
            for index in range(min(len(pdf), max_pages)):
                images.append(_page_png(pdf[index], dpi / 72))
        finally:
            pdf.close()
    return images


def _page_png(page, scale: float) -> bytes:
    pil = page.render(scale=scale).to_pil()
    buf = io.BytesIO()
    pil.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_page_png(path: str, page_number: int, scale: float = 1.6) -> bytes | None:
    """One page (1-based) as PNG, or None if the page does not exist."""
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(path)
        try:
            if page_number < 1 or page_number > len(pdf):
                return None
            return _page_png(pdf[page_number - 1], scale)
        finally:
            pdf.close()


def page_count(path: str) -> int:
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(path)
        except Exception:
            return 0
        try:
            return len(pdf)
        finally:
            pdf.close()


def group_lines(words: list[Word], tolerance: float = 2.5) -> list[list[Word]]:
    """Group words into visual lines (same 'top' within tolerance)."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and abs(lines[-1][0].top - word.top) <= tolerance:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w.x0) for line in lines]


def line_text(line: list[Word]) -> str:
    return " ".join(w.text for w in line)
