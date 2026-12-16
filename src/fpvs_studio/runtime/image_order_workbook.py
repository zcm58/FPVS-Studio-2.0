"""An Excel view of the image-order evidence, generated after playback."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import lru_cache
from io import BytesIO
from itertools import islice
from math import ceil
from operator import itemgetter
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook  # type: ignore[import-untyped]
from openpyxl.cell import Cell  # type: ignore[import-untyped]
from openpyxl.formatting.rule import FormulaRule  # type: ignore[import-untyped]
from openpyxl.styles import (  # type: ignore[import-untyped]
    Alignment,
    Border,
    Font,
    PatternFill,
    Side,
)
from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

from fpvs_studio.runtime.research_io import save_workbook_atomically
from fpvs_studio.runtime.workbook_layout import _text_width, _wrapped_lines

_INK = "19384D"
_TEAL = "106966"
_WARNING = "972A1D"
_ALERT = "FFDBCC"


def _highlight(sheet: Any, header: list[str], last: int, reference: int) -> None:
    """Use relative Excel references so new values and filtering retain the comparison."""
    ref = get_column_letter(reference)
    end = next((i for i, name in enumerate(header) if name.startswith("Incomplete ")), len(header))

    def mark(start: int, stop: int, formula: str) -> None:
        left = get_column_letter(start)
        sheet.conditional_formatting.add(
            f"{left}2:{get_column_letter(stop)}{last}",
            FormulaRule(
                formula=[formula], font=Font(bold=True, color=_WARNING),
                fill=PatternFill("solid", fgColor=_ALERT, bgColor=_ALERT),
            ),
        )

    if end > reference:
        cell = get_column_letter(reference + 1) + "2"
        mark(reference + 1, end, f'AND({cell}<>"",NOT(EXACT({cell},${ref}2)))')
    if end < len(header):
        # A partial interval and a missing result are not themselves a mismatch.
        cell = get_column_letter(end + 1) + "2"
        mark(end + 1, len(header), f'AND(LEFT({cell},2)="! ",NOT(EXACT({cell},${ref}2)))')


class _ImageWorkbook:
    """Use the ordinary workbook writer for styles, filters, rules and the sheet header.

    The large rectangular body contains only literal text and positive integers.
    Stream these rows into the package without building a second in-memory copy
    of every image as an Excel cell object.
    """

    def __init__(self, header: list[str], rows: Iterable[list[object]]) -> None:
        self.book = Workbook()
        sheet = self.book.active
        sheet.title = "Image Order"
        sheet.sheet_properties.tabColor = _TEAL
        sheet.sheet_view.showGridLines = False
        sheet.sheet_format.defaultRowHeight = 19
        sheet.row_dimensions[1].height = 26
        ref = header.index("Reference") + 1
        if len(header) > 16_384:
            raise ValueError("The image order exceeds Excel's column limit.")
        sheet.freeze_panes = get_column_letter(ref + 1) + "2"
        sheet.append(header)
        for c in sheet[1]:
            c.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=_TEAL if c.column == ref else _INK)
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = Border(right=Side(style="thin", color="FFFFFF"))

        self.rows = list(rows)
        last = len(self.rows) + 1
        if not self.rows or last > 1_048_576:
            raise ValueError("The image order is outside Excel's worksheet limits.")
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(header))}{last}"
        _highlight(sheet, header, last, ref)
        sheet.cell(last, len(header))

        # Compile a pair of cell styles per column. Reuse the same XML fragments
        # for repeated values instead of formatting every filename in every run.
        regular = _styles(sheet, "left")
        centered = _styles(sheet, "center")
        reference = _styles(sheet, "left", reference=True)
        self.prefixes: list[list[str]] = [[], []]
        self.tall: dict[int, int] = {}
        for i, name in enumerate(header):
            letter = get_column_letter(i + 1)
            values = set(map(itemgetter(i), self.rows))
            limit = 30 if i == 0 else 48
            widest = max(map(_width, values))
            width = max(12, ceil(_text_width(name)) + 6, min(limit, widest + 4))
            sheet.column_dimensions[letter].width = width
            if widest + 3 > width or any("\n" in str(v) for v in values):
                heights = {v: _height(str(v), width) for v in values}
                for number, row in enumerate(self.rows, 2):
                    height = heights[row[i]]
                    if height > self.tall.get(number, 19):
                        self.tall[number] = height
            styles = reference if name == "Reference" else (
                centered if name in {"Repeat", "Position", "Type"} else regular
            )
            for column, style in zip(self.prefixes, styles, strict=True):
                prefix = f'<c r="{letter}\0" s="{style}"'
                column.append(prefix)

    def close(self) -> None:
        self.book.close()

    def save(self, path: Path) -> None:
        template = BytesIO()
        self.book.save(template)
        with ZipFile(template) as source, ZipFile(
            path, "w", compression=ZIP_DEFLATED, compresslevel=1,
        ) as out:
            for name in source.namelist():
                content = source.read(name)
                if name != "xl/worksheets/sheet1.xml":
                    out.writestr(name, content)
                    continue
                start, header_end, _ = content.partition(b"</row>")
                _, data_end, end = content.partition(b"</sheetData>")
                if not header_end or not data_end:
                    raise ValueError("Invalid image order sheet template.")
                with out.open(name, "w") as target:
                    target.write(start + header_end)
                    # Batch writes to avoid a ZIP compression call for every position.
                    rows = (self._row(i, row) for i, row in enumerate(self.rows, 2))
                    while chunk := list(islice(rows, 128)):
                        target.write("".join(chunk).encode())
                    target.write(data_end + end)

    def _row(self, number: int, row: list[object]) -> str:
        cells = "".join(map(_cell, self.prefixes[number % 2], row))
        # A null cannot occur in a valid label. Fill all cell addresses in one pass.
        cells = cells.replace("\0", str(number))
        custom = f' ht="{self.tall[number]}" customHeight="1"' if number in self.tall else ""
        return f'<row r="{number}"{custom}>{cells}</row>'


def _styles(sheet: Any, alignment: str, *, reference: bool = False) -> list[int]:
    styles = []
    for fill in (("EAF6F5", "DEF0EF") if reference else ("FFFFFF", "F3F7FA")):
        cell = Cell(sheet)
        cell.font = Font(name="Arial", size=10, color=_INK)
        cell.alignment = Alignment(horizontal=alignment, vertical="center", wrap_text=True)
        cell.fill = PatternFill("solid", fgColor=fill)
        styles.append(cell.style_id)
    return styles


def _height(text: str, width: int) -> int:
    lines = sum(_wrapped_lines(line, width - 3) for line in text.split("\n"))
    return min(409, 16 * lines + 3)


@lru_cache(maxsize=8192)
def _width(value: object) -> int:
    return ceil(max((_text_width(line) for line in str(value).split("\n")), default=0))


@lru_cache(maxsize=8192)
def _cell(prefix: str, value: object) -> str:
    return prefix + _literal(value) if value != "" else ""


@lru_cache(maxsize=8192)
def _literal(value: object) -> str:
    if isinstance(value, int):
        return f"><v>{value}</v></c>"
    text = str(value)
    if len(text) > 32767 or any(
        ord(c) in (0xFFFE, 0xFFFF) or (ord(c) < 32 and c not in "\t\n\r") for c in text
    ):
        raise ValueError("An image order label cannot be represented in Excel.")
    space = ' xml:space="preserve"' if text != text.strip() else ""
    encoded = escape(text, {"\r": "&#13;"})
    return f' t="inlineStr"><is><t{space}>{encoded}</t></is></c>'


def save_image_order_workbook(
    path: Path, header: list[str], rows: Iterable[list[object]], *,
    before_replace: Callable[[Path], None],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    save_workbook_atomically(
        _ImageWorkbook(header, rows), path, before_replace=before_replace,
    )
