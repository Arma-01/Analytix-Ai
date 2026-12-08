"""High-DPI Pillow chart renderer converting Analytix AI ChartPayload specs into PNG images for PDF export."""

from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

PALETTE = [
    (37, 99, 235),    # Electric Blue #2563EB
    (14, 165, 233),   # Sky Blue #0EA5E9
    (16, 185, 129),   # Emerald #10B981
    (245, 158, 11),   # Amber #F59E0B
    (139, 92, 246),   # Violet #8B5CF6
    (236, 72, 153),   # Pink #EC4899
]

BG_COLOR = (255, 255, 255)
PLOT_BG = (248, 250, 252)
BORDER_COLOR = (203, 213, 225)
GRID_COLOR = (226, 232, 240)
AXIS_COLOR = (100, 116, 139)
TEXT_DARK = (15, 23, 42)
TEXT_MUTED = (71, 85, 105)


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    """Load a crisp TrueType font on Windows/Linux, falling back to Pillow default."""
    candidates = (
        ["arialbd.ttf", "calibrib.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"]
        if bold
        else ["arial.ttf", "calibri.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fmt_num(val: float) -> str:
    if not math.isfinite(val):
        return "0"
    abs_v = abs(val)
    if abs_v >= 1_000_000:
        return f"{val / 1_000_000:.2f}M"
    if abs_v >= 10_000:
        return f"{val / 1_000:.1f}K"
    if abs_v >= 100 or float(val).is_integer():
        return f"{val:,.0f}"
    return f"{val:,.2f}".rstrip("0").rstrip(".")


def _truncate(text: str, max_len: int = 18) -> str:
    clean = str(text or "").replace("\n", " ").strip()
    return clean if len(clean) <= max_len else clean[: max_len - 1] + "…"


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _compute_bounds(values: Sequence[float], include_zero: bool = True) -> Tuple[float, float]:
    finite = [v for v in values if math.isfinite(v)]
    if not finite:
        return 0.0, 1.0
    lo = min(finite)
    hi = max(finite)
    if include_zero:
        lo = min(0.0, lo)
        hi = max(0.0, hi)
    if lo == hi:
        pad = abs(lo) * 0.15 if lo != 0 else 1.0
        return lo - pad, hi + pad
    span = hi - lo
    return lo - (0.05 * span if lo < 0 else 0.0), hi + 0.1 * span


def _draw_axes_grid(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    y_min: float,
    y_max: float,
    font_sm: ImageFont.ImageFont,
    y_ticks: int = 5,
    horizontal_bars: bool = False,
) -> None:
    x0, y0, x1, y1 = box
    draw.rectangle([x0, y0, x1, y1], fill=PLOT_BG, outline=BORDER_COLOR, width=1)

    if horizontal_bars:
        for i in range(y_ticks + 1):
            frac = i / y_ticks
            gx = int(x0 + frac * (x1 - x0))
            val = y_min + frac * (y_max - y_min)
            draw.line([(gx, y0), (gx, y1)], fill=GRID_COLOR, width=1)
            lbl = _fmt_num(val)
            bbox = draw.textbbox((0, 0), lbl, font=font_sm)
            tw = bbox[2] - bbox[0]
            draw.text((gx - tw // 2, y1 + 8), lbl, fill=TEXT_MUTED, font=font_sm)
        draw.line([(x0, y1), (x1, y1)], fill=AXIS_COLOR, width=2)
        draw.line([(x0, y0), (x0, y1)], fill=AXIS_COLOR, width=2)
        return

    for i in range(y_ticks + 1):
        frac = i / y_ticks
        gy = int(y1 - frac * (y1 - y0))
        val = y_min + frac * (y_max - y_min)
        draw.line([(x0, gy), (x1, gy)], fill=GRID_COLOR, width=1)
        lbl = _fmt_num(val)
        bbox = draw.textbbox((0, 0), lbl, font=font_sm)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text((x0 - tw - 10, gy - th // 2), lbl, fill=TEXT_MUTED, font=font_sm)

    draw.line([(x0, y1), (x1, y1)], fill=AXIS_COLOR, width=2)
    draw.line([(x0, y0), (x0, y1)], fill=AXIS_COLOR, width=2)


def _draw_legend(
    draw: ImageDraw.ImageDraw,
    items: List[Tuple[str, Tuple[int, int, int]]],
    start_x: int,
    y: int,
    max_x: int,
    font_sm: ImageFont.ImageFont,
) -> None:
    cx = start_x
    for label, color in items[:6]:
        short_lbl = _truncate(label, 20)
        bbox = draw.textbbox((0, 0), short_lbl, font=font_sm)
        item_w = 18 + (bbox[2] - bbox[0]) + 18
        if cx + item_w > max_x:
            break
        draw.rectangle([cx, y + 3, cx + 12, y + 15], fill=color)
        draw.text((cx + 18, y), short_lbl, fill=TEXT_DARK, font=font_sm)
        cx += item_w


def render_chart_png(chart: Dict[str, Any], width: int = 1320, height: int = 660) -> Optional[bytes]:
    """Render a ChartPayload dictionary into a crisp PNG byte buffer suitable for ReportLab PDFs."""
    if not chart:
        return None
    chart_type = chart.get("chart_type")
    if chart_type in (None, "kpi", "table") or chart.get("validation_gate") == "failed":
        return None
    plotly_spec = chart.get("plotly") or {}
    traces = plotly_spec.get("data") or []
    if not traces:
        return None

    img = Image.new("RGB", (width, height), BG_COLOR)
    draw = ImageDraw.Draw(img)

    font_title = _load_font(26, bold=True)
    font_sub = _load_font(18, bold=False)
    font_axis = _load_font(16, bold=True)
    font_tick = _load_font(15, bold=False)

    title = _truncate(chart.get("title") or "Analytical Visualization", 76)
    subtitle_parts = [f"Chart Type: {str(chart_type).upper()}"]
    if chart.get("x_label"):
        subtitle_parts.append(f"X: {chart['x_label']}")
    if chart.get("y_label"):
        subtitle_parts.append(f"Y: {chart['y_label']}")
    subtitle = "  |  ".join(subtitle_parts)

    draw.rectangle([1, 1, width - 2, height - 2], outline=BORDER_COLOR, width=2)
    draw.text((36, 22), title, fill=TEXT_DARK, font=font_title)
    draw.text((36, 56), subtitle, fill=TEXT_MUTED, font=font_sub)

    plot_box = (115, 118, width - 48, height - 92)
    x0, y0, x1, y1 = plot_box

    if chart_type == "pie":
        trace = traces[0]
        labels = [str(lbl) for lbl in (trace.get("labels") or [])]
        values = [max(0.0, _safe_float(v) or 0.0) for v in (trace.get("values") or [])]
        total = sum(values)
        if total <= 0:
            return None

        cx = int(width * 0.34)
        cy = int((y0 + y1) / 2) + 8
        radius = min(int((y1 - y0) * 0.44), 210)
        bbox = [cx - radius, cy - radius, cx + radius, cy + radius]

        start_angle = -90.0
        for idx, (lbl, val) in enumerate(zip(labels, values)):
            sweep = (val / total) * 360.0
            color = PALETTE[idx % len(PALETTE)]
            draw.pieslice(bbox, start=start_angle, end=start_angle + sweep, fill=color, outline=BG_COLOR, width=3)
            start_angle += sweep

        # Donut inner cutout
        hole_r = int(radius * 0.48)
        draw.ellipse([cx - hole_r, cy - hole_r, cx + hole_r, cy + hole_r], fill=BG_COLOR)
        center_txt = _fmt_num(total)
        cb = draw.textbbox((0, 0), center_txt, font=font_axis)
        draw.text((cx - (cb[2] - cb[0]) // 2, cy - (cb[3] - cb[1]) // 2), center_txt, fill=TEXT_DARK, font=font_axis)

        # Right-hand detailed legend
        lx = int(width * 0.60)
        ly = y0 + 28
        for idx, (lbl, val) in enumerate(zip(labels[:10], values[:10])):
            color = PALETTE[idx % len(PALETTE)]
            pct = (val / total) * 100.0
            draw.rectangle([lx, ly + 4, lx + 16, ly + 20], fill=color)
            entry = f"{_truncate(lbl, 24)} — {_fmt_num(val)} ({pct:.1f}%)"
            draw.text((lx + 26, ly), entry, fill=TEXT_DARK, font=font_tick)
            ly += 36

    elif chart_type == "box":
        box_traces = [t for t in traces if t.get("type") == "box"]
        if not box_traces:
            return None
        all_vals: List[float] = []
        for t in box_traces:
            for key in ("lowerfence", "q1", "median", "q3", "upperfence", "mean"):
                arr = t.get(key) or []
                for v in arr:
                    fv = _safe_float(v)
                    if fv is not None:
                        all_vals.append(fv)
        outlier_traces = [t for t in traces if t.get("type") == "scatter"]
        for ot in outlier_traces:
            for v in (ot.get("y") or []):
                fv = _safe_float(v)
                if fv is not None:
                    all_vals.append(fv)

        y_min, y_max = _compute_bounds(all_vals, include_zero=False)
        _draw_axes_grid(draw, plot_box, y_min, y_max, font_tick)

        def _y_px(val: float) -> int:
            return int(y1 - ((val - y_min) / (y_max - y_min)) * (y1 - y0))

        n = len(box_traces)
        slot_w = (x1 - x0) / max(n, 1)
        box_w = min(72, int(slot_w * 0.46))

        label_to_x: Dict[str, int] = {}
        for idx, t in enumerate(box_traces):
            cx = int(x0 + (idx + 0.5) * slot_w)
            lbl = str(t.get("name") or f"Group {idx + 1}")
            label_to_x[lbl] = cx
            color = PALETTE[idx % len(PALETTE)]

            lf = _safe_float((t.get("lowerfence") or [None])[0])
            q1 = _safe_float((t.get("q1") or [None])[0])
            med = _safe_float((t.get("median") or [None])[0])
            q3 = _safe_float((t.get("q3") or [None])[0])
            uf = _safe_float((t.get("upperfence") or [None])[0])

            if None in (lf, q1, med, q3, uf):
                continue

            py_lf, py_q1, py_med, py_q3, py_uf = _y_px(lf), _y_px(q1), _y_px(med), _y_px(q3), _y_px(uf)
            draw.line([(cx, py_uf), (cx, py_q3)], fill=color, width=2)
            draw.line([(cx, py_q1), (cx, py_lf)], fill=color, width=2)
            cap = max(8, box_w // 3)
            draw.line([(cx - cap, py_uf), (cx + cap, py_uf)], fill=color, width=2)
            draw.line([(cx - cap, py_lf), (cx + cap, py_lf)], fill=color, width=2)

            light_fill = (min(255, color[0] + 170), min(255, color[1] + 170), min(255, color[2] + 170))
            draw.rectangle([cx - box_w // 2, py_q3, cx + box_w // 2, py_q1], fill=light_fill, outline=color, width=2)
            draw.line([(cx - box_w // 2, py_med), (cx + box_w // 2, py_med)], fill=TEXT_DARK, width=3)

            short_lbl = _truncate(lbl, 14)
            lb = draw.textbbox((0, 0), short_lbl, font=font_tick)
            draw.text((cx - (lb[2] - lb[0]) // 2, y1 + 10), short_lbl, fill=TEXT_DARK, font=font_tick)

        for ot in outlier_traces:
            for ox, oy in zip(ot.get("x") or [], ot.get("y") or []):
                cx = label_to_x.get(str(ox))
                fv = _safe_float(oy)
                if cx is not None and fv is not None:
                    py = _y_px(fv)
                    draw.ellipse([cx - 5, py - 5, cx + 5, py + 5], outline=(217, 119, 6), width=2)

    elif chart_type == "scatter":
        marker_trace = traces[0]
        xs = [_safe_float(v) for v in (marker_trace.get("x") or [])]
        ys = [_safe_float(v) for v in (marker_trace.get("y") or [])]
        pts = [(xv, yv) for xv, yv in zip(xs, ys) if xv is not None and yv is not None]
        if not pts:
            return None

        x_vals = [p[0] for p in pts]
        y_vals = [p[1] for p in pts]
        x_min, x_max = _compute_bounds(x_vals, include_zero=False)
        y_min, y_max = _compute_bounds(y_vals, include_zero=False)
        _draw_axes_grid(draw, plot_box, y_min, y_max, font_tick)

        # X tick labels
        for i in range(5):
            frac = i / 4
            gx = int(x0 + frac * (x1 - x0))
            val = x_min + frac * (x_max - x_min)
            lbl = _fmt_num(val)
            lb = draw.textbbox((0, 0), lbl, font=font_tick)
            draw.text((gx - (lb[2] - lb[0]) // 2, y1 + 8), lbl, fill=TEXT_MUTED, font=font_tick)

        def _px(xv: float, yv: float) -> Tuple[int, int]:
            px = int(x0 + ((xv - x_min) / (x_max - x_min)) * (x1 - x0))
            py = int(y1 - ((yv - y_min) / (y_max - y_min)) * (y1 - y0))
            return px, py

        for xv, yv in pts[:1500]:
            px, py = _px(xv, yv)
            draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=PALETTE[0], outline=(255, 255, 255), width=1)

        if len(traces) > 1:
            fit_trace = traces[1]
            fx = [_safe_float(v) for v in (fit_trace.get("x") or [])]
            fy = [_safe_float(v) for v in (fit_trace.get("y") or [])]
            if len(fx) >= 2 and len(fy) >= 2 and None not in (fx[0], fx[1], fy[0], fy[1]):
                p1 = _px(fx[0], fy[0])
                p2 = _px(fx[1], fy[1])
                draw.line([p1, p2], fill=PALETTE[2], width=3)
                _draw_legend(draw, [("Observed Samples", PALETTE[0]), ("Linear Fit", PALETTE[2])], x0, 86, x1, font_tick)

    elif chart_type == "line":
        x_labels = [str(v) for v in (traces[0].get("x") or [])]
        if not x_labels:
            return None
        all_y: List[float] = []
        for t in traces:
            for v in (t.get("y") or []):
                fv = _safe_float(v)
                if fv is not None:
                    all_y.append(fv)

        y_min, y_max = _compute_bounds(all_y, include_zero=True)
        _draw_axes_grid(draw, plot_box, y_min, y_max, font_tick)

        n = len(x_labels)
        def _x_px(idx: int) -> int:
            if n <= 1:
                return int((x0 + x1) / 2)
            return int(x0 + 24 + (idx / (n - 1)) * (x1 - x0 - 48))

        def _y_px(val: float) -> int:
            return int(y1 - ((val - y_min) / (y_max - y_min)) * (y1 - y0))

        legend_items: List[Tuple[str, Tuple[int, int, int]]] = []
        for s_idx, t in enumerate(traces[:5]):
            color = PALETTE[s_idx % len(PALETTE)]
            legend_items.append((str(t.get("name") or f"Series {s_idx + 1}"), color))
            y_vals = [_safe_float(v) for v in (t.get("y") or [])]
            pts = [(_x_px(i), _y_px(yv)) for i, yv in enumerate(y_vals) if yv is not None]
            if len(pts) >= 2:
                draw.line(pts, fill=color, width=3)
            for px, py in pts:
                draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=color, outline=BG_COLOR, width=1)

        step = max(1, math.ceil(n / 8))
        for i in range(0, n, step):
            lbl = _truncate(x_labels[i], 14)
            lb = draw.textbbox((0, 0), lbl, font=font_tick)
            draw.text((_x_px(i) - (lb[2] - lb[0]) // 2, y1 + 10), lbl, fill=TEXT_MUTED, font=font_tick)

        if len(legend_items) > 1:
            _draw_legend(draw, legend_items, x0, 86, x1, font_tick)

    else:
        # Bar or Histogram
        first_trace = traces[0]
        is_horizontal = first_trace.get("orientation") == "h"

        if is_horizontal:
            y_labels = [str(v) for v in (first_trace.get("y") or [])]
            x_vals = [_safe_float(v) or 0.0 for v in (first_trace.get("x") or [])]
            if not y_labels:
                return None
            # Adjust left margin for horizontal labels
            h_box = (210, 118, width - 48, height - 92)
            hx0, hy0, hx1, hy1 = h_box
            v_min, v_max = _compute_bounds(x_vals, include_zero=True)
            _draw_axes_grid(draw, h_box, v_min, v_max, font_tick, horizontal_bars=True)

            n = len(y_labels)
            slot_h = (hy1 - hy0) / max(n, 1)
            bar_h = max(8, min(38, int(slot_h * 0.62)))
            zero_x = int(hx0 + ((0.0 - v_min) / (v_max - v_min)) * (hx1 - hx0))

            for idx, (lbl, val) in enumerate(zip(y_labels, x_vals)):
                cy = int(hy1 - (idx + 0.5) * slot_h)
                vx = int(hx0 + ((val - v_min) / (v_max - v_min)) * (hx1 - hx0))
                left_x, right_x = min(zero_x, vx), max(zero_x, vx)
                draw.rectangle([left_x, cy - bar_h // 2, max(left_x + 2, right_x), cy + bar_h // 2], fill=PALETTE[0])

                short_lbl = _truncate(lbl, 22)
                lb = draw.textbbox((0, 0), short_lbl, font=font_tick)
                draw.text((hx0 - (lb[2] - lb[0]) - 10, cy - (lb[3] - lb[1]) // 2), short_lbl, fill=TEXT_DARK, font=font_tick)
        else:
            x_labels = [str(v) for v in (first_trace.get("x") or [])]
            if not x_labels:
                return None
            all_y = []
            for t in traces:
                for v in (t.get("y") or []):
                    fv = _safe_float(v)
                    if fv is not None:
                        all_y.append(fv)

            y_min, y_max = _compute_bounds(all_y, include_zero=True)
            _draw_axes_grid(draw, plot_box, y_min, y_max, font_tick)

            n_cats = len(x_labels)
            n_series = min(len(traces), 5)
            slot_w = (x1 - x0) / max(n_cats, 1)
            group_w = slot_w * 0.72
            bar_w = max(4, int(group_w / n_series) - 2)
            zero_y = int(y1 - ((0.0 - y_min) / (y_max - y_min)) * (y1 - y0))

            legend_items = []
            for s_idx, t in enumerate(traces[:n_series]):
                color = PALETTE[s_idx % len(PALETTE)]
                legend_items.append((str(t.get("name") or f"Series {s_idx + 1}"), color))
                y_vals = [_safe_float(v) or 0.0 for v in (t.get("y") or [])]
                for c_idx, val in enumerate(y_vals[:n_cats]):
                    group_start = x0 + c_idx * slot_w + (slot_w - group_w) / 2
                    bx0 = int(group_start + s_idx * (bar_w + 2))
                    bx1 = bx0 + bar_w
                    vy = int(y1 - ((val - y_min) / (y_max - y_min)) * (y1 - y0))
                    top_y, bot_y = min(zero_y, vy), max(zero_y, vy)
                    draw.rectangle([bx0, top_y, bx1, max(top_y + 2, bot_y)], fill=color)

            label_step = max(1, math.ceil(n_cats / 10))
            for c_idx in range(0, n_cats, label_step):
                cx = int(x0 + (c_idx + 0.5) * slot_w)
                short_lbl = _truncate(x_labels[c_idx], 13)
                lb = draw.textbbox((0, 0), short_lbl, font=font_tick)
                draw.text((cx - (lb[2] - lb[0]) // 2, y1 + 10), short_lbl, fill=TEXT_DARK, font=font_tick)

            if n_series > 1:
                _draw_legend(draw, legend_items, x0, 86, x1, font_tick)

    # Bottom axis title if applicable
    if chart_type != "pie" and chart.get("x_label"):
        x_title = _truncate(str(chart["x_label"]), 50)
        xb = draw.textbbox((0, 0), x_title, font=font_axis)
        draw.text((int((x0 + x1) / 2) - (xb[2] - xb[0]) // 2, height - 34), x_title, fill=TEXT_MUTED, font=font_axis)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
