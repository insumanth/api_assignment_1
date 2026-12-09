"""Build the assignment report (<groupid>.docx) from the Markdown sections.

    uv run python report/build_report.py         # report/build/<group>.docx (original look)
    uv run python report/build_report.py --v2    # report/build/<group>_v2.docx (page border,
                                                 # running header, sections on new pages,
                                                 # lighter tables)

Inputs
  report/group.json          group id, members, contributions, links (git-ignored;
                             copy report/group.example.json)
  report/sections/*.md       report text (in SECTION_ORDER)
  outputs/charts/*.png       charts from the latest pipeline run      [[chart: name | caption]]
  report/build/figures/*.png architecture diagrams (report/diagrams.py) [[diagram: name | caption]]
  report/screenshots/*.png   screenshots taken by the group            [[screenshot: name | caption]]

Output: report/build/<group_id>.docx. Missing screenshots become red placeholders and
are listed at the end, so the report is never submitted with a gap unnoticed.
Open the file in Word, update the table of contents (right-click > Update Field), then
export to PDF.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "report"
SECTIONS = REPORT / "sections"
CHARTS = ROOT / "outputs" / "charts"
DIAGRAMS = REPORT / "build" / "figures"
SCREENSHOTS = REPORT / "screenshots"
BUILD = REPORT / "build"

SECTION_ORDER = [
    "0_summary.md",
    "2_architecture.md",
    "1_1_business_understanding.md",
    "1_2_data_ingestion.md",
    "1_3_preprocessing.md",
    "1_4_eda.md",
    "ml_model.md",
    "1_5_dataops.md",
    "3_api_access.md",
    "web_dashboard.md",
    "9_insights.md",
    "appendix.md",
]

NAVY = RGBColor(0x1F, 0x3A, 0x5F)
GREY = RGBColor(0x5F, 0x63, 0x68)
RED = RGBColor(0xC6, 0x2F, 0x30)
HEADER_FILL = "1F3A5F"
CODE_FILL = "F3F4F6"
NOTE_FILL = "EAF3FD"
CONTENT_WIDTH = Cm(16.5)
MONO = "Menlo"  # monospace for code; ships with macOS, embedded when exported to PDF

# v2 look: page border, running header, main sections on a new page, lighter tables
BORDER_COLOR = "1F3A5F"
TABLE_LINE = "C9CED6"
ZEBRA_FILL = "EDF1F6"
# v4: display size per image (max width cm, max height cm). The width used is the
# largest that respects both limits for the image's aspect ratio; files are not changed.
# Page body is ~25.7 cm tall: 2 per page -> ~11 cm high, 3 per page -> ~7.2 cm high.
TWO_PER_PAGE, THREE_PER_PAGE = 11.0, 7.2
DISPLAY_SIZE_PREFIX = {
    "pc_": (16.5, TWO_PER_PAGE),  # Prefect Cloud
    "term_": (16.5, TWO_PER_PAGE),  # terminal output
    "pm_": (16.5, THREE_PER_PAGE),  # Postman
    "vs_": (16.5, 13.5),  # VS Code: code evidence, shown large
    "db_": (16.5, 10.0),  # dashboard
}
DISPLAY_SIZE = {
    # most important evidence: shown larger
    "pc_04_run_graph": (16.5, 12.5),  # every task of a run, the graph and logs
    "pm_07_runner": (16.5, 9.0),  # all 49 Postman tests passing
    "09_pearson_heatmap": (15.5, 14.0),  # dense labels need room
    "04_cancellation_by_category": (16.5, 10.0),
    "05_cancellation_by_bins": (16.5, 10.0),
    "architecture": (16.5, 9.0),
    "pipeline": (15.0, 13.5),
    # supporting evidence: shown smaller
    "pc_06_logs": (15.0, 9.0),
    "pc_10_alert_email": (13.0, 5.0),
    "term_02_api_checks": (15.0, 7.0),
    "db_04_swagger": (14.0, 9.0),
    "01_target_balance": (11.0, 6.0),
    "02_numeric_distributions": (16.0, 9.0),
    "03_categorical_counts": (16.0, 9.0),
    "06_boxplots_by_outcome": (15.0, 7.0),
    "07_monthly_cancellation": (15.0, 7.0),
    "08_lead_time_vs_adr": (12.0, 8.5),
    "10_cramers_v_heatmap": (12.0, 11.0),
    "11_feature_importance": (16.5, 6.5),
    "12_roc_curves": (10.0, 9.0),
    "13_confusion_matrices": (15.0, 7.0),
    "14_model_comparison": (13.0, 7.0),
}
CHART_DEFAULT = (15.0, 9.5)

NO_PAGE_BREAK = {  # level-1 headings that continue on the same page
    "Contents",
    "Technology Stack",
    "Project Structure",
    "Limitations and Assumptions",
    "Appendix B: Code and Video Access",
}

INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\)|<https?://[^>]+>)")
MARKER = re.compile(r"^\[\[(chart|diagram|screenshot):\s*([\w-]+)\s*\|\s*(.+?)\]\]$")
NUMERIC = re.compile(r"^[−\-+]?[\d,.]+%?( s)?$|^\*\*[\d,.]+%?\*\*$")


class ReportBuilder:
    def __init__(
        self,
        group: dict,
        *,
        v2: bool = False,
        preview: bool = False,
        suffix: str = "",
        sized_images: bool = False,
    ) -> None:
        self.group = group
        self.sized_images = sized_images  # v4: per-image display sizes
        self.short_toc = sized_images  # v4: pre-filled contents, main sections only
        self._toc_anchor = None  # paragraph the v4 contents list goes after
        self._toc_entries: list[tuple[str, str]] = []  # (heading text, bookmark name)
        self.v2 = v2 or preview
        self.suffix = suffix or ("_v2" if v2 else "")
        self.preview = preview  # one-section extract: border and header on page 1 too
        self.doc = Document()
        self.figure_no = 0
        self.missing: list[str] = []
        self._num_id: int | None = None  # current numbered-list sequence
        self._setup()

    # --- document setup ----------------------------------------------------------------

    def _setup(self) -> None:
        section = self.doc.sections[0]
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width, section.page_height = Cm(21.0), Cm(29.7)
        for side in ("left_margin", "right_margin"):
            setattr(section, side, Cm(2.25))
        section.top_margin = section.bottom_margin = Cm(2.0)

        styles = self.doc.styles
        normal = styles["Normal"]
        normal.font.name = "Calibri"
        normal.font.size = Pt(10.5)
        normal.paragraph_format.space_after = Pt(6)
        normal.paragraph_format.line_spacing = 1.1
        for level, size in [(1, 16), (2, 13), (3, 11.5)]:
            st = styles[f"Heading {level}"]
            st.font.name = "Calibri"
            st.font.size = Pt(size)
            st.font.bold = True
            st.font.color.rgb = NAVY
            st.paragraph_format.space_before = Pt(14 if level == 1 else 10)
            st.paragraph_format.space_after = Pt(6)
            st.paragraph_format.keep_with_next = True

        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = footer.add_run(f"Group {self.group['group_id']} · Hotel Cancellation DataOps · page ")
        run.font.size, run.font.color.rgb = Pt(8.5), GREY
        self._field(footer, "PAGE", size=8.5)

        if self.v2:
            self._v2_page(section)

        settings = self.doc.settings.element
        update = OxmlElement("w:updateFields")
        update.set(qn("w:val"), "true")  # Word offers to refresh the table of contents
        settings.append(update)

    def _v2_page(self, section) -> None:
        """Thin navy page border and a running header with a rule under it. Both are left
        off the cover page (different first page)."""
        borders = OxmlElement("w:pgBorders")
        borders.set(qn("w:offsetFrom"), "page")
        if not self.preview:
            borders.set(qn("w:display"), "notFirstPage")
        for side in ("top", "left", "bottom", "right"):
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), "6")  # eighths of a point: 0.75 pt
            el.set(qn("w:space"), "24")
            el.set(qn("w:color"), BORDER_COLOR)
            borders.append(el)
        sect_pr = section._sectPr
        sect_pr.find(qn("w:pgMar")).addnext(borders)

        section.different_first_page_header_footer = not self.preview
        section.header_distance = Cm(1.2)
        header = section.header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        run = header.add_run(
            "Hotel Booking Cancellation · Cloud DataOps Pipeline with API Access"
            f"   |   Group {self.group['group_id']}"
        )
        run.font.size, run.font.color.rgb = Pt(8.5), GREY
        p_bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for key, value in [("val", "single"), ("sz", "4"), ("space", "4"), ("color", BORDER_COLOR)]:
            bottom.set(qn(f"w:{key}"), value)
        p_bdr.append(bottom)
        header._p.get_or_add_pPr().append(p_bdr)

    def _after_page_break(self) -> bool:
        """True when the last block in the document is an explicit page break."""
        blocks = [el for el in self.doc.element.body if el.tag != qn("w:sectPr")]
        if not blocks:
            return True
        return any(br.get(qn("w:type")) == "page" for br in blocks[-1].iter(qn("w:br")))

    @staticmethod
    def _fit_columns(table, rows: list[list[str]]) -> None:
        """Share the page width between columns by content: long text gets room, number
        columns stay narrow, and no column is narrower than its longest single word."""

        def visible(text: str) -> str:
            return re.sub(r"[*`]|\[([^\]]+)\]\([^)]+\)", r"\1", text)

        weights = []
        for col in range(len(rows[0])):
            cells = [visible(r[col]) for r in rows if col < len(r)]
            longest_text = max(len(c) for c in cells[1:]) if len(cells) > 1 else 0
            longest_word = max((len(w) for c in cells for w in c.split()), default=0)
            header = len(cells[0]) * 0.6  # headers may wrap onto two lines
            weights.append(max(min(max(longest_text, header), 42), longest_word, 4))
        total = sum(weights)
        min_width = Cm(1.4)
        widths = [max(int(CONTENT_WIDTH * w / total), min_width) for w in weights]
        scale = CONTENT_WIDTH / sum(widths)
        widths = [int(w * scale) for w in widths]
        table.autofit = False
        for col, width in zip(table.columns, widths, strict=True):
            col.width = width
            for cell in col.cells:
                cell.width = width

    def _v2_table(self, table) -> None:
        """Light grid lines, roomier cells, zebra rows, header row repeated on page breaks."""
        tbl_pr = table._tbl.tblPr
        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el = OxmlElement(f"w:{side}")
            for key, value in [
                ("val", "single"),
                ("sz", "4"),
                ("space", "0"),
                ("color", TABLE_LINE),
            ]:
                el.set(qn(f"w:{key}"), value)
            borders.append(el)
        tbl_pr.append(borders)
        margins = OxmlElement("w:tblCellMar")
        for side, width in [("top", 50), ("bottom", 50), ("left", 100), ("right", 100)]:
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:w"), str(width))
            el.set(qn("w:type"), "dxa")
            margins.append(el)
        tbl_pr.append(margins)
        header_row = table.rows[0]._tr.get_or_add_trPr()
        repeat = OxmlElement("w:tblHeader")
        repeat.set(qn("w:val"), "true")
        header_row.append(repeat)
        for i, row in enumerate(table.rows[1:], start=1):
            if i % 2 == 0:
                for cell in row.cells:
                    self._shade(cell._tc, ZEBRA_FILL)

    @staticmethod
    def _mono(run, size: float) -> None:
        """Monospace for every script (Word otherwise falls back per character range)."""
        run.font.name = MONO
        run.font.size = Pt(size)
        fonts = run._r.get_or_add_rPr().get_or_add_rFonts()
        for attr in ("ascii", "hAnsi", "cs", "eastAsia"):
            fonts.set(qn(f"w:{attr}"), MONO)

    def _field(self, paragraph, instruction: str, size: float = 10.5) -> None:
        run = paragraph.add_run()
        run.font.size = Pt(size)
        for tag, text in [("begin", None), (None, instruction), ("separate", None), ("end", None)]:
            if tag:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), tag)
                if tag == "begin" and instruction.startswith("TOC"):
                    el.set(qn("w:dirty"), "true")  # Word rebuilds the TOC when opening
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = f" {text} "
            run._r.append(el)

    @staticmethod
    def _shade(element, fill: str) -> None:
        props = (
            element.get_or_add_tcPr()
            if hasattr(element, "get_or_add_tcPr")
            else element.get_or_add_pPr()
        )
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        props.append(shd)

    # --- inline text -------------------------------------------------------------------

    def _inline(self, paragraph, text: str, size: float | None = None, bold: bool = False) -> None:
        for part in INLINE.split(text):
            if not part:
                continue
            run_bold, italic, mono = bold, False, False
            if part.startswith("**") and part.endswith("**"):
                if "`" in part:  # bold text with code inside: format the inside too
                    self._inline(paragraph, part[2:-2], size=size, bold=True)
                    continue
                part, run_bold = part[2:-2], True
            elif part.startswith("`") and part.endswith("`"):
                part, mono = part[1:-1], True
            elif part.startswith("<http") and part.endswith(">"):
                part = part[1:-1]
            elif part.startswith("[") and "](" in part:
                label, url = part[1:].split("](", 1)
                url = url[:-1]
                part = label if label == url or url.startswith("#") else f"{label} ({url})"
            elif part.startswith("*") and part.endswith("*") and len(part) > 2:
                part, italic = part[1:-1], True
            run = paragraph.add_run(part)
            run.bold, run.italic = run_bold, italic
            if mono:
                self._mono(run, (size or 10.5) - 1.5)
            elif size:
                run.font.size = Pt(size)

    def _fill(self, text: str) -> str:
        return text.replace("{{repo_url}}", self.group.get("repo_url") or "TO ADD").replace(
            "{{video_url}}", self.group.get("video_url") or "TO ADD"
        )

    # --- blocks ------------------------------------------------------------------------

    def heading(self, text: str, level: int) -> None:
        new_page = (
            self.v2 and level == 1 and text not in NO_PAGE_BREAK and not self._after_page_break()
        )
        h = self.doc.add_heading("", level=min(level, 3))
        heading_size = {1: 16, 2: 13, 3: 11.5}[min(level, 3)]
        self._inline(h, text)  # renders `code` in headings as monospace, not backticks
        for run in h.runs:
            if run.font.name == MONO:
                self._mono(run, heading_size - 2)
        if new_page:
            h.paragraph_format.page_break_before = True
        if self.short_toc and level == 1 and text not in ("Member Contributions", "Contents"):
            name = f"_Toc_s{len(self._toc_entries) + 1}"
            start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
            for el in (start, end):
                el.set(qn("w:id"), str(900 + len(self._toc_entries)))
            start.set(qn("w:name"), name)
            h._p.insert(1 if h._p.pPr is not None else 0, start)
            h._p.append(end)
            self._toc_entries.append((h.text, name))

    def paragraph(self, text: str) -> None:
        self._inline(self.doc.add_paragraph(), text)

    def _new_number_sequence(self) -> int:
        """A fresh numbering instance (starting at 1) based on the List Number style."""
        numbering = self.doc.part.numbering_part.numbering_definitions._numbering
        style_num_id = self.doc.styles["List Number"].element.pPr.numPr.numId.val
        abstract_id = numbering.num_having_numId(style_num_id).abstractNumId.val
        num = numbering.add_num(abstract_id)
        num.add_lvlOverride(ilvl=0).add_startOverride(1)
        return num.numId

    def bullet(self, text: str, numbered: bool = False, restart: bool = False) -> None:
        p = self.doc.add_paragraph(style="List Number" if numbered else "List Bullet")
        if numbered:
            if restart or self._num_id is None:
                self._num_id = self._new_number_sequence()
            num_pr = p._p.get_or_add_pPr().get_or_add_numPr()
            num_pr.get_or_add_ilvl().val = 0
            num_pr.get_or_add_numId().val = self._num_id
        p.paragraph_format.space_after = Pt(3)
        self._inline(p, text)

    def note(self, text: str) -> None:
        p = self.doc.add_paragraph()
        self._shade(p._p, NOTE_FILL)
        p.paragraph_format.left_indent = Cm(0.3)
        p.paragraph_format.right_indent = Cm(0.3)
        self._inline(p, text)

    def code(self, lines: list[str]) -> None:
        p = self.doc.add_paragraph()
        self._shade(p._p, CODE_FILL)
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.line_spacing = 1.0
        run = p.add_run("\n".join(lines))
        self._mono(run, 7.5)

    def table(self, rows: list[list[str]]) -> None:
        header, body = rows[0], rows[1:]
        table = self.doc.add_table(rows=1, cols=len(header))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        size = 8.5 if len(header) >= 6 else 9
        for cell, text in zip(table.rows[0].cells, header, strict=False):
            cell.text = ""
            self._inline(cell.paragraphs[0], text, size=size, bold=True)
            for run in cell.paragraphs[0].runs:
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            self._shade(cell._tc, HEADER_FILL)
        for row in body:
            cells = table.add_row().cells
            for cell, text in zip(cells, row, strict=False):
                cell.text = ""
                para = cell.paragraphs[0]
                para.paragraph_format.space_after = Pt(0)
                self._inline(para, text, size=size)
                if NUMERIC.match(text.strip()):
                    para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if self.v2:
            self._v2_table(table)
            self._fit_columns(table, rows)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    @staticmethod
    def _compact(path: Path, max_width: int = 1600) -> Path:
        """Embed a smaller copy of a screenshot (JPEG, at most 1600 px wide) to keep the
        document small. The original in report/screenshots/ is left unchanged."""
        out = BUILD / "img" / f"{path.stem}_white.jpg"
        if out.exists() and out.stat().st_mtime >= path.stat().st_mtime:
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as img:
            if img.mode in ("RGBA", "LA", "P"):
                # window screenshots have a transparent shadow: put it on white, not black
                rgba = img.convert("RGBA")
                img = Image.new("RGB", rgba.size, "white")
                img.paste(rgba, mask=rgba.getchannel("A"))
            else:
                img = img.convert("RGB")
            if img.width > max_width:
                img = img.resize(
                    (max_width, round(img.height * max_width / img.width)), Image.LANCZOS
                )
            img.save(out, "JPEG", quality=88, optimize=True)
        return out

    @staticmethod
    def _display_width(name: str, path: Path):
        """Largest width within the image's (max width, max height) box, keeping its shape."""
        max_w, max_h = DISPLAY_SIZE.get(name) or next(
            (size for prefix, size in DISPLAY_SIZE_PREFIX.items() if name.startswith(prefix)),
            CHART_DEFAULT,
        )
        with Image.open(path) as img:
            aspect = img.width / img.height
        return Cm(min(max_w, max_h * aspect, CONTENT_WIDTH.cm))

    def image(self, kind: str, name: str, caption: str) -> None:
        folder = {"chart": CHARTS, "diagram": DIAGRAMS, "screenshot": SCREENSHOTS}[kind]
        path = next(
            (p for p in [folder / f"{name}.png", folder / f"{name}.jpg"] if p.exists()), None
        )
        self.figure_no += 1
        if path is None:
            self.missing.append(f"{kind}: {name}  ({caption})")
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(
                f"[{kind.upper()} NEEDED: {folder.relative_to(ROOT)}/{name}.png — {caption}]"
            )
            run.bold, run.font.color.rgb = True, RED
        else:
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next = True
            width = self._display_width(name, path) if self.sized_images else CONTENT_WIDTH
            if kind == "screenshot":
                path = self._compact(path)
            p.add_run().add_picture(str(path), width=width)
        cap = self.doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = cap.add_run(f"Figure {self.figure_no}: {caption}")
        run.italic, run.font.size, run.font.color.rgb = True, Pt(9), GREY

    # --- markdown ----------------------------------------------------------------------

    def markdown(self, text: str) -> None:
        lines = self._fill(text).splitlines()
        i = 0
        in_numbered_list = False
        restart_numbering = False
        while i < len(lines):
            line = lines[i].rstrip()
            is_numbered = bool(re.match(r"^\d+\. ", line))
            if line:
                # a list restarts where the text says "1." (a table between items 4 and 5
                # must not reset the count)
                restart_numbering = is_numbered and (
                    line.startswith("1. ") or not in_numbered_list and self._num_id is None
                )
                in_numbered_list = is_numbered
            if not line:
                i += 1
            elif line.startswith("```"):
                block = []
                i += 1
                while i < len(lines) and not lines[i].startswith("```"):
                    block.append(lines[i])
                    i += 1
                self.code(block)
                i += 1
            elif line.startswith("#"):
                level = len(line) - len(line.lstrip("#"))
                self.heading(line[level:].strip(), level)
                i += 1
            elif m := MARKER.match(line):
                self.image(*m.groups())
                i += 1
            elif line.startswith("|"):
                rows = []
                while i < len(lines) and lines[i].startswith("|"):
                    cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                        rows.append(cells)
                    i += 1
                self.table(rows)
            elif line.startswith("> "):
                quote = []
                while i < len(lines) and lines[i].startswith(">"):
                    quote.append(lines[i].lstrip("> ").rstrip())
                    i += 1
                self.note(" ".join(q for q in quote if q))
            elif re.match(r"^\s*[-*] ", line):
                self.bullet(re.sub(r"^\s*[-*] ", "", line))
                i += 1
            elif re.match(r"^\d+\. ", line):
                self.bullet(re.sub(r"^\d+\. ", "", line), numbered=True, restart=restart_numbering)
                i += 1
            else:
                para = [line]
                i += 1
                while (
                    i < len(lines)
                    and lines[i].strip()
                    and not re.match(r"^(#|\||```|> |\s*[-*] |\d+\. |\[\[)", lines[i])
                ):
                    para.append(lines[i].strip())
                    i += 1
                self.paragraph(" ".join(para))

    # --- fixed parts -------------------------------------------------------------------

    def title_page(self) -> None:
        g = self.group
        for _ in range(3):
            self.doc.add_paragraph()
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("AIMLCZG549 API-driven Cloud Native Solutions · Assignment I")
        r.font.size, r.font.color.rgb = Pt(11), GREY
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("Hotel Booking Cancellation")
        r.bold, r.font.size, r.font.color.rgb = True, Pt(26), NAVY
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("Cloud DataOps Pipeline with API Access")
        r.font.size, r.font.color.rgb = Pt(16), NAVY
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(f"Group {g['group_id']}")
        r.bold, r.font.size = True, Pt(13)
        self.doc.add_paragraph()
        self.table([["Member", "BITS ID"]] + [[m["name"], m["bits_id"]] for m in g["members"]])
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(g.get("date") or date.today().strftime("%d %B %Y"))
        r.font.color.rgb = GREY
        self.doc.add_page_break()

        self.heading("Member Contributions", 1)
        self.contribution_table()
        self.heading("Contents", 1)
        if self.short_toc:  # filled in by _fill_toc once all headings are known
            self._toc_anchor = self.doc.add_paragraph()
        else:
            self._field(self.doc.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u')
        self.doc.add_page_break()

    def _fill_toc(self) -> None:
        """Contents of the main sections, already filled in so every viewer shows it.

        It is still a Word TOC field (level 1 only), so Word can refresh it to add page
        numbers; viewers that do not run fields show the linked headings as they are.
        """
        anchor = self._toc_anchor
        paragraphs = []
        for i, (text, bookmark) in enumerate(self._toc_entries):
            para = OxmlElement("w:p")
            anchor._p.addprevious(para)
            par = Paragraph(para, anchor._parent)
            par.paragraph_format.space_after = Pt(2)
            par.paragraph_format.space_before = Pt(0)
            if i == 0:
                self._field_part(par, "begin", 'TOC \\o "1-1" \\h \\z \\u')
            link = OxmlElement("w:hyperlink")
            link.set(qn("w:anchor"), bookmark)
            run = par.add_run(text)
            run.font.size = Pt(11)
            run.font.color.rgb = NAVY
            run.font.underline = False
            link.append(run._r)
            par._p.append(link)
            paragraphs.append(par)
        self._field_part(paragraphs[-1], "end")
        anchor._p.getparent().remove(anchor._p)

    @staticmethod
    def _field_part(paragraph, part: str, instruction: str = "") -> None:
        run = paragraph.add_run()._r
        if part == "begin":
            begin = OxmlElement("w:fldChar")
            begin.set(qn("w:fldCharType"), "begin")
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = f" {instruction} "
            sep = OxmlElement("w:fldChar")
            sep.set(qn("w:fldCharType"), "separate")
            run.extend([begin, instr, sep])
        else:
            end = OxmlElement("w:fldChar")
            end.set(qn("w:fldCharType"), "end")
            run.append(end)

    def contribution_table(self) -> None:
        rows = [["Member", "BITS ID", "Contribution", "Share"]]
        rows += [
            [f"**{m['name']}**", m["bits_id"], m["contribution"], m.get("share", "")]
            for m in self.group["members"]
        ]
        self.table(rows)

    def build(self) -> Path:
        self.title_page()
        for name in SECTION_ORDER:
            path = SECTIONS / name
            self.markdown(path.read_text(encoding="utf-8"))
        if self.short_toc:
            self._fill_toc()
        BUILD.mkdir(parents=True, exist_ok=True)
        stem = self.group.get("file_name") or f"Group{self.group['group_id']}"
        out = BUILD / f"{stem}{self.suffix}.docx"
        self.doc.save(out)
        return out

    def build_preview(self, section_file: str) -> Path:
        """One section only, styled as v2, for a quick look at the page design."""
        self.markdown((SECTIONS / section_file).read_text(encoding="utf-8"))
        BUILD.mkdir(parents=True, exist_ok=True)
        out = BUILD / f"preview_{Path(section_file).stem}.docx"
        self.doc.save(out)
        return out


def main() -> None:
    group_file = REPORT / "group.json"
    if not group_file.exists():
        group_file = REPORT / "group.example.json"
        print("report/group.json not found: using group.example.json (placeholder names)")
    group = json.loads(group_file.read_text())
    if "--preview" in sys.argv:  # e.g. --preview 1_3_preprocessing.md
        section = sys.argv[sys.argv.index("--preview") + 1]
        print(
            f"Wrote {ReportBuilder(group, preview=True).build_preview(section).relative_to(ROOT)}"
        )
        return
    if "--v4" in sys.argv:  # v3 + images sized by type and importance
        builder = ReportBuilder(group, v2=True, suffix="_v4", sized_images=True)
    elif "--v3" in sys.argv:  # v2 look + review fixes (TOC, list numbering, no internal notes)
        builder = ReportBuilder(group, v2=True, suffix="_v3")
    else:
        builder = ReportBuilder(group, v2="--v2" in sys.argv)
    out = builder.build()
    print(f"Wrote {out.relative_to(ROOT)} ({builder.figure_no} figures)")
    if builder.missing:
        print(f"\n{len(builder.missing)} image(s) still missing:")
        for m in builder.missing:
            print(f"  - {m}")
    if "--strict" in sys.argv and builder.missing:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
