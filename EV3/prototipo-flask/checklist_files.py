"""Import and export the items of a published technical checklist."""

import re
import unicodedata
from io import BytesIO
from itertools import islice
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

MAX_CHECKLIST_FILE = 2 * 1024 * 1024
MAX_OFFICE_CONTENT = 16 * 1024 * 1024
ITEM_HEADERS = {"actividad", "descripcion", "item", "items", "tarea", "verificacion"}


class InvalidChecklistFile(ValueError):
    pass


def import_items(upload):
    extension = Path(upload.filename).suffix.lower()
    if extension not in {".pdf", ".docx", ".xlsx"}:
        raise InvalidChecklistFile("Seleccione un archivo PDF, Word (.docx) o Excel (.xlsx).")
    data = upload.stream.read(MAX_CHECKLIST_FILE + 1)
    if len(data) > MAX_CHECKLIST_FILE:
        raise InvalidChecklistFile("El archivo debe pesar como máximo 2 MB.")
    try:
        stream = BytesIO(data)
        if extension == ".pdf":
            rows = pdf_rows(stream)
        else:
            with ZipFile(stream) as archive:
                contents = archive.infolist()
                if len(contents) > 512 or sum(entry.file_size for entry in contents) > MAX_OFFICE_CONTENT:
                    raise InvalidChecklistFile("El documento contiene demasiados datos.")
            stream.seek(0)
            rows = word_rows(stream) if extension == ".docx" else excel_rows(stream)
        items = list(islice(rows_to_items(rows), 25))
    except InvalidChecklistFile:
        raise
    except Exception as exc:
        # File readers raise different exceptions for corrupt containers or document data.
        raise InvalidChecklistFile("No se pudo leer el archivo. Revise su formato y vuelva a intentarlo.") from exc
    if not items:
        raise InvalidChecklistFile("No se encontraron ítems de texto. Use una lista, una columna de ítems o un PDF con texto seleccionable.")
    return items


def pdf_rows(stream):
    from pypdf import PdfReader

    reader = PdfReader(stream)
    if reader.is_encrypted or len(reader.pages) > 10:
        raise InvalidChecklistFile("El PDF debe tener texto seleccionable y un máximo de 10 páginas.")
    lines = [line for page in reader.pages for line in page.extract_text().splitlines()]
    if "Clínica del PC" not in lines or "Pauta técnica" not in lines:
        return [[line] for line in lines]
    items = []
    reading_items = False
    for line in lines:
        line = line.strip()
        if line == "Ítem":
            reading_items = True
        elif line == "Clínica del PC" or line.startswith("Página "):
            reading_items = False
        elif reading_items and line:
            if re.match(r"^\d+\.\s+", line):
                items.append(line)
            elif items:
                items[-1] += " " + line
    return [[item] for item in items]


def word_rows(stream):
    from docx import Document
    from docx.table import Table

    for block in Document(stream).iter_inner_content():
        if isinstance(block, Table):
            yield from ([cell.text for cell in row.cells] for row in block.rows)
            yield []
        else:
            yield [block.text]


def excel_rows(stream):
    from openpyxl import load_workbook

    workbook = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
    try:
        for sheet in workbook.worksheets:
            yield from sheet.iter_rows(min_row=1, max_row=250, min_col=1, max_col=24, values_only=True)
            yield []
    finally:
        workbook.close()


def normalized(text):
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(char))


def rows_to_items(rows):
    column = None
    for row in rows:
        if not row:
            column = None
            continue
        cells = [" ".join(str(value).split()) if value is not None else "" for value in row]
        keys = [normalized(cell) for cell in cells]
        header = next((index for index, key in enumerate(keys) if key in ITEM_HEADERS), None)
        if header is not None:
            column = header if len(cells) > 1 else None
            continue
        if column is not None:
            text = cells[column] if column < len(cells) else ""
        else:
            text = next((cell for cell in cells if cell and not cell.isdecimal()), "")
        text = re.sub(r"^(?:\d+[.)]\s*|[•●▪☐□✓–-]\s+)+", "", text)
        key = normalized(text)
        if (text and not text.isdecimal() and key not in {"pauta tecnica", "clinica del pc", "inacap"}
                and not key.startswith(("servicio:", "ano:", "version:", "pagina "))):
            yield text


def checklist_pdf(checklist, items, logo_path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    output = BytesIO()
    title = "Pauta técnica"
    red = colors.HexColor("#bd1028")
    ink = colors.HexColor("#222222")
    document = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=100, bottomMargin=56,
        title=f"{title} - {checklist['activity']}", author="Clínica del PC",
    )
    heading = ParagraphStyle("Heading", fontName="Helvetica-Bold", fontSize=25, leading=30, textColor=ink)
    body = ParagraphStyle("Body", fontName="Helvetica", fontSize=11, leading=15, textColor=ink)
    column = ParagraphStyle("Column", parent=body, fontName="Helvetica-Bold", textColor=colors.white)
    rows = [[Paragraph("Ítem", column)]]
    rows.extend([Paragraph(f"{index}. {escape(item)}", body)] for index, item in enumerate(items, start=1))
    table = Table(rows, colWidths=[document.width], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ink),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f2f2")]),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))

    def page_header(canvas, doc):
        width, height = A4
        canvas.setFillColor(ink)
        canvas.rect(0, height - 72, width, 72, fill=1, stroke=0)
        canvas.drawImage(ImageReader(str(logo_path)), 48, height - 48, width=174, height=29, mask="auto")
        canvas.setFillColor(red)
        canvas.rect(0, height - 75, width, 3, fill=1, stroke=0)
        canvas.setFillColor(ink)
        canvas.setFont("Helvetica", 9)
        canvas.drawString(48, 32, "Clínica del PC")
        canvas.drawRightString(width - 48, 32, f"Página {doc.page}")

    document.build([
        Paragraph(title, heading),
        Spacer(1, 10),
        Paragraph(f"Servicio: {escape(checklist['activity'])}", body),
        Paragraph(f"Año: {checklist['year']} &nbsp;&nbsp; Versión: {checklist['version']}", body),
        Spacer(1, 20),
        table,
    ], onFirstPage=page_header, onLaterPages=page_header)
    output.seek(0)
    return output
