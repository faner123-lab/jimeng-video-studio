"""Export a calibrated side-by-side Word (.docx) comparison document from JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor


FONT_NAME = "微软雅黑"

COLOR_NAVY = RGBColor(0x1B, 0x36, 0x5D)
COLOR_SUBTITLE = RGBColor(0x5A, 0x65, 0x77)
COLOR_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
COLOR_STAGE = RGBColor(0xB8, 0x5D, 0x19)
COLOR_SPEAKER_ORIG = RGBColor(0x22, 0x22, 0x22)
COLOR_TEXT_ORIG = RGBColor(0x2B, 0x2B, 0x2B)
COLOR_VISUAL_TAG = RGBColor(0x0D, 0x6E, 0x5C)
COLOR_VISUAL_TEXT = RGBColor(0x2F, 0x4F, 0x4F)
COLOR_TEXT_NEW = RGBColor(0x11, 0x11, 0x11)

SHADE_HEADER = "1B365D"
SHADE_COL0 = "EEF4FA"
SHADE_COL1 = "FFFFFF"
SHADE_COL2 = "F7FBF9"
SHADE_SUMMARY = "F4F7FA"
BORDER_COLOR = "CFD8DC"


def set_run_font(run, size_pt: float, color: RGBColor, bold: bool = False, italic: bool = False) -> None:
    """Apply explicit EastAsia and Latin font styling to a run."""
    run.font.name = FONT_NAME
    run.font.size = Pt(size_pt)
    run.font.color.rgb = color
    run.bold = bold
    run.italic = italic
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:eastAsia"), FONT_NAME)
    r_fonts.set(qn("w:ascii"), FONT_NAME)
    r_fonts.set(qn("w:hAnsi"), FONT_NAME)


def set_cell_shading(cell, fill_hex: str) -> None:
    """Set background fill hex on a table cell."""
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def set_cell_margins(cell, top: int = 110, bottom: int = 110, left: int = 150, right: int = 150) -> None:
    """Set internal cell padding in dxa units."""
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def set_table_borders(table, color_hex: str = BORDER_COLOR, sz: str = "4") -> None:
    """Apply clean thin grid borders to the whole table."""
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(borders)


def set_fixed_layout(table) -> None:
    """Force fixed column widths in Word/WPS."""
    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)


def mark_header_row(row) -> None:
    """Repeat table header row across page breaks."""
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))


def format_para(p, space_before: float = 0, space_after: float = 3.5, line_spacing: float = 1.25) -> None:
    """Set consistent spacing for paragraphs inside table cells."""
    pf = p.paragraph_format
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.line_spacing = line_spacing


def add_speaker_line(p, text: str, text_color: RGBColor, speaker_color: RGBColor, size_pt: float = 9.5) -> None:
    """Bold the speaker prefix up to the first full-width colon when present."""
    sep = "："
    if sep in text:
        prefix, rest = text.split(sep, 1)
        r_pre = p.add_run(prefix + sep)
        set_run_font(r_pre, size_pt, speaker_color, bold=True)
        r_rest = p.add_run(rest)
        set_run_font(r_rest, size_pt, text_color, bold=False)
    else:
        r_all = p.add_run(text)
        set_run_font(r_all, size_pt, text_color, bold=False)


def populate_original_cell(cell, items: list[dict[str, str]]) -> None:
    """Fill Col 1 with original script items (stage directions vs dialogue)."""
    set_cell_shading(cell, SHADE_COL1)
    set_cell_margins(cell)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP

    for idx, item in enumerate(items):
        p = cell.paragraphs[0] if idx == 0 else cell.add_paragraph()
        is_last = idx == len(items) - 1
        format_para(p, space_after=0 if is_last else 3.5)
        kind = item.get("kind", "line")
        text = item.get("text", "")
        if kind == "stage":
            r = p.add_run(text)
            set_run_font(r, 9.2, COLOR_STAGE, bold=False, italic=True)
        else:
            add_speaker_line(p, text, COLOR_TEXT_ORIG, COLOR_SPEAKER_ORIG, size_pt=9.5)


def populate_rewritten_cell(cell, blocks: list[dict[str, Any]]) -> None:
    """Fill Col 2 with paired 【画面】 and 【文案】 blocks."""
    set_cell_shading(cell, SHADE_COL2)
    set_cell_margins(cell)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP

    para_idx = 0
    total_blocks = len(blocks)
    for b_idx, block in enumerate(blocks):
        is_last_block = b_idx == total_blocks - 1
        kind = block.get("kind")
        if kind == "visual":
            p = cell.paragraphs[0] if para_idx == 0 else cell.add_paragraph()
            para_idx += 1
            format_para(p, space_before=2 if b_idx > 0 else 0, space_after=2.5)
            r_tag = p.add_run("【画面】")
            set_run_font(r_tag, 9.2, COLOR_VISUAL_TAG, bold=True)
            r_body = p.add_run(str(block.get("text", "")))
            set_run_font(r_body, 9.2, COLOR_VISUAL_TEXT, bold=False)
        elif kind == "copy":
            lines = block.get("lines")
            if not lines:
                text_val = block.get("text", "")
                lines = [text_val] if text_val else []
            p_tag = cell.paragraphs[0] if para_idx == 0 else cell.add_paragraph()
            para_idx += 1
            format_para(p_tag, space_after=1.5)
            r_tag = p_tag.add_run("【文案】")
            set_run_font(r_tag, 9.5, COLOR_NAVY, bold=True)

            for l_idx, line in enumerate(lines):
                p_line = cell.add_paragraph()
                para_idx += 1
                is_very_last = is_last_block and (l_idx == len(lines) - 1)
                after = 0 if is_very_last else (4.5 if l_idx == len(lines) - 1 else 2.5)
                format_para(p_line, space_after=after)
                add_speaker_line(p_line, str(line), COLOR_TEXT_NEW, COLOR_TEXT_NEW, size_pt=9.5)


def export_docx(data: dict[str, Any], output_path: Path) -> None:
    """Render an A4 landscape comparison Word document from structured JSON data."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    normal_style = doc.styles["Normal"]
    normal_style.font.name = FONT_NAME
    normal_style._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT_NAME)

    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width = Cm(29.7)
    section.page_height = Cm(21.0)
    section.top_margin = Cm(1.5)
    section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(1.5)
    section.right_margin = Cm(1.5)

    p_title = doc.add_paragraph()
    format_para(p_title, space_before=0, space_after=2, line_spacing=1.15)
    r_title = p_title.add_run(data["title"])
    set_run_font(r_title, 16, COLOR_NAVY, bold=True)

    p_sub = doc.add_paragraph()
    format_para(p_sub, space_before=0, space_after=8, line_spacing=1.2)
    r_sub = p_sub.add_run(data["subtitle"])
    set_run_font(r_sub, 9.5, COLOR_SUBTITLE, bold=False)

    beats = data["beats"]
    col_widths = [Cm(3.1), Cm(10.8), Cm(12.8)]
    table = doc.add_table(rows=len(beats) + 1, cols=3)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_fixed_layout(table)
    set_table_borders(table)

    headers = [
        "骨架节拍",
        data.get("col1_header", "原文案"),
        data.get("col2_header", "改后文案 ＋ 对应画面（控度微升级版）"),
    ]
    hdr_row = table.rows[0]
    mark_header_row(hdr_row)
    for c_idx, title_text in enumerate(headers):
        cell = hdr_row.cells[c_idx]
        cell.width = col_widths[c_idx]
        set_cell_shading(cell, SHADE_HEADER)
        set_cell_margins(cell, top=120, bottom=120, left=140, right=140)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = cell.paragraphs[0]
        format_para(p, space_after=0, line_spacing=1.15)
        r = p.add_run(title_text)
        set_run_font(r, 10.5, COLOR_WHITE, bold=True)

    for b_idx, beat in enumerate(beats):
        row = table.rows[b_idx + 1]
        c0 = row.cells[0]
        c0.width = col_widths[0]
        set_cell_shading(c0, SHADE_COL0)
        set_cell_margins(c0)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.TOP
        p_t = c0.paragraphs[0]
        format_para(p_t, space_after=2, line_spacing=1.2)
        r_t = p_t.add_run(beat["title"])
        set_run_font(r_t, 10.0, COLOR_NAVY, bold=True)
        p_tm = c0.add_paragraph()
        format_para(p_tm, space_after=0, line_spacing=1.15)
        r_tm = p_tm.add_run(beat["time"])
        set_run_font(r_tm, 9.0, COLOR_SUBTITLE, bold=False)

        c1 = row.cells[1]
        c1.width = col_widths[1]
        populate_original_cell(c1, beat["orig"])

        c2 = row.cells[2]
        c2.width = col_widths[2]
        populate_rewritten_cell(c2, beat["new"])

    summary_bullets = data.get("summary_bullets", [])
    if summary_bullets:
        p_gap = doc.add_paragraph()
        format_para(p_gap, space_before=6, space_after=2, line_spacing=1.0)

        sum_tbl = doc.add_table(rows=1, cols=1)
        sum_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        sum_tbl.autofit = False
        set_fixed_layout(sum_tbl)
        set_table_borders(sum_tbl)
        sum_cell = sum_tbl.rows[0].cells[0]
        sum_cell.width = Cm(26.7)
        set_cell_shading(sum_cell, SHADE_SUMMARY)
        set_cell_margins(sum_cell, top=110, bottom=110, left=160, right=160)

        p_sh = sum_cell.paragraphs[0]
        format_para(p_sh, space_after=4, line_spacing=1.2)
        r_sh = p_sh.add_run(data.get("summary_title", "改写控度自检摘要"))
        set_run_font(r_sh, 10.5, COLOR_NAVY, bold=True)

        for idx, text in enumerate(summary_bullets):
            p_b = sum_cell.add_paragraph()
            format_para(p_b, space_after=0 if idx == len(summary_bullets) - 1 else 2.5, line_spacing=1.25)
            r_b = p_b.add_run(text)
            set_run_font(r_b, 9.2, COLOR_TEXT_ORIG, bold=False)

    doc.save(str(output_path))


def main() -> None:
    parser = argparse.ArgumentParser(description="Export side-by-side script comparison Word doc from JSON.")
    parser.add_argument("--input", required=True, help="Path to input JSON file")
    parser.add_argument("--output", required=True, help="Path to output .docx file")
    args = parser.parse_args()

    in_path = Path(args.input)
    out_path = Path(args.output)
    with in_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    export_docx(data, out_path)
    print(f"Exported: {out_path}")


if __name__ == "__main__":
    main()
