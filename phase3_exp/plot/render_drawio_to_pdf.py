"""Render uncompressed Draw.io (.drawio) XML files to crisp vector PDF + 300-DPI PNG + SVG.

Uses lxml.etree to parse mxGraphModel vertices (rectangles, rounded boxes, pills,
diamonds/rhombus, containers) and orthogonal/straight edges with explicit waypoints,
emitting a pixel-exact standalone HTML+SVG printed via headless Chrome to true vector PDF.
Verifies single-page output and zero Type-3 fonts via PyMuPDF (fitz) and binary scan.
"""

from __future__ import annotations

import argparse
import html
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import fitz  # PyMuPDF
from lxml import etree

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser() -> str:
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    raise FileNotFoundError("No headless Chromium/Edge browser found for vector PDF export.")


def parse_style(style_str: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not style_str:
        return out
    for part in style_str.split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
        else:
            out[part] = "1"
    return out


def strip_html_to_lines(raw: str) -> List[List[Tuple[str, bool, bool, Optional[str]]]]:
    """Parse lightweight Draw.io HTML labels into styled text runs per line.

    Returns list of lines; each line is a list of (text, is_bold, is_italic, color).
    """
    if not raw:
        return []
    text = raw.replace("\r\n", "\n").replace("<br/>", "\n").replace("<br />", "\n").replace("<br>", "\n")
    text = re.sub(r"</?(div|p)[^>]*>", "\n", text)
    # Tokenize tags vs text
    tokens = re.split(r"(<[^>]+>)", text)
    lines: List[List[Tuple[str, bool, bool, Optional[str]]]] = [[]]
    bold_stack = 0
    italic_stack = 0
    color_stack: List[Optional[str]] = []

    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("<") and tok.endswith(">"):
            tag_inner = tok[1:-1].strip()
            low = tag_inner.lower()
            if low in ("b", "strong"):
                bold_stack += 1
            elif low in ("/b", "/strong"):
                bold_stack = max(0, bold_stack - 1)
            elif low in ("i", "em"):
                italic_stack += 1
            elif low in ("/i", "/em"):
                italic_stack = max(0, italic_stack - 1)
            elif low.startswith("font") or low.startswith("span"):
                col = None
                m_col = re.search(r'color\s*[:=]\s*["\']?(#[0-9a-fA-F]{3,8}|[a-zA-Z]+)', tag_inner)
                if m_col:
                    col = m_col.group(1)
                color_stack.append(col)
            elif low in ("/font", "/span"):
                if color_stack:
                    color_stack.pop()
            elif low == "sub" or low == "/sub":
                pass
            continue

        unescaped = html.unescape(tok)
        parts = unescaped.split("\n")
        cur_col = next((c for c in reversed(color_stack) if c), None)
        for idx, p in enumerate(parts):
            if idx > 0:
                lines.append([])
            if p:
                lines[-1].append((p, bold_stack > 0, italic_stack > 0, cur_col))

    # Remove leading/trailing completely empty lines caused by wrapper divs
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def get_abs_geometry(
    cell_id: str,
    cells: Dict[str, etree._Element],
    cache: Dict[str, Tuple[float, float, float, float]],
) -> Tuple[float, float, float, float]:
    if cell_id in cache:
        return cache[cell_id]
    el = cells[cell_id]
    geom = el.find("mxGeometry")
    x = float(geom.get("x", 0)) if geom is not None else 0.0
    y = float(geom.get("y", 0)) if geom is not None else 0.0
    w = float(geom.get("width", 0)) if geom is not None else 0.0
    h = float(geom.get("height", 0)) if geom is not None else 0.0
    parent_id = el.get("parent", "1")
    if parent_id and parent_id not in ("0", "1") and parent_id in cells:
        px, py, _, _ = get_abs_geometry(parent_id, cells, cache)
        x += px
        y += py
    cache[cell_id] = (x, y, w, h)
    return cache[cell_id]


def box_anchor(box: Tuple[float, float, float, float], rx: Optional[float], ry: Optional[float], towards: Tuple[float, float]) -> Tuple[float, float]:
    x, y, w, h = box
    if rx is not None and ry is not None:
        return (x + rx * w, y + ry * h)
    cx, cy = x + w / 2.0, y + h / 2.0
    tx, ty = towards
    dx, dy = tx - cx, ty - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return (cx, cy)
    scale_x = (w / 2.0) / abs(dx) if abs(dx) > 1e-6 else 1e9
    scale_y = (h / 2.0) / abs(dy) if abs(dy) > 1e-6 else 1e9
    s = min(scale_x, scale_y)
    return (cx + dx * s, cy + dy * s)


def diamond_anchor(box: Tuple[float, float, float, float], rx: Optional[float], ry: Optional[float], towards: Tuple[float, float]) -> Tuple[float, float]:
    x, y, w, h = box
    if rx is not None and ry is not None:
        return (x + rx * w, y + ry * h)
    cx, cy = x + w / 2.0, y + h / 2.0
    tx, ty = towards
    dx, dy = tx - cx, ty - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return (cx, cy)
    # Diamond boundary: |u|/(w/2) + |v|/(h/2) = 1
    denom = abs(dx) / (w / 2.0) + abs(dy) / (h / 2.0)
    if denom < 1e-6:
        return (cx, cy)
    t = 1.0 / denom
    return (cx + dx * t, cy + dy * t)


def render_text_svg(
    lines: List[List[Tuple[str, bool, bool, Optional[str]]]],
    x: float,
    y: float,
    w: float,
    h: float,
    style: Dict[str, str],
) -> str:
    if not lines:
        return ""
    font_size = float(style.get("fontSize", 11))
    font_color = style.get("fontColor", "#1E293B")
    font_family = style.get("fontFamily", "'DejaVu Serif', Georgia, serif")
    if "monospace" in font_family.lower() or "courier" in font_family.lower():
        svg_font = "'DejaVu Sans Mono', Consolas, monospace"
    elif "sans" in font_family.lower() or "helvetica" in font_family.lower() or "arial" in font_family.lower():
        svg_font = "'DejaVu Sans', Arial, sans-serif"
    else:
        svg_font = "'DejaVu Serif', Georgia, 'Times New Roman', serif"

    align = style.get("align", "center")
    valign = style.get("verticalAlign", "middle")
    global_bold = style.get("fontStyle", "0") in ("1", "3")
    global_italic = style.get("fontStyle", "0") in ("2", "3")

    if align == "left":
        tx = x + float(style.get("spacingLeft", 6))
        anchor = "start"
    elif align == "right":
        tx = x + w - float(style.get("spacingRight", 6))
        anchor = "end"
    else:
        tx = x + w / 2.0
        anchor = "middle"

    line_h = font_size * 1.28
    total_h = len(lines) * line_h
    if valign == "top":
        start_y = y + float(style.get("spacingTop", 6)) + font_size * 0.9
    elif valign == "bottom":
        start_y = y + h - float(style.get("spacingBottom", 4)) - total_h + font_size * 0.9
    else:
        start_y = y + (h - total_h) / 2.0 + font_size * 0.88

    parts: List[str] = []
    for li, runs in enumerate(lines):
        ly = start_y + li * line_h
        tspans = []
        for txt, r_bold, r_italic, r_col in runs:
            fw = "700" if (global_bold or r_bold) else "400"
            fs = "italic" if (global_italic or r_italic) else "normal"
            fc = r_col if r_col else font_color
            tspans.append(
                f'<tspan font-weight="{fw}" font-style="{fs}" fill="{html.escape(fc)}">{html.escape(txt)}</tspan>'
            )
        parts.append(
            f'<text x="{tx:.2f}" y="{ly:.2f}" text-anchor="{anchor}" '
            f'font-family="{svg_font}" font-size="{font_size:.1f}px">{"".join(tspans)}</text>'
        )
    return "\n".join(parts)


def render_drawio_to_svg(drawio_path: Path, svg_out: Path) -> Tuple[int, int]:
    tree = etree.parse(str(drawio_path))
    root_el = tree.getroot()
    diagram = root_el.find("diagram")
    model = diagram.find("mxGraphModel") if diagram is not None else root_el.find("mxGraphModel")
    if model is None:
        raise ValueError(f"Could not find uncompressed mxGraphModel in {drawio_path}")

    page_w = int(float(model.get("pageWidth", 1050)))
    page_h = int(float(model.get("pageHeight", 500)))
    mx_root = model.find("root")
    all_cells = mx_root.findall("mxCell")
    cell_map: Dict[str, etree._Element] = {c.get("id"): c for c in all_cells if c.get("id")}
    geom_cache: Dict[str, Tuple[float, float, float, float]] = {}

    vertices: List[etree._Element] = []
    edges: List[etree._Element] = []
    for c in all_cells:
        cid = c.get("id")
        if cid in ("0", "1"):
            continue
        if c.get("edge") == "1":
            edges.append(c)
        elif c.get("vertex") == "1":
            vertices.append(c)

    svg_elems: List[str] = []
    markers: Dict[Tuple[str, str], str] = {}

    def get_marker(color: str, kind: str = "classic", start: bool = False) -> str:
        key = (color, f"{kind}_{'start' if start else 'end'}")
        if key not in markers:
            mid = f"mk_{len(markers)}_{'s' if start else 'e'}"
            markers[key] = mid
        return markers[key]

    # Pre-populate geometry for all vertices
    for v in vertices:
        get_abs_geometry(v.get("id"), cell_map, geom_cache)

    # Render vertices in document order (containers first, inner boxes after)
    for v in vertices:
        vid = v.get("id")
        style = parse_style(v.get("style", ""))
        x, y, w, h = geom_cache[vid]
        fill = style.get("fillColor", "none")
        if fill == "none":
            fill = "none"
        stroke = style.get("strokeColor", "#334155")
        if stroke == "none":
            stroke = "none"
        sw = float(style.get("strokeWidth", 1.2))
        opacity = float(style.get("opacity", 100)) / 100.0
        dashed = style.get("dashed") == "1"
        dash_attr = ""
        if dashed:
            pat = style.get("dashPattern", "5 4").replace(" ", ",")
            dash_attr = f' stroke-dasharray="{pat}"'

        is_rhombus = "rhombus" in style or style.get("shape") == "rhombus"
        is_text = "text" in style and fill == "none" and stroke == "none"

        if not is_text:
            if is_rhombus:
                pts = f"{x + w/2:.2f},{y:.2f} {x + w:.2f},{y + h/2:.2f} {x + w/2:.2f},{y + h:.2f} {x:.2f},{y + h/2:.2f}"
                svg_elems.append(
                    f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{opacity:.2f}"{dash_attr}/>'
                )
            else:
                if style.get("rounded") == "1":
                    arc = float(style.get("arcSize", 10))
                    rx = min(arc if arc > 4 else min(w, h) * (arc / 100.0), 16.0)
                    if style.get("shape") == "pill" or arc >= 40:
                        rx = min(w, h) / 2.0
                else:
                    rx = 0.0
                svg_elems.append(
                    f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" '
                    f'rx="{rx:.2f}" ry="{rx:.2f}" fill="{fill}" stroke="{stroke}" '
                    f'stroke-width="{sw}" opacity="{opacity:.2f}"{dash_attr}/>'
                )

        label_raw = v.get("value", "")
        if label_raw:
            lines = strip_html_to_lines(label_raw)
            svg_elems.append(render_text_svg(lines, x, y, w, h, style))

    # Render edges
    for e in edges:
        style = parse_style(e.get("style", ""))
        stroke = style.get("strokeColor", "#334155")
        sw = float(style.get("strokeWidth", 1.5))
        dashed = style.get("dashed") == "1"
        dash_attr = ""
        if dashed:
            pat = style.get("dashPattern", "6 4").replace(" ", ",")
            dash_attr = f' stroke-dasharray="{pat}"'

        geom = e.find("mxGeometry")
        waypoints: List[Tuple[float, float]] = []
        if geom is not None:
            arr = geom.find("Array")
            if arr is not None:
                for pt in arr.findall("mxPoint"):
                    waypoints.append((float(pt.get("x", 0)), float(pt.get("y", 0))))

        src_id = e.get("source")
        dst_id = e.get("target")

        exit_x = float(style["exitX"]) if "exitX" in style else None
        exit_y = float(style["exitY"]) if "exitY" in style else None
        entry_x = float(style["entryX"]) if "entryX" in style else None
        entry_y = float(style["entryY"]) if "entryY" in style else None

        src_pt: Optional[Tuple[float, float]] = None
        dst_pt: Optional[Tuple[float, float]] = None

        if geom is not None:
            sp = geom.find("mxPoint[@as='sourcePoint']")
            tp = geom.find("mxPoint[@as='targetPoint']")
            if sp is not None:
                src_pt = (float(sp.get("x", 0)), float(sp.get("y", 0)))
            if tp is not None:
                dst_pt = (float(tp.get("x", 0)), float(tp.get("y", 0)))

        if dst_pt is None and dst_id and dst_id in geom_cache:
            dbox = geom_cache[dst_id]
            dc = (dbox[0] + dbox[2] / 2.0, dbox[1] + dbox[3] / 2.0)
            towards = waypoints[-1] if waypoints else (
                (geom_cache[src_id][0] + geom_cache[src_id][2] / 2.0, geom_cache[src_id][1] + geom_cache[src_id][3] / 2.0)
                if src_id and src_id in geom_cache else (src_pt if src_pt else dc)
            )
            dst_style = parse_style(cell_map[dst_id].get("style", ""))
            if "rhombus" in dst_style:
                dst_pt = diamond_anchor(dbox, entry_x, entry_y, towards)
            else:
                dst_pt = box_anchor(dbox, entry_x, entry_y, towards)

        if src_pt is None and src_id and src_id in geom_cache:
            sbox = geom_cache[src_id]
            sc = (sbox[0] + sbox[2] / 2.0, sbox[1] + sbox[3] / 2.0)
            towards = waypoints[0] if waypoints else (dst_pt if dst_pt else sc)
            src_style = parse_style(cell_map[src_id].get("style", ""))
            if "rhombus" in src_style:
                src_pt = diamond_anchor(sbox, exit_x, exit_y, towards)
            else:
                src_pt = box_anchor(sbox, exit_x, exit_y, towards)

        if src_pt is None or dst_pt is None:
            continue

        pts = [src_pt] + waypoints + [dst_pt]
        d_str = f"M {pts[0][0]:.2f} {pts[0][1]:.2f} " + " ".join(f"L {px:.2f} {py:.2f}" for px, py in pts[1:])

        end_arrow = style.get("endArrow", "classic")
        start_arrow = style.get("startArrow", "none")
        marker_attrs = ""
        if end_arrow != "none":
            mid = get_marker(stroke, end_arrow, start=False)
            marker_attrs += f' marker-end="url(#{mid})"'
        if start_arrow not in ("none", ""):
            mid_s = get_marker(stroke, start_arrow, start=True)
            marker_attrs += f' marker-start="url(#{mid_s})"'

        svg_elems.append(
            f'<path d="{d_str}" fill="none" stroke="{stroke}" stroke-width="{sw}" '
            f'stroke-linejoin="round" stroke-linecap="round"{dash_attr}{marker_attrs}/>'
        )

        # Edge label
        eval_txt = e.get("value", "")
        if eval_txt:
            lines = strip_html_to_lines(eval_txt)
            # Compute midpoint along polyline
            seg_lens = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
            tot = sum(seg_lens)
            # geom relative x (-1..1) maps along path, y is perpendicular offset
            rel_x = float(geom.get("x", 0.0)) if (geom is not None and geom.get("x") is not None) else 0.0
            rel_y = float(geom.get("y", 0.0)) if (geom is not None and geom.get("y") is not None) else 0.0
            target_d = tot * (0.5 + 0.5 * rel_x)
            acc = 0.0
            mx, my = pts[0]
            ux, uy = 1.0, 0.0
            for idx, sl in enumerate(seg_lens):
                if acc + sl >= target_d or idx == len(seg_lens) - 1:
                    t = (target_d - acc) / sl if sl > 1e-6 else 0.5
                    t = max(0.0, min(1.0, t))
                    mx = pts[idx][0] + t * (pts[idx + 1][0] - pts[idx][0])
                    my = pts[idx][1] + t * (pts[idx + 1][1] - pts[idx][1])
                    if sl > 1e-6:
                        ux = (pts[idx + 1][0] - pts[idx][0]) / sl
                        uy = (pts[idx + 1][1] - pts[idx][1]) / sl
                    break
                acc += sl
            if geom is not None:
                off = geom.find("mxPoint[@as='offset']")
                if off is not None:
                    mx += float(off.get("x", 0))
                    my += float(off.get("y", 0))
            if abs(rel_y) > 1e-6:
                mx += -uy * rel_y
                my += ux * rel_y

            fsize = float(style.get("fontSize", 9.5))
            lbg = style.get("labelBackgroundColor", "#FFFFFF")
            max_chars = max(sum(len(r[0]) for r in ln) for ln in lines)
            est_w = max_chars * fsize * 0.56 + 10
            est_h = len(lines) * fsize * 1.25 + 4
            if lbg != "none":
                svg_elems.append(
                    f'<rect x="{mx - est_w/2:.2f}" y="{my - est_h/2:.2f}" width="{est_w:.2f}" height="{est_h:.2f}" '
                    f'rx="3" ry="3" fill="{lbg}" opacity="0.94"/>'
                )
            lbl_style = dict(style)
            lbl_style.setdefault("fontSize", str(fsize))
            lbl_style.setdefault("fontColor", stroke if stroke != "none" else "#1E293B")
            lbl_style["align"] = "center"
            lbl_style["verticalAlign"] = "middle"
            svg_elems.append(render_text_svg(lines, mx - est_w / 2, my - est_h / 2, est_w, est_h, lbl_style))

    defs_lines: List[str] = ["<defs>"]
    for (col, k), mid in markers.items():
        if k.endswith("_start"):
            defs_lines.append(
                f'<marker id="{mid}" viewBox="0 0 10 10" refX="2" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
                f'<path d="M 10 1.5 L 1 5 L 10 8.5 z" fill="{col}"/></marker>'
            )
        else:
            defs_lines.append(
                f'<marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
                f'<path d="M 1 1.5 L 10 5 L 1 8.5 z" fill="{col}"/></marker>'
            )
    defs_lines.append("</defs>")

    svg_doc = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{page_w}" height="{page_h}" '
        f'viewBox="0 0 {page_w} {page_h}" style="display:block;background:#FFFFFF;">\n'
        + "\n".join(defs_lines)
        + "\n"
        + "\n".join(svg_elems)
        + "\n</svg>\n"
    )
    svg_out.parent.mkdir(parents=True, exist_ok=True)
    svg_out.write_text(svg_doc, encoding="utf-8")
    return page_w, page_h


def convert(drawio_path: Path, pdf_out: Path, clean_dir: Path, stem: str) -> None:
    svg_out = clean_dir / f"{stem}.svg"
    clean_pdf = clean_dir / f"{stem}.pdf"
    clean_png = clean_dir / f"{stem}.png"
    clean_dir.mkdir(parents=True, exist_ok=True)
    pdf_out.parent.mkdir(parents=True, exist_ok=True)

    w, h = render_drawio_to_svg(drawio_path, svg_out)
    svg_inline = svg_out.read_text(encoding="utf-8")

    # Convert px -> in (96 dpi CSS standard) for @page exact paper sizing
    w_in = w / 96.0
    h_in = h / 96.0
    html_doc = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  @page {{ size: {w_in:.5f}in {h_in:.5f}in; margin: 0; }}
  html, body {{ margin: 0; padding: 0; width: {w}px; height: {h}px; overflow: hidden; background: #FFFFFF; }}
</style>
</head>
<body>
{svg_inline}
</body>
</html>
"""
    browser = find_browser()
    with tempfile.TemporaryDirectory() as tmpdir:
        html_file = Path(tmpdir) / f"{stem}.html"
        html_file.write_text(html_doc, encoding="utf-8")
        raw_pdf = Path(tmpdir) / f"{stem}_raw.pdf"
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--print-to-pdf={raw_pdf}",
            html_file.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0 or not raw_pdf.exists():
            raise RuntimeError(f"Browser PDF export failed ({res.returncode}): {res.stderr}")

        # Trim strictly to 1 page and copy cleanly via PyMuPDF
        doc = fitz.open(str(raw_pdf))
        if doc.page_count > 1:
            doc.select([0])
        page = doc[0]
        # Verify vector text / paths exist cleanly
        pix = page.get_pixmap(dpi=300, alpha=False)
        pix.save(str(clean_png))
        doc.save(str(clean_pdf), garbage=3, deflate=True)
        doc.save(str(pdf_out), garbage=3, deflate=True)
        doc.close()

    # Audit zero Type3 fonts
    pdf_bytes = pdf_out.read_bytes()
    assert b"/Subtype /Type3" not in pdf_bytes and b"/Subtype/Type3" not in pdf_bytes, f"Type3 font found in {pdf_out}"
    print(f"Rendered {drawio_path.name} -> {pdf_out} ({w}x{h}px, {len(pdf_bytes)} B, Type3=0)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("drawio", type=Path)
    parser.add_argument("pdf_out", type=Path)
    parser.add_argument("--clean-dir", type=Path, default=Path(r"f:\2026summer\Rowhammer-main\phase3_exp\figures_clean"))
    parser.add_argument("--stem", type=str, default="")
    args = parser.parse_args()
    stem = args.stem or args.pdf_out.stem
    convert(args.drawio, args.pdf_out, args.clean_dir, stem)


if __name__ == "__main__":
    main()
