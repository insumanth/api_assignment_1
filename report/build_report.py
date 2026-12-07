"""Build the assignment report (<groupid>.docx) from the Markdown sections.

    uv run python report/build_report.py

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
    "contributions",  # generated from group.json
    "appendix.md",
]

NAVY = RGBColor(0x1F, 0x3A, 0x5F)
GREY = RGBColor(0x5F, 0x63, 0x68)
RED = RGBColor(0xC6, 0x2F, 0x30)
HEADER_FILL = "1F3A5F"
CODE_FILL = "F3F4F6"
NOTE_FILL = "EAF3FD"
CONTENT_WIDTH = Cm(16.5)

INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\)|<https?://[^>]+>)")
MARKER = re.compile(r"^\[\[(chart|diagram|screenshot):\s*([\w-]+)\s*\|\s*(.+?)\]\]$")
NUMERIC = re.compile(r"^[−\-+]?[\d,.]+%?( s)?$|^\*\*[\d,.]+%?\*\*$")


class ReportBuilder:
    def __init__(self, group: dict) -> None:
        self.group = group
        self.doc = Document()
        self.figure_no = 0
        self.missing: list[str] = []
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

        settings = self.doc.settings.element
        update = OxmlElement("w:updateFields")
        update.set(qn("w:val"), "true")  # Word offers to refresh the table of contents
        settings.append(update)

    def _field(self, paragraph, instruction: str, size: float = 10.5) -> None:
        run = paragraph.add_run()
        run.font.size = Pt(size)
        for tag, text in [("begin", None), (None, instruction), ("separate", None), ("end", None)]:
            if tag:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), tag)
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
                run.font.name = "Consolas"
                run.font.size = Pt((size or 10.5) - 1)
            elif size:
                run.font.size = Pt(size)

    def _fill(self, text: str) -> str:
        return text.replace("{{repo_url}}", self.group.get("repo_url") or "TO ADD").replace(
            "{{video_url}}", self.group.get("video_url") or "TO ADD"
        )

    # --- blocks ------------------------------------------------------------------------

    def heading(self, text: str, level: int) -> None:
        self.doc.add_heading(text, level=min(level, 3))

    def paragraph(self, text: str) -> None:
        self._inline(self.doc.add_paragraph(), text)

    def bullet(self, text: str, numbered: bool = False) -> None:
        p = self.doc.add_paragraph(style="List Number" if numbered else "List Bullet")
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
        run.font.name = "Consolas"
        run.font.size = Pt(8)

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
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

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
            p.add_run().add_picture(str(path), width=CONTENT_WIDTH)
        cap = self.doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = cap.add_run(f"Figure {self.figure_no}: {caption}")
        run.italic, run.font.size, run.font.color.rgb = True, Pt(9), GREY

    # --- markdown ----------------------------------------------------------------------

    def markdown(self, text: str) -> None:
        lines = self._fill(text).splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].rstrip()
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
                self.bullet(re.sub(r"^\d+\. ", "", line), numbered=True)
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
        self._field(self.doc.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u')
        note = self.doc.add_paragraph()
        r = note.add_run(
            "(In Word: right-click the table of contents > Update Field to refresh page numbers.)"
        )
        r.italic, r.font.size, r.font.color.rgb = True, Pt(8.5), GREY
        self.doc.add_page_break()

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
            if name == "contributions":
                self.heading("Member Contributions (detail)", 1)
                self.paragraph(
                    "The table at the start of this report lists each member's contribution. "
                    "The work was split by component, and each member reviewed the others' parts."
                )
                self.contribution_table()
                continue
            path = SECTIONS / name
            self.markdown(path.read_text(encoding="utf-8"))
        BUILD.mkdir(parents=True, exist_ok=True)
        out = BUILD / f"{self.group['group_id']}.docx"
        self.doc.save(out)
        return out


def main() -> None:
    group_file = REPORT / "group.json"
    if not group_file.exists():
        group_file = REPORT / "group.example.json"
        print("report/group.json not found: using group.example.json (placeholder names)")
    group = json.loads(group_file.read_text())
    builder = ReportBuilder(group)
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
