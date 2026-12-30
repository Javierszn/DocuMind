import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document as read_docx
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader, PdfWriter

from documind.application.errors import (
    FileTooLarge,
    InvalidDocument,
    ProviderUnavailable,
    ScannedPDF,
)
from documind.application.ports import PageOCR, ParsedDocument
from documind.domain.entities import TextSection

MAX_FILE_SIZE = 15 * 1024 * 1024
TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".txt": "text/plain",
}
ATX = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*$")
UNDERLINE = re.compile(r"^ {0,3}(?:={2,}|-{2,})\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def pdf_sections(
    content: bytes,
    ocr: PageOCR | None,
) -> tuple[list[TextSection], str | None, tuple[int, ...]]:
    if not content.startswith(b"%PDF-"):
        raise InvalidDocument("La firma del archivo PDF no es válida.")
    pdf = PdfReader(BytesIO(content))
    if pdf.is_encrypted:
        raise InvalidDocument("Sube una copia del PDF sin contraseña.")
    sections: list[TextSection] = []
    skipped: list[int] = []
    transcribed: list[int] = []
    for number, page in enumerate(pdf.pages, 1):
        text = page.extract_text()
        if sum(char.isalnum() for char in text) >= 20:
            sections.append(TextSection(text, page_number=number))
        elif ocr is None:
            skipped.append(number)
        else:
            single_page = PdfWriter()
            single_page.add_page(page, excluded_keys=("/Annots", "/AA", "/B"))
            with BytesIO() as buffer:
                single_page.write(buffer)
                transcript = ocr.transcribe_page(buffer.getvalue(), number)
            if any(char.isalnum() for char in transcript):
                sections.append(TextSection(transcript, page_number=number))
                transcribed.append(number)
            else:
                skipped.append(number)

    if skipped and not sections:
        detail = (
            "El PDF es escaneado y no contiene texto digital suficiente. "
            "Activa GEMINI_API_KEY para aplicar OCR."
            if ocr is None
            else "El OCR no encontró texto legible en este PDF escaneado."
        )
        raise ScannedPDF(detail)

    warning = None
    if skipped:
        pages = ", ".join(map(str, skipped[:12]))
        if len(skipped) > 12:
            pages += f" y {len(skipped) - 12} más"
        warning = f"Páginas omitidas ({pages}) por falta de texto legible."
        if ocr is None:
            warning += " Activa GEMINI_API_KEY para aplicar OCR."
    return sections, warning, tuple(transcribed)


def docx_sections(content: bytes) -> list[TextSection]:
    if not content.startswith(b"PK\x03\x04"):
        raise InvalidDocument("La firma del archivo DOCX no es válida.")
    with ZipFile(BytesIO(content)) as archive:
        if "word/document.xml" not in archive.namelist():
            raise InvalidDocument("El archivo no contiene un documento de Word.")
        if sum(entry.file_size for entry in archive.infolist()) > 75 * 1024 * 1024:
            raise InvalidDocument("El DOCX supera el tamaño de extracción permitido.")
    workbook = read_docx(BytesIO(content))
    sections = SectionBuilder()
    for block in workbook.iter_inner_content():
        if isinstance(block, Paragraph) and block.text.strip():
            style = block.style.name.casefold() if block.style and block.style.name else ""
            if style.startswith(("heading", "título")) or style == "title":
                sections.heading(block.text.strip())
            else:
                sections.lines.extend([block.text, ""])
        elif isinstance(block, Table):
            sections.lines.extend(" | ".join(cell.text for cell in row.cells) for row in block.rows)
            sections.lines.append("")
    return sections.finish()


class SectionBuilder:
    def __init__(self) -> None:
        self.title: str | None = None
        self.lines: list[str] = []
        self.sections: list[TextSection] = []

    def heading(self, title: str) -> None:
        self.flush()
        self.title = title

    def flush(self) -> None:
        text = "\n".join(self.lines).strip()
        if text:
            self.sections.append(TextSection(text, section_title=self.title))
        self.lines.clear()

    def finish(self) -> list[TextSection]:
        self.flush()
        return self.sections


def text_sections(content: bytes, markdown: bool) -> list[TextSection]:
    encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = content.decode(encoding)
    if any(ord(char) < 32 and char not in "\t\r\n\f" for char in text):
        raise InvalidDocument("Guarda el archivo como texto UTF-8.")
    lines = text.splitlines()
    nonempty_end = next(
        (position for position in range(len(lines), 0, -1) if lines[position - 1].strip()), 0
    )
    sections = SectionBuilder()
    fence: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        marker = FENCE.match(line) if markdown else None
        if marker and fence is None:
            fence = marker[1]
        elif marker and marker[1].startswith(fence or ""):
            fence = None
        elif fence is None:
            atx = ATX.match(line)
            if atx:
                sections.heading(re.sub(r"\s+#+$", "", atx[1]))
                continue
            if line.strip() and index < len(lines) and UNDERLINE.match(lines[index]):
                sections.heading(line.strip())
                index += 1
                continue
            if (
                not markdown
                and 2 < len(line.strip()) < 85
                and (line.isupper() or line.rstrip().endswith(":"))
                and index < nonempty_end
            ):
                sections.heading(line.strip())
                continue
        sections.lines.append(line)
    return sections.finish()


class LocalFiles:
    def __init__(self, folder: Path, ocr: PageOCR | None = None) -> None:
        self.folder = folder
        self.ocr = ocr
        folder.mkdir(parents=True, exist_ok=True)

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
        extension = Path(filename).suffix.lower()
        if len(content) > MAX_FILE_SIZE:
            raise FileTooLarge("El archivo supera el límite de 15 MB.")
        if extension not in TYPES or len(filename) > 240 or not filename.isprintable():
            raise InvalidDocument("Elige un archivo PDF, DOCX, MD o TXT con un nombre válido.")
        try:
            if extension == ".pdf":
                sections, warning, pages = pdf_sections(content, self.ocr)
                if sections:
                    return ParsedDocument(filename, TYPES[extension], sections, warning, pages)
            elif extension == ".docx":
                sections = docx_sections(content)
            else:
                sections = text_sections(content, markdown=extension == ".md")
        except (InvalidDocument, ProviderUnavailable):
            raise
        except Exception as exc:
            raise InvalidDocument(
                "No se pudo leer el archivo. Verifica su formato y contenido."
            ) from exc
        if not any(section.text.strip() for section in sections):
            raise InvalidDocument("No se encontró texto extraíble en el documento.")
        return ParsedDocument(filename, TYPES[extension], sections)

    def path(self, document_id: str) -> Path:
        return self.folder / document_id

    def save(self, document_id: str, content: bytes) -> None:
        temporary = self.folder / f"{document_id}.upload"
        temporary.write_bytes(content)
        temporary.replace(self.path(document_id))

    def delete(self, document_id: str) -> None:
        self.path(document_id).unlink(missing_ok=True)
        (self.folder / f"{document_id}.upload").unlink(missing_ok=True)
