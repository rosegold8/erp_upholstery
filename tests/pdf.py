"""Lectura de los PDF generados, para comprobar su contenido."""
from pathlib import Path

from pypdf import PdfReader


def pdf_pages(path: Path) -> list[str]:
    """Texto de cada página, sin los espacios duros que evitan partir los importes."""
    return [page.extract_text().replace("\u00a0", " ") for page in PdfReader(path).pages]


def pdf_text(path: Path) -> str:
    return "\n".join(pdf_pages(path))
