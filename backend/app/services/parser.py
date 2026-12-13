import re
from dataclasses import dataclass
from typing import Literal

import pymupdf
from bs4 import BeautifulSoup, Tag
from markdown_it import MarkdownIt

_HEADING = re.compile(r"^(?:глава|раздел|параграф|приложение)\b", re.I)
_CLAUSE = re.compile(r"^(\d+(?:[-–]\d+)?(?:\.\d+)*)[.)](?=\s)")
_HTML = re.compile(r"^\s*<(?:!doctype\b|html\b|head\b|body\b|main\b|article\b|div\b|p\b|h[1-6]\b|table\b)", re.I)
_DROP_HTML = ("nav", "header", "footer", "aside", "script", "style", "noscript", "template", "form", "iframe", "svg")


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Block:
    text: str
    original_text: str
    section: str | None
    clause: str | None
    page: int | None
    kind: Literal["heading", "paragraph", "table"]
    start: int
    end: int


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    blocks: list[Block]
    page_count: int | None
    warnings: list[str]


def _normalize(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(re.sub(r"[^\S\n]+", " ", line).strip() for line in value.split("\n")).strip()


class _Builder:
    def __init__(self):
        self.blocks: list[Block] = []
        self.sections: list[tuple[int, str]] = []
        self.clause = None
        self.parent_clause = None

    def append(self, original: str, page: int | None = None, *, heading: int = 0, table_text: str | None = None):
        text = _normalize(original if table_text is None else table_text)
        if not text:
            return
        kind = "paragraph"
        if table_text is not None:
            kind = "table"
        elif heading or _HEADING.match(text):
            kind = "heading"
            heading = heading or (3 if text.casefold().startswith("параграф") else 2)
            while self.sections and self.sections[-1][0] >= heading:
                self.sections.pop()
            self.sections.append((heading, text))
            self.clause = self.parent_clause = None
        elif match := _CLAUSE.match(text):
            number = match[1]
            if match[0].endswith(")") and self.parent_clause:
                self.clause = f"{self.parent_clause}/{number})"
            else:
                self.clause = self.parent_clause = number

        start = self.blocks[-1].end + 2 if self.blocks else 0
        section = " / ".join(title for _, title in self.sections) or None
        self.blocks.append(Block(text, original, section, self.clause, page, kind, start, start + len(text)))

    def document(self, pages: int | None = None, warnings: list[str] | None = None) -> ParsedDocument:
        body = "\n\n".join(block.text for block in self.blocks)
        if not any(char.isalpha() for char in body):
            raise ParseError("no_text_layer" if pages is not None else "empty_document")
        return ParsedDocument(body, self.blocks, pages, warnings or [])


def _html_text(tag: Tag) -> str:
    return tag.get_text()


def _table_rows(table: Tag) -> list[tuple[str, str]]:
    # Expand spans into a grid so a value never loses its category or period.
    if table.find("table"):
        raise ParseError("unsupported_nested_table")
    rows = table.find_all("tr")
    occupied: dict[tuple[int, int], str] = {}
    physical: list[list[str]] = []
    header_rows = 0
    for i, row in enumerate(rows):
        cells = row.find_all(("td", "th"), recursive=False)
        if not cells:
            raise ParseError("malformed_table")
        physical.append([_html_text(cell) for cell in cells])
        col = 0
        for cell in cells:
            while (i, col) in occupied:
                col += 1
            try:
                height, width = int(cell.get("rowspan", 1)), int(cell.get("colspan", 1))
            except (TypeError, ValueError):
                raise ParseError("malformed_table") from None
            if not (1 <= height <= len(rows) - i and 1 <= width <= 64 and col + width <= 64):
                raise ParseError("malformed_table")
            for y in range(i, i + height):
                for x in range(col, col + width):
                    if (y, x) in occupied:
                        raise ParseError("malformed_table")
                    occupied[y, x] = _normalize(_html_text(cell)).replace("\n", " ")
            col += width
        if row.find_parent("thead") or (i == header_rows and all(cell.name == "th" for cell in cells)):
            header_rows = i + 1

    if not occupied:
        raise ParseError("malformed_table")
    width = max(col for _, col in occupied) + 1
    grid = [[occupied.get((i, col), "") for col in range(width)] for i in range(len(rows))]
    if not header_rows and re.match(r"^(?:№|(?:Оценка|Уровень|Категория|Наименование|Направление)\b)", grid[0][0], re.I):
        header_rows = max(int(cell.get("rowspan", 1)) for cell in rows[0].find_all(("td", "th"), recursive=False))
    headers = [" / ".join(dict.fromkeys(grid[i][col] for i in range(header_rows) if grid[i][col]))
               for col in range(width)]
    results = []
    for i, values in enumerate(grid):
        if not any(values):
            continue
        if i < header_rows:
            text = " | ".join(values)
        elif i == header_rows and values == [str(col) for col in range(1, width + 1)]:
            text = "Нумерация столбцов: " + " | ".join(values)
        else:
            text = " | ".join(f"{header}: {value}" if header else value for header, value in zip(headers, values))
        results.append((" | ".join(physical[i]), text))
    return results


def _parse_html(text: str) -> ParsedDocument:
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup.find_all(_DROP_HTML):
        tag.decompose()
    for tag in soup.find_all("br"):
        tag.replace_with("\n")
    body = soup.select_one("main, article") or soup.body or soup
    builder = _Builder()

    def visit(tag: Tag):
        if tag.name == "table":
            if caption := tag.find("caption", recursive=False):
                builder.append(_html_text(caption), heading=4)
            rows = _table_rows(tag)
            if len(rows) == 1 and _HEADING.match(rows[0][1].strip(" |")):
                builder.append(rows[0][0].strip(" |"), heading=2)
            else:
                for original, row in rows:
                    builder.append(original, table_text=row)
        elif re.fullmatch(r"h[1-6]", tag.name):
            builder.append(_html_text(tag), heading=int(tag.name[1]))
        elif tag.name in ("p", "li", "pre", "blockquote") and not tag.find(("p", "table", "ul", "ol")):
            builder.append(_html_text(tag))
        else:
            inline = []
            for child in tag.children:
                if isinstance(child, Tag) and (
                    child.name in ("table", "p", "ul", "ol", "li", "div", "section", "pre", "blockquote", "article")
                    or re.fullmatch(r"h[1-6]", child.name)
                ):
                    builder.append("".join(inline))
                    inline.clear()
                    visit(child)
                elif isinstance(child, Tag):
                    inline.append(_html_text(child))
                else:
                    inline.append(str(child))
            builder.append("".join(inline))

    visit(body)
    return builder.document()


def _parse_pdf(content: bytes) -> ParsedDocument:
    if not content.startswith(b"%PDF-"):
        raise ParseError("format_mismatch")
    builder = _Builder()
    warnings = []
    try:
        with pymupdf.open(stream=content, filetype="pdf") as pdf:
            if pdf.needs_pass or pdf.is_repaired:
                raise ParseError("protected_or_damaged_pdf")
            for number, page in enumerate(pdf, 1):
                fragments = []
                tables = page.find_tables().tables if page.get_drawings() else []
                rectangles = [pymupdf.Rect(table.bbox) for table in tables]
                for table in tables:
                    rows = table.extract()
                    if len(rows) < 2 or not all(any(cell and cell.strip() for cell in row) for row in rows):
                        raise ParseError("unreadable_pdf_table")
                    # PDF table extraction is geometric. Require the cells to account for all text in the table.
                    table_source = page.get_textbox(pymupdf.Rect(table.bbox))
                    table_cells = " ".join(cell for row in rows for cell in row if cell)
                    if sorted(re.findall(r"\w+", table_source)) != sorted(re.findall(r"\w+", table_cells)):
                        raise ParseError("unreadable_pdf_table")
                    for rank, row in enumerate(rows):
                        original = " | ".join(cell or "" for cell in row)
                        fragments.append((table.bbox[1], table.bbox[0], rank, original, True))
                for block in page.get_text("blocks", sort=True):
                    if block[6] != 0 or not block[4].strip():
                        continue
                    rect = pymupdf.Rect(block[:4])
                    if any(r.contains(rect) for r in rectangles):
                        continue
                    if any(r.intersects(rect) for r in rectangles):
                        raise ParseError("unreadable_pdf_table")
                    if not block[4].strip().isdecimal():
                        fragments.append((block[1], block[0], 0, block[4], False))
                if not fragments:
                    warnings.append(f"page_without_text:{number}")
                for _, _, _, text, is_table in sorted(fragments):
                    builder.append(text, number, table_text=text if is_table else None)
            return builder.document(len(pdf), warnings)
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as error:
        raise ParseError("invalid_pdf") from error


def check_format(content: bytes, format: str) -> str:
    if format == "pdf":
        if not content.startswith(b"%PDF-"):
            raise ParseError("format_mismatch")
        return ""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ParseError("invalid_utf8") from None
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text) or text.startswith("%PDF-"):
        raise ParseError("format_mismatch")
    if format == "html" and not _HTML.match(text) or format == "txt" and _HTML.match(text):
        raise ParseError("format_mismatch")
    return text


def parse_document(content: bytes, format: str) -> ParsedDocument:
    if format == "pdf":
        return _parse_pdf(content)
    text = check_format(content, format)
    if format == "html":
        return _parse_html(text)
    if format == "md":
        return _parse_html(MarkdownIt("commonmark", {"html": False}).enable("table").render(text))
    if format != "txt":
        raise ParseError("format_mismatch")
    builder = _Builder()
    for block in re.split(r"\n\s*\n|\n(?=\s*(?:\d+(?:\.\d+)*[.)]\s|Глава\b|Раздел\b|Приложение\b))", text):
        builder.append(block)
    return builder.document()
