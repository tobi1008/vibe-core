"""Thư viện nhỏ vẽ sơ đồ tuần tự UML ra SVG (không cần PlantUML).

Cách dùng: tạo Seq(title, participants), gọi msg/ret/self_msg/note/frag_begin/frag_else/frag_end, rồi save(path).
Render PNG: rsvg-convert -z 2 file.svg -o file.png
"""
from html import escape

F = "Helvetica, Arial, sans-serif"
COLORS = {  # màu đầu đối tượng theo loại
    "actor": ("#ffffff", "#333333"),
    "fe": ("#dae8fc", "#6c8ebf"),
    "be": ("#e1d5e7", "#9673a6"),
    "ai": ("#ffe6cc", "#d79b00"),
    "k8s": ("#d5e8d4", "#82b366"),
    "ext": ("#f5f5f5", "#666666"),
    "db": ("#fff2cc", "#d6b656"),
}


def _w(s, size):  # ước lượng bề rộng chữ
    return len(s) * size * 0.55


class Seq:
    def __init__(self, title, participants, col_w=170, top=70, fs=12, hs=12.5, step=34, lead=100, tail=60):
        """participants: list (id, nhãn, loại); nhãn có thể chứa \\n."""
        self.title = title
        self.fs, self.hs = fs, hs  # cỡ chữ thông điệp, cỡ chữ đầu cột
        self.parts = participants
        self.col_w = col_w
        self.x = {p[0]: 90 + i * col_w for i, p in enumerate(participants)}
        self.top = top
        self.y = top + lead
        self.step, self.tail = step, tail  # khoảng cách giữa hai thông điệp, lề dưới
        self.items = []
        self.frags = []
        self.n = 0
        self.act = {}  # id -> list[(y0, y1)]
        self.open_act = {}

    # ---------- thông điệp ----------
    def _num(self, label):
        self.n += 1
        return f"{self.n}. {label}"

    def msg(self, a, b, label, number=True, async_=False, step=None):
        label = self._num(label) if number else label
        self.items.append(("msg", a, b, label, self.y, async_))
        self.y += step or self.step

    def ret(self, a, b, label, number=True, step=None):
        label = self._num(label) if number else label
        self.items.append(("ret", a, b, label, self.y))
        self.y += step or self.step

    def self_msg(self, a, label, number=True):
        label = self._num(label) if number else label
        self.items.append(("self", a, label, self.y))
        self.y += self.step + 12

    def note(self, a, b, text, color="#fffde7"):
        lines = text.split("\n")
        h = 12 + (self.fs + 4) * len(lines)
        self.items.append(("note", a, b, lines, self.y - 8, h, color))
        self.y += h + 14

    def activate(self, a):
        self.open_act[a] = self.y - 24

    def deactivate(self, a):
        y0 = self.open_act.pop(a)
        self.act.setdefault(a, []).append((y0, self.y - 22))

    # ---------- khối alt / loop / opt ----------
    def frag_begin(self, kind, cond, a, b):
        self.frags.append({"kind": kind, "cond": cond, "a": a, "b": b, "y0": self.y - 6, "else": []})
        self.y += 26 + self.fs

    def frag_else(self, cond):
        self.frags[-1]["else"].append((self.y - 6, cond))
        self.y += 22 + self.fs

    def frag_end(self):
        f = self.frags.pop()
        f["y1"] = self.y - 10
        depth = len(self.frags)
        self.items.append(("frag", f, depth))
        self.y += 14

    # ---------- xuất ----------
    def save(self, path):
        W = 90 + (len(self.parts) - 1) * self.col_w + 90
        H = self.y + self.tail
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             '<defs><marker id="ar" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto">'
             '<path d="M0,1 L9,5 L0,9 Z" fill="#222"/></marker>'
             '<marker id="op" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto">'
             '<path d="M0,1 L9,5 L0,9" fill="none" stroke="#222" stroke-width="1.2"/></marker></defs>',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
             f'<text x="{W/2}" y="34" font-family="{F}" font-size="19" font-weight="bold" text-anchor="middle">{escape(self.title)}</text>']

        def text(x, y, s, size=12.5, anchor="middle", bold=False, color="#111", italic=False):
            st = (' font-weight="bold"' if bold else "") + (' font-style="italic"' if italic else "")
            o.append(f'<text x="{x}" y="{y}" font-family="{F}" font-size="{size}" fill="{color}" '
                     f'text-anchor="{anchor}"{st} stroke="#ffffff" stroke-width="4" stroke-linejoin="round" paint-order="stroke">{escape(s)}</text>')

        # lifeline + head
        for pid, label, kind in self.parts:
            x = self.x[pid]
            o.append(f'<line x1="{x}" y1="{self.top+46}" x2="{x}" y2="{H-self.tail/2}" stroke="#888" stroke-dasharray="5,4"/>')
            fill, stroke = COLORS[kind]
            lines = label.split("\n")
            if kind == "actor":
                cy = self.top - 6
                o.append(f'<circle cx="{x}" cy="{cy}" r="8" fill="#fff" stroke="#333" stroke-width="1.4"/>'
                         f'<line x1="{x}" y1="{cy+8}" x2="{x}" y2="{cy+26}" stroke="#333" stroke-width="1.4"/>'
                         f'<line x1="{x-11}" y1="{cy+14}" x2="{x+11}" y2="{cy+14}" stroke="#333" stroke-width="1.4"/>'
                         f'<line x1="{x}" y1="{cy+26}" x2="{x-9}" y2="{cy+38}" stroke="#333" stroke-width="1.4"/>'
                         f'<line x1="{x}" y1="{cy+26}" x2="{x+9}" y2="{cy+38}" stroke="#333" stroke-width="1.4"/>')
                text(x, self.top + 46, lines[0], self.hs, bold=True)
                continue
            bw = max(110, max(_w(s, self.hs) for s in lines) + 14)
            bh = 20 + 15 * len(lines)
            o.append(f'<rect x="{x-bw/2}" y="{self.top}" width="{bw}" height="{bh}" rx="4" fill="{fill}" '
                     f'stroke="{stroke}" stroke-width="1.4"/>')
            for i, s in enumerate(lines):
                text(x, self.top + 20 + i * 15, s, self.hs, bold=(i == 0))

        # activation
        for pid, spans in self.act.items():
            for y0, y1 in spans:
                o.append(f'<rect x="{self.x[pid]-5}" y="{y0}" width="10" height="{y1-y0}" fill="#f3f3f3" stroke="#555"/>')

        # fragments (nhãn điều kiện vẽ đè lên thanh kích hoạt)
        for it in self.items:
            if it[0] != "frag":
                continue
            f, depth = it[1], it[2]
            x0 = min(self.x[f["a"]], self.x[f["b"]]) - 70 + depth * 8
            x1 = max(self.x[f["a"]], self.x[f["b"]]) + 70 - depth * 8
            o.append(f'<rect x="{x0}" y="{f["y0"]}" width="{x1-x0}" height="{f["y1"]-f["y0"]}" '
                     f'fill="none" stroke="#555" stroke-width="1"/>')
            lw = _w(f["kind"], self.fs) + 16
            o.append(f'<path d="M{x0},{f["y0"]} h{lw} v{self.fs} l-8,8 h{-(lw-8)} Z" fill="#eeeeee" stroke="#555"/>')
            text(x0 + 6, f["y0"] + self.fs + 2, f["kind"], self.fs, "start", True)
            text(x0 + lw + 8, f["y0"] + self.fs + 2, f"[{f['cond']}]", self.fs, "start", italic=True, color="#333")
            for ye, cond in f["else"]:
                o.append(f'<line x1="{x0}" y1="{ye}" x2="{x1}" y2="{ye}" stroke="#555" stroke-dasharray="6,4"/>')
                text(x0 + 8, ye + self.fs + 3, f"[{cond}]", self.fs, "start", italic=True, color="#333")

        for it in self.items:
            k = it[0]
            if k in ("msg", "ret"):
                a, b, label, y = it[1], it[2], it[3], it[4]
                x1, x2 = self.x[a], self.x[b]
                d = 1 if x2 > x1 else -1
                x1 += 5 * d
                x2 -= 5 * d
                dash = ' stroke-dasharray="6,4"' if k == "ret" else ""
                mk = "op" if (k == "ret" or (k == "msg" and it[5])) else "ar"
                o.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="#222" stroke-width="1.2"{dash} marker-end="url(#{mk})"/>')
                text(max((x1 + x2) / 2, _w(label, self.fs) * 0.45 + 8), y - 6, label, self.fs)
            elif k == "self":
                a, label, y = it[1], it[2], it[3]
                x = self.x[a] + 5
                o.append(f'<polyline points="{x},{y-6} {x+34},{y-6} {x+34},{y+14} {x+2},{y+14}" fill="none" '
                         f'stroke="#222" stroke-width="1.2" marker-end="url(#ar)"/>')
                text(x + 40, y + 8, label, self.fs, "start")
            elif k == "note":
                a, b, lines, y, h, color = it[1:]
                xa, xb = sorted((self.x[a], self.x[b]))
                x0 = xa - 60
                w = xb - xa + 120
                w = max(w, max(_w(s, self.fs) for s in lines) + 16)
                o.append(f'<path d="M{x0},{y} h{w-10} l10,10 v{h-10} h{-w} Z" fill="{color}" stroke="#b8a64b"/>')
                for i, s in enumerate(lines):
                    text(x0 + 10, y + self.fs + 5 + i * (self.fs + 4), s, self.fs, "start", color="#333")
        o.append("</svg>")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(o))
