"""Lista zakupów jako plik PDF (A4, dwie kolumny, pola do odhaczania)."""

from __future__ import annotations

import io
from html import escape
from pathlib import Path
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Table,
)

from shopping import group_by_category, purchase_quantity

# Standardowe czcionki PDF nie mają polskich znaków, stąd pliki w repozytorium.
FONTS_DIR = Path(__file__).parent / "fonts"
FONT, FONT_BOLD = "DejaVuSans", "DejaVuSans-Bold"

GREEN, TEXT, MUTED, LINE = map(HexColor, ("#14532d", "#1f2a22", "#56645a", "#cfd8d1"))
MARGIN = 16 * mm
GUTTER = 8 * mm
HEADER_HEIGHT = 20 * mm
FOOTER_HEIGHT = 8 * mm
CHECKBOX = 3.2 * mm

HEADING = ParagraphStyle(
    "heading", fontName=FONT_BOLD, fontSize=10.5, leading=14, textColor=GREEN,
    spaceBefore=9, spaceAfter=3,
)
NAME = ParagraphStyle("name", fontName=FONT, fontSize=8.5, leading=11, textColor=TEXT)
QUANTITY = ParagraphStyle("quantity", parent=NAME, textColor=MUTED, alignment=2)


class Checkbox(Flowable):
    def wrap(self, *_: float) -> tuple[float, float]:
        return CHECKBOX, CHECKBOX

    def draw(self) -> None:
        self.canv.setStrokeColor(MUTED)
        self.canv.setLineWidth(0.7)
        self.canv.roundRect(0, 0, CHECKBOX, CHECKBOX, 0.6 * mm)


def _register_fonts() -> None:
    for name in (FONT, FONT_BOLD):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, FONTS_DIR / f"{name}.ttf"))


def _item_row(item: dict[str, Any], width: float) -> Table:
    box_width = CHECKBOX + 2 * mm
    quantity_width = (width - box_width) * 0.45
    row = Table(
        [[
            Checkbox(),
            Paragraph(escape(item["name"]), NAME),
            Paragraph(escape(purchase_quantity(item)), QUANTITY),
        ]],
        colWidths=[box_width, width - box_width - quantity_width, quantity_width],
    )
    row.setStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ])
    return row


def generate_shopping_list_pdf(
    shopping_list_data: list[dict[str, Any]], title: str = "Lista zakupów"
) -> bytes:
    """PDF z listą zakupów podzieloną na działy.

    `shopping_list_data` to wynik `planner.generate_shopping_list`.
    """
    _register_fonts()
    page_width, page_height = A4
    column = (page_width - 2 * MARGIN - GUTTER) / 2
    height = page_height - 2 * MARGIN - HEADER_HEIGHT - FOOTER_HEIGHT

    def decorate(canvas: Canvas, doc: BaseDocTemplate) -> None:
        top = page_height - MARGIN
        canvas.setFillColor(GREEN)
        canvas.setFont(FONT_BOLD, 15)
        canvas.drawString(MARGIN, top - 12, title)
        canvas.setFillColor(MUTED)
        canvas.setFont(FONT, 8.5)
        canvas.drawString(MARGIN, top - 27, f"Liczba produktów: {len(shopping_list_data)}")
        canvas.setStrokeColor(GREEN)
        canvas.setLineWidth(1)
        canvas.line(MARGIN, top - 35, page_width - MARGIN, top - 35)
        canvas.drawCentredString(page_width / 2, MARGIN, f"Strona {doc.page}")

    frames = [
        Frame(
            MARGIN + index * (column + GUTTER), MARGIN + FOOTER_HEIGHT, column, height,
            leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
        )
        for index in range(2)
    ]
    buffer = io.BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=A4, title=title, author="FIT Przepisy")
    doc.addPageTemplates(PageTemplate(frames=frames, onPage=decorate))

    story: list[Flowable] = []
    for category, items in group_by_category(shopping_list_data).items():
        rows = [_item_row(item, column) for item in items]
        # Nagłówek działu nie zostaje sam na dole kolumny.
        story.append(KeepTogether([Paragraph(escape(category), HEADING), *rows[:2]]))
        story += rows[2:]
    if not story:
        story.append(Paragraph("Lista jest pusta.", NAME))
    doc.build(story)
    return buffer.getvalue()
