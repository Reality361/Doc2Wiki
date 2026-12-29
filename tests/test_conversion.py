from io import BytesIO
import json

import pytest
from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Table, TableStyle

from doc2wiki.store import open_wiki


def sample_image():
    stream = BytesIO()
    Image.new("RGB", (16, 12), "#336b60").save(stream, format="PNG")
    return stream.getvalue()


def word(path, image):
    document = Document()
    document.add_heading("DOCX specimen", level=1)
    document.add_picture(BytesIO(image))
    table = document.add_table(rows=2, cols=2)
    for cell, value in zip([cell for row in table.rows for cell in row.cells],
                           ["Header", "Value", "DOCX table", "42"]):
        cell.text = value
    document.save(path)


def slides(path, image):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "PPTX specimen"
    slide.shapes.add_picture(BytesIO(image), Inches(1), Inches(2))
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1)).table
    for cell, value in zip(table.iter_cells(), ["Header", "Value", "PPTX table", "42"]):
        cell.text = value
    deck.save(path)


def pdf(path, image):
    document = Canvas(str(path))
    document.drawString(60, 720, "PDF specimen")
    document.drawImage(ImageReader(BytesIO(image)), 60, 650)
    table = Table([["Header", "Value"], ["PDF table", "42"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    table.wrapOn(document, 500, 500)
    table.drawOn(document, 60, 550)
    document.save()


@pytest.mark.parametrize(("format", "write"), [("docx", word), ("pptx", slides), ("pdf", pdf)])
def test_real_file_converts_offline_with_text_table_and_image(tmp_path, monkeypatch, format, write):
    def blocked(*args, **kwargs):
        pytest.fail("Conversion attempted an HTTP request.")

    monkeypatch.setattr("requests.sessions.Session.request", blocked)
    root = tmp_path / "测试 [wiki]"
    path = tmp_path / f"资料 & 测试.{format}"
    write(path, sample_image())
    original = path.read_bytes()
    with open_wiki(root, tmp_path / "local") as wiki:
        plan_id, plan = wiki.save_plan([path], "")
        assert not root.exists()
        wiki.apply(plan_id)
    [record] = json.loads((root / "sources.json").read_text(encoding="utf-8"))["documents"]
    note = (root / record["note"]).read_text(encoding="utf-8")
    assert f"{format.upper()} specimen" in note
    assert any(line.startswith("|") and f"{format.upper()} table" in line for line in note.splitlines())
    assert path.read_bytes() == original
    [image] = record["assets"]
    assert f"](../{image})" in note
    with Image.open(root / image) as extracted:
        assert extracted.size == (16, 12)
