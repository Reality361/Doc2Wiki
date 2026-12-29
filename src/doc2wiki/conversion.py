"""Convert text with MarkItDown and extract local document assets."""

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePosixPath
from xml.etree import ElementTree
from zipfile import ZipFile

IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
FORMATS = {".docx", ".pptx", ".pdf"}


@dataclass
class Conversion:
    markdown: str
    assets: dict[str, bytes] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    references: set[str] = field(default_factory=set)


def convert(data: bytes, extension: str) -> Conversion:
    from markitdown import MarkItDown, StreamInfo

    result = Conversion(
        MarkItDown().convert_stream(
            BytesIO(data), stream_info=StreamInfo(extension=extension)
        ).markdown.strip()
    )
    if extension == ".pdf":
        pdf_extras(data, result)
    else:
        office_extras(data, extension, result)
    if not result.markdown:
        result.warnings.append("MarkItDown returned no text. Review the original.")
    return result


def office_extras(data: bytes, extension: str, result: Conversion) -> None:
    media_root = {"docx": "word/media/", "pptx": "ppt/media/"}[extension[1:]]
    unsupported = set()
    with ZipFile(BytesIO(data)) as package:
        for member in sorted(package.namelist()):
            if member.endswith(".rels"):
                for relation in ElementTree.fromstring(package.read(member)):
                    kind = relation.get("Type", "").rsplit("/", 1)[-1]
                    if kind == "hyperlink" and relation.get("TargetMode") == "External":
                        result.references.add(relation.get("Target", ""))
            if not member.startswith(media_root) or member.endswith("/"):
                continue
            suffix = PurePosixPath(member).suffix.lower()
            if suffix not in IMAGE_TYPES:
                unsupported.add(suffix or "(no extension)")
                continue
            name = f"image-{len(result.assets) + 1:03}{suffix}"
            result.assets[name] = package.read(member)
    if unsupported:
        result.warnings.append(f"Unsupported embedded media: {', '.join(sorted(unsupported))}.")


def pdf_extras(data: bytes, result: Conversion) -> None:
    import pdfplumber
    from pypdf import PdfReader

    for page_number, page in enumerate(PdfReader(BytesIO(data)).pages, 1):
        for item_number, image_id in enumerate(page.images.keys(), 1):
            try:
                image = page.images[image_id]
                suffix = PurePosixPath(image.name).suffix.lower()
                if suffix in IMAGE_TYPES:
                    payload = image.data
                else:
                    if image.image is None:
                        raise ValueError("Image cannot be decoded.")
                    output = BytesIO()
                    image.image.convert("RGBA").save(output, format="PNG")
                    payload, suffix = output.getvalue(), ".png"
                name = f"page-{page_number:03}-image-{item_number:03}{suffix}"
                result.assets[name] = payload
            except Exception:
                result.warnings.append(f"Could not extract image {item_number} on PDF page {page_number}.")
        annotations = page.get("/Annots")
        for reference in annotations.get_object() if annotations else []:
            action = reference.get_object().get("/A")
            if action:
                uri = action.get_object().get("/URI")
                if isinstance(uri, str):
                    result.references.add(uri)

    tables = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        for page in pdf.pages:
            try:
                page_tables = page.extract_tables()
            except Exception:
                result.warnings.append(f"Could not detect tables on PDF page {page.page_number}.")
                continue
            for number, table in enumerate(page_tables, 1):
                if table and any(table):
                    tables.append(f"### Page {page.page_number}, table {number}\n\n{table_markdown(table)}")
    if tables:
        result.markdown += "\n\n## Extracted PDF tables\n\n" + "\n\n".join(tables)
    result.warnings.append("Review PDF reading order and tables against the original. OCR is unavailable.")


def table_markdown(table: list[list[str | None]]) -> str:
    width = max(map(len, table))

    def row_line(row: list[str | None]) -> str:
        cells = [(cell or "").replace("|", r"\|").replace("\n", " ") for cell in row]
        cells.extend([""] * (width - len(row)))
        return "| " + " | ".join(cells) + " |"

    rows = [row_line(row) for row in table]
    rows.insert(1, row_line(["---"] * width))
    return "\n".join(rows)
