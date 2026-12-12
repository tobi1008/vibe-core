"""Vẽ sơ đồ khối theo phong cách draw.io (khung nhóm màu, hộp bo góc) ra SVG."""
from html import escape

F = "Helvetica, Arial, sans-serif"
PAL = {  # head, stroke, body
    "blue": ("#dae8fc", "#6c8ebf", "#f4f8fe"),
    "purple": ("#e1d5e7", "#9673a6", "#f9f5fb"),
    "green": ("#d5e8d4", "#82b366", "#f5faf4"),
    "orange": ("#ffe6cc", "#d79b00", "#fffaf1"),
    "gray": ("#f5f5f5", "#666666", "#fafafa"),
    "yellow": ("#fff2cc", "#d6b656", "#fffbea"),
    "red": ("#f8cecc", "#b85450", "#fdf3f3"),
}
ARROW_COLORS = ["#333333", "#b85450", "#3b6fb6", "#82b366", "#d79b00", "#777777"]


class Canvas:
    def __init__(self, w, h, title=None):
        self.w, self.h = w, h
        self.o = []
        if title:
            self.text(w / 2, 34, title, 20, bold=True)

    def text(self, x, y, s, size=14, bold=False, color="#111", anchor="middle", italic=False, halo=False):
        st = (' font-weight="bold"' if bold else "") + (' font-style="italic"' if italic else "")
        if halo:
            st += ' stroke="#ffffff" stroke-width="5" stroke-linejoin="round" paint-order="stroke"'
        self.o.append(f'<text x="{x}" y="{y}" font-family="{F}" font-size="{size}" fill="{color}" '
                      f'text-anchor="{anchor}"{st}>{escape(s)}</text>')

    def lines(self, cx, cy, lines, size=14, first_bold=False, color="#111", gap=None):
        gap = gap or size * 1.3
        y0 = cy - (len(lines) - 1) * gap / 2 + size * 0.35
        for i, s in enumerate(lines):
            self.text(cx, y0 + i * gap, s, size, bold=(first_bold and i == 0), color=color)

    def group(self, x, y, w, h, title, pal, sub=None, sw=1.6, dash=None):
        head, stroke, body = PAL[pal]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{body}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
        self.o.append(f'<path d="M{x},{y+40} L{x},{y+12} Q{x},{y} {x+12},{y} L{x+w-12},{y} Q{x+w},{y} {x+w},{y+12} '
                      f'L{x+w},{y+40} Z" fill="{head}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
        self.text(x + w / 2, y + 26, title, 17, True)
        if sub:
            self.text(x + w / 2, y + 60, sub, 12.5, color="#555", italic=True)

    def box(self, x, y, w, h, lines, pal="gray", fill="#ffffff", size=14, first_bold=False, dash=None, rx=7):
        stroke = PAL[pal][1]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"{d}/>')
        self.lines(x + w / 2, y + h / 2, lines, size, first_bold)
        return (x, y, w, h)

    def ellipse(self, cx, cy, rx, ry, lines, pal="gray", size=15):
        head, stroke, _ = PAL[pal]
        self.o.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{head}" stroke="{stroke}" stroke-width="1.5"/>')
        self.lines(cx, cy, lines, size, True)

    def cylinder(self, x, y, w, h, lines, pal="yellow", size=13.5):
        head, stroke, _ = PAL[pal]
        e = 10
        self.o.append(f'<path d="M{x},{y+e} A{w/2},{e} 0 0 1 {x+w},{y+e} L{x+w},{y+h-e} A{w/2},{e} 0 0 1 {x},{y+h-e} Z" '
                      f'fill="{head}" stroke="{stroke}" stroke-width="1.5"/>')
        self.o.append(f'<path d="M{x},{y+e} A{w/2},{e} 0 0 0 {x+w},{y+e}" fill="none" stroke="{stroke}" stroke-width="1.5"/>')
        self.lines(x + w / 2, y + h / 2 + 5, lines, size, True)

    def node3d(self, x, y, w, h, title, pal, stereo="«node»", d=14):
        """Nút UML (khối hộp 3D) dùng cho sơ đồ triển khai."""
        head, stroke, body = PAL[pal]
        self.o.append(f'<path d="M{x},{y+d} L{x+d},{y} L{x+w+d},{y} L{x+w+d},{y+h-d} L{x+w},{y+h} L{x+w},{y+d} Z" '
                      f'fill="{head}" stroke="{stroke}" stroke-width="1.5"/>')
        self.o.append(f'<line x1="{x+w}" y1="{y+d}" x2="{x+w+d}" y2="{y}" stroke="{stroke}" stroke-width="1.5"/>')
        self.o.append(f'<rect x="{x}" y="{y+d}" width="{w}" height="{h-d}" fill="{body}" stroke="{stroke}" stroke-width="1.5"/>')
        self.text(x + w / 2, y + d + 20, stereo, 12, color="#555", italic=True)
        self.text(x + w / 2, y + d + 40, title, 16, True)

    def component(self, x, y, w, h, lines, pal="purple", stereo="«component»", size=13.5):
        stroke = PAL[pal][1]
        self.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="#ffffff" stroke="{stroke}" stroke-width="1.5"/>')
        ix, iy = x + w - 24, y + 8  # biểu tượng component
        self.o.append(f'<rect x="{ix}" y="{iy}" width="14" height="18" fill="#fff" stroke="{stroke}"/>'
                      f'<rect x="{ix-4}" y="{iy+3}" width="8" height="4" fill="#fff" stroke="{stroke}"/>'
                      f'<rect x="{ix-4}" y="{iy+11}" width="8" height="4" fill="#fff" stroke="{stroke}"/>')
        allx = [stereo] + lines if stereo else lines
        gap = size * 1.3
        y0 = y + h / 2 - (len(allx) - 1) * gap / 2 + size * 0.35
        for i, s in enumerate(allx):
            if stereo and i == 0:
                self.text(x + w / 2 - 8, y0, s, 11.5, color="#666", italic=True)
            else:
                self.text(x + w / 2 - 8, y0 + i * gap, s, size, bold=(i == (1 if stereo else 0)))

    def arrow(self, pts, label=None, color="#333333", dash=None, start=False, end=True, sw=1.5,
              lpos=None, lsize=12.5, lcolor=None, lanchor="middle"):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        p = " ".join(f"{x},{y}" for x, y in pts)
        m = (f' marker-end="url(#a{color[1:]})"' if end else "") + (f' marker-start="url(#s{color[1:]})"' if start else "")
        self.o.append(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="{sw}"{d}{m}/>')
        if label:
            if lpos is None:
                (x1, y1), (x2, y2) = pts[len(pts) // 2 - 1], pts[len(pts) // 2]
                lpos = ((x1 + x2) / 2, (y1 + y2) / 2 - 6)
            for i, s in enumerate(label.split("\n")):
                self.text(lpos[0], lpos[1] + i * 15, s, lsize, color=lcolor or ("#444" if color == "#333333" else color),
                          anchor=lanchor, halo=True)

    def raw(self, s):
        self.o.append(s)

    def save(self, path):
        defs = "".join(
            f'<marker id="a{c[1:]}" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto"><path d="M0,1 L9,5 L0,9 Z" fill="{c}"/></marker>'
            f'<marker id="s{c[1:]}" markerWidth="10" markerHeight="10" refX="1" refY="5" orient="auto"><path d="M10,1 L1,5 L10,9 Z" fill="{c}"/></marker>'
            for c in ARROW_COLORS)
        defs += ('<marker id="tri" markerWidth="14" markerHeight="14" refX="13" refY="7" orient="auto">'
                 '<path d="M1,1 L13,7 L1,13 Z" fill="#fff" stroke="#333"/></marker>'
                 '<marker id="open" markerWidth="12" markerHeight="12" refX="11" refY="6" orient="auto">'
                 '<path d="M1,1 L11,6 L1,11" fill="none" stroke="#333" stroke-width="1.3"/></marker>')
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}">'
                    f'<defs>{defs}</defs><rect width="{self.w}" height="{self.h}" fill="#ffffff"/>'
                    + "\n".join(self.o) + "</svg>")
