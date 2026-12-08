"""Multi-page executive PDF builder using ReportLab and Pillow chart PNG rendering."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    Image,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.schemas.report import ReportResponse
from app.services.chart_renderer import render_chart_png

# Light Executive Print Palette
INK_PRIMARY = colors.HexColor("#0F172A")
INK_BODY = colors.HexColor("#334155")
INK_MUTED = colors.HexColor("#64748B")
ACCENT_BLUE = colors.HexColor("#2563EB")
ACCENT_LIGHT = colors.HexColor("#EFF6FF")
SURFACE_SUBTLE = colors.HexColor("#F8FAFC")
BORDER_GRAY = colors.HexColor("#CBD5E1")
SUCCESS_GREEN = colors.HexColor("#059669")
SUCCESS_BG = colors.HexColor("#ECFDF5")
WARNING_AMBER = colors.HexColor("#D97706")
WARNING_BG = colors.HexColor("#FFFBEB")
ERROR_RED = colors.HexColor("#DC2626")
ERROR_BG = colors.HexColor("#FEF2F2")


def _safe_xml(text: Any) -> str:
    if text is None:
        return "—"
    return escape(str(text))


def _fmt_val(val: Any) -> str:
    if val is None:
        return "—"
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int):
        return f"{val:,}"
    if isinstance(val, float):
        if abs(val) >= 1000 and float(val).is_integer():
            return f"{int(val):,}"
        return f"{val:,.4f}".rstrip("0").rstrip(".")
    return str(val)


def _fmt_bytes(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB"]
    val = float(size_bytes)
    idx = 0
    while val >= 1024 and idx < len(units) - 1:
        val /= 1024
        idx += 1
    return f"{val:.1f} {units[idx]}" if idx > 0 else f"{int(val)} B"


class _NumberedCanvas(canvas.Canvas):
    """Two-pass ReportLab canvas to stamp 'Page X of Y' plus header & footer on every page."""

    def __init__(self, *args, report_title: str = "", dataset_name: str = "", meta_footer: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: List[Dict[str, Any]] = []
        self._report_title = report_title
        self._dataset_name = dataset_name
        self._meta_footer = meta_footer

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(num_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int) -> None:
        page_width, page_height = letter
        margin_x = 0.65 * inch

        self.saveState()
        # Top Header
        self.setFont("Helvetica-Bold", 8.5)
        self.setFillColor(ACCENT_BLUE)
        self.drawString(margin_x, page_height - 0.42 * inch, "ANALYTIX AI")

        self.setFont("Helvetica", 8.5)
        self.setFillColor(INK_MUTED)
        title_snippet = (
            self._report_title[:58] + "…" if len(self._report_title) > 58 else self._report_title
        )
        self.drawString(margin_x + 76, page_height - 0.42 * inch, f"|  {title_snippet}")
        self.drawRightString(
            page_width - margin_x,
            page_height - 0.42 * inch,
            self._dataset_name[:36],
        )
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.6)
        self.line(margin_x, page_height - 0.50 * inch, page_width - margin_x, page_height - 0.50 * inch)

        # Bottom Footer
        self.line(margin_x, 0.55 * inch, page_width - margin_x, 0.55 * inch)
        self.setFont("Helvetica", 8)
        self.setFillColor(INK_MUTED)
        self.drawString(margin_x, 0.38 * inch, self._meta_footer[:90])
        self.drawRightString(
            page_width - margin_x,
            0.38 * inch,
            f"Page {self._pageNumber} of {total_pages}",
        )
        self.restoreState()


def _build_styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "kicker": ParagraphStyle(
            "Kicker",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=ACCENT_BLUE,
            spaceAfter=4,
        ),
        "doc_title": ParagraphStyle(
            "DocTitle",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=20,
            leading=24,
            textColor=INK_PRIMARY,
            spaceAfter=6,
        ),
        "subtitle": ParagraphStyle(
            "Subtitle",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9.5,
            leading=13,
            textColor=INK_MUTED,
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "SectionH2",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=13,
            leading=17,
            textColor=INK_PRIMARY,
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=True,
        ),
        "h3": ParagraphStyle(
            "SectionH3",
            parent=base["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=14,
            textColor=INK_PRIMARY,
            spaceBefore=8,
            spaceAfter=4,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "BodyText",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9.5,
            leading=14,
            textColor=INK_BODY,
            spaceAfter=5,
        ),
        "body_bold": ParagraphStyle(
            "BodyBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=14,
            textColor=INK_PRIMARY,
            spaceAfter=3,
        ),
        "bullet": ParagraphStyle(
            "BulletItem",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9.2,
            leading=13.5,
            leftIndent=14,
            firstLineIndent=-8,
            textColor=INK_BODY,
            spaceAfter=3,
        ),
        "th": ParagraphStyle(
            "TableHeader",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=INK_PRIMARY,
        ),
        "td": ParagraphStyle(
            "TableCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10.5,
            textColor=INK_BODY,
        ),
        "td_mono": ParagraphStyle(
            "TableMono",
            parent=base["Normal"],
            fontName="Courier",
            fontSize=7.8,
            leading=10.5,
            textColor=INK_PRIMARY,
        ),
        "caption": ParagraphStyle(
            "Caption",
            parent=base["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=8.5,
            leading=12,
            textColor=INK_MUTED,
            spaceAfter=8,
        ),
    }


def _styled_table(
    data: List[List[Any]],
    col_widths: Optional[List[float]] = None,
    repeat_rows: int = 1,
) -> Table:
    tbl = Table(data, colWidths=col_widths, repeatRows=repeat_rows, splitByRow=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), ACCENT_LIGHT),
                ("TEXTCOLOR", (0, 0), (-1, 0), INK_PRIMARY),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SURFACE_SUBTLE]),
                ("GRID", (0, 0), (-1, -1), 0.45, BORDER_GRAY),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return tbl


def _callout_box(title: str, body: str, styles: Dict[str, ParagraphStyle], tone: str = "primary") -> Table:
    bg = ACCENT_LIGHT
    accent = ACCENT_BLUE
    if tone == "success":
        bg, accent = SUCCESS_BG, SUCCESS_GREEN
    elif tone == "warning":
        bg, accent = WARNING_BG, WARNING_AMBER
    elif tone == "error":
        bg, accent = ERROR_BG, ERROR_RED

    content = [
        [
            Paragraph(
                f"<b>{_safe_xml(title)}</b><br/>{_safe_xml(body)}",
                styles["body"],
            )
        ]
    ]
    tbl = Table(content, colWidths=[7.2 * inch])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, accent),
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return tbl


def _embed_chart_flowable(chart_dict: Dict[str, Any], max_width: float) -> Optional[Image]:
    png_bytes = render_chart_png(chart_dict)
    if not png_bytes:
        return None
    img_buf = io.BytesIO(png_bytes)
    img_w = max_width
    img_h = max_width * 0.50
    if img_h > 3.25 * inch:
        img_h = 3.25 * inch
        img_w = img_h * 2.0
    return Image(img_buf, width=img_w, height=img_h)


def build_report_pdf_bytes(report: ReportResponse) -> bytes:
    """Compile a multi-page executive PDF containing only the selected report sections."""
    buf = io.BytesIO()
    margin_x = 0.65 * inch
    doc = BaseDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=margin_x,
        rightMargin=margin_x,
        topMargin=0.72 * inch,
        bottomMargin=0.72 * inch,
        title=report.title,
        author=report.metadata.author,
    )
    frame = Frame(
        doc.leftMargin,
        doc.bottomMargin,
        doc.width,
        doc.height,
        id="main_frame",
        topPadding=0,
        bottomPadding=0,
        leftPadding=0,
        rightPadding=0,
    )
    doc.addPageTemplates([PageTemplate(id="ReportPage", frames=[frame])])

    styles = _build_styles()
    selected = set(report.selected_sections)
    story: List[Any] = []
    avail_w = doc.width  # ~7.2 in
    section_num = 0

    def add_section_heading(title: str) -> None:
        nonlocal section_num
        section_num += 1
        story.append(
            KeepTogether(
                [
                    Spacer(1, 4),
                    Paragraph(f"{section_num}. {_safe_xml(title)}", styles["h2"]),
                    HRFlowable(width="100%", thickness=0.8, color=ACCENT_BLUE, spaceAfter=6),
                ]
            )
        )

    # Cover Banner & Metadata Summary
    story.append(
        Paragraph(
            f"AUTOMATED BUSINESS INTELLIGENCE REPORT  •  {_safe_xml(report.metadata.report_code)}",
            styles["kicker"],
        )
    )
    story.append(Paragraph(_safe_xml(report.title), styles["doc_title"]))
    story.append(
        Paragraph(
            f"Generated {_safe_xml(report.metadata.generated_at)} by Analytix AI  •  "
            f"Author: {_safe_xml(report.metadata.author)}  •  "
            f"Dataset: {_safe_xml(report.dataset_filename)}",
            styles["subtitle"],
        )
    )

    val_label = (
        "Verified"
        if report.metadata.verified
        else f"Status: {report.metadata.validation_status.replace('_', ' ').title()}"
    )
    meta_rows = [
        [
            Paragraph("<b>Source Dataset</b>", styles["th"]),
            Paragraph("<b>Dimensions</b>", styles["th"]),
            Paragraph("<b>Operations Included</b>", styles["th"]),
            Paragraph("<b>Verification State</b>", styles["th"]),
        ],
        [
            Paragraph(_safe_xml(report.dataset_filename), styles["td_mono"]),
            Paragraph(
                f"{report.metadata.total_dataset_rows:,} rows × {report.metadata.total_dataset_columns} cols",
                styles["td_mono"],
            ),
            Paragraph(
                f"{report.metadata.selected_operations_count} selected operation(s)",
                styles["td_mono"],
            ),
            Paragraph(_safe_xml(val_label), styles["td_mono"]),
        ],
    ]
    story.append(_styled_table(meta_rows, col_widths=[avail_w * 0.30, avail_w * 0.24, avail_w * 0.23, avail_w * 0.23]))
    story.append(Spacer(1, 10))

    # Section 1: Executive Summary
    if "executive_summary" in selected:
        add_section_heading("Executive Summary")
        summary_text = report.executive_summary or report.summary or "No executive summary available."
        story.append(Paragraph(_safe_xml(summary_text), styles["body"]))
        if report.validation_summary:
            tone = (
                "success"
                if report.metadata.verified
                else "error"
                if report.metadata.validation_status == "failed"
                else "warning"
            )
            story.append(Spacer(1, 4))
            story.append(_callout_box("Validation & Integrity Disclosure", report.validation_summary, styles, tone=tone))
        story.append(Spacer(1, 6))

    # Section 2: Dataset Overview
    if "dataset_overview" in selected and report.dataset_overview:
        ov = report.dataset_overview
        add_section_heading("Dataset Overview")
        overview_tbl = [
            [
                Paragraph("<b>Dataset Name</b>", styles["th"]),
                Paragraph("<b>Rows</b>", styles["th"]),
                Paragraph("<b>Columns</b>", styles["th"]),
                Paragraph("<b>File Size</b>", styles["th"]),
                Paragraph("<b>Encoding / Delimiter</b>", styles["th"]),
                Paragraph("<b>Missing / Duplicates</b>", styles["th"]),
            ],
            [
                Paragraph(_safe_xml(ov.filename), styles["td_mono"]),
                Paragraph(f"{ov.row_count:,}", styles["td_mono"]),
                Paragraph(f"{ov.column_count}", styles["td_mono"]),
                Paragraph(_fmt_bytes(ov.file_size_bytes), styles["td_mono"]),
                Paragraph(f"{_safe_xml(ov.encoding)} / '{_safe_xml(ov.delimiter)}'", styles["td_mono"]),
                Paragraph(
                    f"{ov.missing_cells:,} ({ov.missing_pct:.2f}%) / {ov.duplicate_rows:,}",
                    styles["td_mono"],
                ),
            ],
        ]
        story.append(
            _styled_table(
                overview_tbl,
                col_widths=[avail_w * 0.22, avail_w * 0.11, avail_w * 0.10, avail_w * 0.12, avail_w * 0.21, avail_w * 0.24],
            )
        )
        story.append(Spacer(1, 8))

        if ov.columns:
            story.append(Paragraph("Schema &amp; Column Inventory", styles["h3"]))
            col_rows = [
                [
                    Paragraph("<b>Column Name</b>", styles["th"]),
                    Paragraph("<b>Inferred Type</b>", styles["th"]),
                    Paragraph("<b>Raw Dtype</b>", styles["th"]),
                    Paragraph("<b>Unique Values</b>", styles["th"]),
                    Paragraph("<b>Missing Count (%)</b>", styles["th"]),
                ]
            ]
            for col in ov.columns:
                col_rows.append(
                    [
                        Paragraph(_safe_xml(col.name), styles["td_mono"]),
                        Paragraph(_safe_xml(col.inferred_type), styles["td"]),
                        Paragraph(_safe_xml(col.dtype), styles["td_mono"]),
                        Paragraph(f"{col.unique_count:,}", styles["td_mono"]),
                        Paragraph(f"{col.missing_count:,} ({col.missing_pct:.2f}%)", styles["td_mono"]),
                    ]
                )
            story.append(
                _styled_table(
                    col_rows,
                    col_widths=[avail_w * 0.28, avail_w * 0.17, avail_w * 0.17, avail_w * 0.16, avail_w * 0.22],
                )
            )
            story.append(Spacer(1, 8))

    # Section 3: Exploratory Data Analysis
    if "exploratory_data_analysis" in selected and report.exploratory_data_analysis:
        eda = report.exploratory_data_analysis
        add_section_heading("Exploratory Data Analysis")

        if eda.numeric_stats:
            story.append(Paragraph("Numeric Column Summary Statistics", styles["h3"]))
            num_rows = [
                [
                    Paragraph("<b>Column</b>", styles["th"]),
                    Paragraph("<b>Mean</b>", styles["th"]),
                    Paragraph("<b>Median</b>", styles["th"]),
                    Paragraph("<b>Mode</b>", styles["th"]),
                    Paragraph("<b>Std Dev</b>", styles["th"]),
                    Paragraph("<b>Min</b>", styles["th"]),
                    Paragraph("<b>Max</b>", styles["th"]),
                    Paragraph("<b>Outliers</b>", styles["th"]),
                ]
            ]
            for ns in eda.numeric_stats:
                num_rows.append(
                    [
                        Paragraph(_safe_xml(ns.column), styles["td_mono"]),
                        Paragraph(_fmt_val(ns.mean), styles["td_mono"]),
                        Paragraph(_fmt_val(ns.median), styles["td_mono"]),
                        Paragraph(_fmt_val(ns.mode), styles["td_mono"]),
                        Paragraph(_fmt_val(ns.std), styles["td_mono"]),
                        Paragraph(_fmt_val(ns.min), styles["td_mono"]),
                        Paragraph(_fmt_val(ns.max), styles["td_mono"]),
                        Paragraph(f"{ns.outlier_count:,}", styles["td_mono"]),
                    ]
                )
            story.append(
                _styled_table(
                    num_rows,
                    col_widths=[
                        avail_w * 0.20,
                        avail_w * 0.11,
                        avail_w * 0.11,
                        avail_w * 0.11,
                        avail_w * 0.12,
                        avail_w * 0.12,
                        avail_w * 0.13,
                        avail_w * 0.10,
                    ],
                )
            )
            story.append(Spacer(1, 8))

        if eda.categorical_stats:
            story.append(Paragraph("Categorical &amp; Text Distributions", styles["h3"]))
            cat_rows = [
                [
                    Paragraph("<b>Column</b>", styles["th"]),
                    Paragraph("<b>Type</b>", styles["th"]),
                    Paragraph("<b>Unique</b>", styles["th"]),
                    Paragraph("<b>Mode</b>", styles["th"]),
                    Paragraph("<b>Top Values</b>", styles["th"]),
                ]
            ]
            for cs in eda.categorical_stats:
                top_str = ", ".join(
                    f"{tv.get('value')} ({int(tv.get('count', 0)):,})" for tv in cs.top_values[:3]
                ) or "—"
                cat_rows.append(
                    [
                        Paragraph(_safe_xml(cs.column), styles["td_mono"]),
                        Paragraph(_safe_xml(cs.inferred_type), styles["td"]),
                        Paragraph(f"{cs.unique_count:,}", styles["td_mono"]),
                        Paragraph(_safe_xml(_fmt_val(cs.mode)), styles["td"]),
                        Paragraph(_safe_xml(top_str), styles["td"]),
                    ]
                )
            story.append(
                _styled_table(
                    cat_rows,
                    col_widths=[avail_w * 0.20, avail_w * 0.14, avail_w * 0.11, avail_w * 0.18, avail_w * 0.37],
                )
            )
            story.append(Spacer(1, 6))

        if eda.outlier_observations:
            story.append(Paragraph("Outlier Observations (1.5×IQR Rule)", styles["h3"]))
            for obs in eda.outlier_observations:
                story.append(Paragraph(f"• {_safe_xml(obs)}", styles["bullet"]))
            story.append(Spacer(1, 6))

    # Section 4: Analysis Results (Selected AI Workspace Operations)
    if "analysis_results" in selected and report.analysis_results:
        ar = report.analysis_results
        add_section_heading("Analysis Results")
        story.append(Paragraph("Selected AI Workspace Operations", styles["h3"]))

        if not ar.selected_operations:
            story.append(
                Paragraph(
                    _safe_xml(
                        ar.empty_message
                        or "No AI Workspace operations were selected for inclusion in this report."
                    ),
                    styles["body"],
                )
            )
        else:
            for idx, op in enumerate(ar.selected_operations, start=1):
                op_blocks: List[Any] = [
                    Paragraph(
                        f"4.{idx} {_safe_xml(op.operation_title)}",
                        styles["body_bold"],
                    ),
                    Paragraph(
                        f"<b>Original Query:</b> {_safe_xml(op.question)}<br/>"
                        f"<b>Analysis Performed:</b> {_safe_xml(op.analysis_type)}  •  "
                        f"<b>Validation:</b> {_safe_xml(op.validation_status)}"
                        f"{' (Verified)' if op.verified else ' (Not Verified)'}<br/>"
                        f"<b>Computed Result:</b> {_safe_xml(op.result_summary)}<br/>"
                        f"<b>Explanation:</b> {_safe_xml(op.explanation)}",
                        styles["body"],
                    ),
                ]

                if op.metrics:
                    m_tbl = [
                        [
                            Paragraph("<b>Metric</b>", styles["th"]),
                            Paragraph("<b>Operation</b>", styles["th"]),
                            Paragraph("<b>Value</b>", styles["th"]),
                        ]
                    ]
                    for m in op.metrics[:8]:
                        m_tbl.append(
                            [
                                Paragraph(_safe_xml(m.label), styles["td"]),
                                Paragraph(_safe_xml(f"{m.operation}({m.column})"), styles["td_mono"]),
                                Paragraph(
                                    _safe_xml(m.formatted_value or _fmt_val(m.value)),
                                    styles["td_mono"],
                                ),
                            ]
                        )
                    op_blocks.append(
                        _styled_table(m_tbl, col_widths=[avail_w * 0.44, avail_w * 0.30, avail_w * 0.26])
                    )
                    op_blocks.append(Spacer(1, 4))

                if op.rows and op.columns:
                    max_cols = min(len(op.columns), 6)
                    vis_cols = op.columns[:max_cols]
                    col_w = avail_w / max_cols
                    r_tbl = [[Paragraph(f"<b>{_safe_xml(c)}</b>", styles["th"]) for c in vis_cols]]
                    for row in op.rows[:15]:
                        r_tbl.append(
                            [Paragraph(_safe_xml(_fmt_val(row.get(c))), styles["td_mono"]) for c in vis_cols]
                        )
                    op_blocks.append(_styled_table(r_tbl, col_widths=[col_w] * max_cols))
                    if len(op.rows) > 15 or len(op.columns) > max_cols:
                        op_blocks.append(
                            Paragraph(
                                f"Showing up to 15 rows and {max_cols} columns of {len(op.rows)} total row(s).",
                                styles["caption"],
                            )
                        )
                    op_blocks.append(Spacer(1, 4))

                if op.chart and op.chart.chart_type not in ("kpi", "table"):
                    img = _embed_chart_flowable(op.chart.model_dump(), avail_w)
                    if img is not None:
                        op_blocks.append(img)
                        op_blocks.append(
                            Paragraph(
                                f"Figure 4.{idx}: {_safe_xml(op.chart.title)} ({_safe_xml(op.chart.chart_type)})",
                                styles["caption"],
                            )
                        )

                op_blocks.append(Spacer(1, 6))
                story.append(KeepTogether(op_blocks[:3]))
                for extra_block in op_blocks[3:]:
                    story.append(extra_block)

    # Section 5: Visualizations
    if "visualizations" in selected and report.visualizations:
        vz = report.visualizations
        add_section_heading("Visualizations")
        if not vz.charts:
            story.append(
                Paragraph(
                    _safe_xml(
                        vz.empty_message
                        or "No saved visualizations were available for the selected dataset or operations."
                    ),
                    styles["body"],
                )
            )
        else:
            for idx, item in enumerate(vz.charts, start=1):
                chart_block: List[Any] = [
                    Paragraph(f"5.{idx} {_safe_xml(item.title)}", styles["h3"]),
                    Paragraph(
                        f"<b>Chart Type:</b> {_safe_xml(item.chart_type)}  •  "
                        f"<b>Columns:</b> {_safe_xml(', '.join(item.columns_used) or 'N/A')}",
                        styles["body"],
                    ),
                ]
                img = _embed_chart_flowable(item.chart.model_dump(), avail_w)
                if img is not None:
                    chart_block.append(img)
                    chart_block.append(Spacer(1, 4))
                chart_block.append(Paragraph(_safe_xml(item.explanation), styles["caption"]))
                story.append(KeepTogether(chart_block))

    # Section 6: Key Insights
    if "key_insights" in selected:
        add_section_heading("Key Insights")
        if not report.key_insights:
            story.append(Paragraph("No key insights were generated for this configuration.", styles["body"]))
        else:
            for idx, ins in enumerate(report.key_insights, start=1):
                story.append(
                    KeepTogether(
                        [
                            _callout_box(
                                f"{idx}. [{ins.category}] {ins.title}",
                                ins.detail,
                                styles,
                                tone=ins.tone,
                            ),
                            Spacer(1, 5),
                        ]
                    )
                )

    # Section 7: Data Quality and Cleaning Summary
    if "data_quality" in selected and report.data_quality:
        dq = report.data_quality
        add_section_heading("Data Quality and Cleaning Summary")
        dq_tbl = [
            [
                Paragraph("<b>Quality Status</b>", styles["th"]),
                Paragraph("<b>Missing Values</b>", styles["th"]),
                Paragraph("<b>Duplicate Rows</b>", styles["th"]),
                Paragraph("<b>Records Before Cleaning</b>", styles["th"]),
                Paragraph("<b>Records After Cleaning</b>", styles["th"]),
            ],
            [
                Paragraph(_safe_xml(dq.quality_status.replace("_", " ").title()), styles["td_mono"]),
                Paragraph(f"{dq.missing_cells:,} ({dq.missing_pct:.2f}%)", styles["td_mono"]),
                Paragraph(f"{dq.duplicate_rows:,} ({dq.duplicate_pct:.2f}%)", styles["td_mono"]),
                Paragraph(f"{dq.records_before_cleaning:,}", styles["td_mono"]),
                Paragraph(f"{dq.records_after_cleaning:,}", styles["td_mono"]),
            ],
        ]
        story.append(
            _styled_table(
                dq_tbl,
                col_widths=[avail_w * 0.18, avail_w * 0.22, avail_w * 0.20, avail_w * 0.20, avail_w * 0.20],
            )
        )
        story.append(Spacer(1, 6))
        story.append(Paragraph(_safe_xml(dq.cleaning_summary), styles["body"]))
        if dq.warnings:
            story.append(Paragraph("Data Quality Observations", styles["h3"]))
            for w in dq.warnings:
                story.append(Paragraph(f"• {_safe_xml(w)}", styles["bullet"]))
        story.append(Spacer(1, 6))

    # Section 8: Conclusion and Recommendations
    if "conclusion_recommendations" in selected and report.conclusion_recommendations:
        conc = report.conclusion_recommendations
        add_section_heading("Conclusion and Recommendations")
        story.append(Paragraph("Overall Conclusion", styles["h3"]))
        story.append(Paragraph(_safe_xml(conc.overall_conclusion), styles["body"]))

        if conc.observations:
            story.append(Paragraph("Important Observations", styles["h3"]))
            for obs in conc.observations:
                story.append(Paragraph(f"• {_safe_xml(obs)}", styles["bullet"]))

        if conc.data_supported_recommendations:
            story.append(Paragraph("Data-Supported Recommendations", styles["h3"]))
            for rec in conc.data_supported_recommendations:
                story.append(Paragraph(f"• {_safe_xml(rec)}", styles["bullet"]))

        if conc.general_suggestions:
            story.append(Paragraph("General Analytical Suggestions", styles["h3"]))
            for sug in conc.general_suggestions:
                story.append(Paragraph(f"• {_safe_xml(sug)}", styles["bullet"]))

    footer_text = f"Generated {report.metadata.generated_at}  •  Author: {report.metadata.author}"
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedCanvas(
            *args,
            report_title=report.title,
            dataset_name=report.dataset_filename,
            meta_footer=footer_text,
            **kwargs,
        ),
    )
    return buf.getvalue()


def save_report_pdf_to_disk(report: ReportResponse, reports_dir: Path) -> Path:
    """Render and persist the report PDF file to the configured reports directory."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = reports_dir / f"{report.id}.pdf"
    pdf_bytes = build_report_pdf_bytes(report)
    pdf_path.write_bytes(pdf_bytes)
    return pdf_path
