"""Sinh sơ đồ tổng quan hệ thống Vibe Hosting (SVG). Render PNG: rsvg-convert -z 2 system-overview.svg -o system-overview.png"""
import os
W, H = 1600, 790
F = "Helvetica, Arial, sans-serif"
out = []
def rect(x, y, w, h, fill, stroke, rx=10, sw=1.5, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
def text(x, y, s, size=15, bold=False, color="#111", anchor="middle", italic=False):
    st = (' font-weight="bold"' if bold else "") + (' font-style="italic"' if italic else "")
    out.append(f'<text x="{x}" y="{y}" font-family="{F}" font-size="{size}" fill="{color}" text-anchor="{anchor}"{st}>{s}</text>')
def ellipse(cx, cy, rx, ry, fill, stroke, label, size=16):
    out.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')
    text(cx, cy + 6, label, size, True)
def line(pts, color="#333333", dash=None, start=False, end=True, sw=1.4):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " ".join(f"{x},{y}" for x, y in pts)
    m = (' marker-end="url(#a%s)"' % color[1:] if end else "") + (' marker-start="url(#s%s)"' % color[1:] if start else "")
    out.append(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="{sw}"{d}{m}/>')
def box(x, y, w, h, lines, stroke):
    rect(x, y, w, h, "#ffffff", stroke, 7)
    n = len(lines); y0 = y + h / 2 - (n - 1) * 9 + 5
    for i, (s, size, bold) in enumerate(lines):
        text(x + w / 2, y0 + i * 19, s, size, bold)
def lane(x, w, title, sub, head, body, stroke, items, sw=1.5, bh=44, step=58):
    y, h = 140, 410
    rect(x, y, w, h, body, stroke, 12, sw)
    out.append(f'<path d="M{x},{y+40} L{x},{y+12} Q{x},{y} {x+12},{y} L{x+w-12},{y} Q{x+w},{y} {x+w},{y+12} L{x+w},{y+40} Z" fill="{head}" stroke="{stroke}" stroke-width="{sw}"/>')
    text(x + w / 2, y + 26, title, 18, True)
    text(x + w / 2, y + 62, sub, 12.5, color="#555", italic=True)
    for i, it in enumerate(items):
        lines = [(it, 15, False)] if isinstance(it, str) else it
        box(x + 16, y + 78 + i * step, w - 32, bh, lines, stroke)

COLORS = ["#333333", "#b85450", "#666666", "#3b6fb6", "#d79b00"]
defs = "".join(f'<marker id="a{c[1:]}" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto"><path d="M0,1 L9,5 L0,9 Z" fill="{c}"/></marker>'
               f'<marker id="s{c[1:]}" markerWidth="10" markerHeight="10" refX="1" refY="5" orient="auto"><path d="M10,1 L1,5 L10,9 Z" fill="{c}"/></marker>' for c in COLORS)

# Lanes
lane(170, 270, "Giao diện Vibe Hosting", "Next.js · Vercel", "#dae8fc", "#f4f8fe", "#6c8ebf",
     ["Đăng nhập · GitHub", "Tạo dự án (6 kiểu)", "Log · phiên bản · rollback", "Sửa code · AI Debug", "Quản trị người dùng"])
lane(540, 280, "Vibe Core API", "FastAPI · máy chủ quản lý", "#e1d5e7", "#f9f5fb", "#9673a6",
     ["Luồng triển khai", "AI sinh cấu hình", "Build · push image", "CI/CD qua webhook", "Bảo mật · phân quyền"])
lane(920, 290, "Hermes Agent", "tác tử AI vận hành hệ thống", "#ffe6cc", "#fffaf1", "#d79b00",
     [[("Butler", 15, True), ("chat, debug, xử lý lỗi", 13, False)],
      [("Verifier", 15, True), ("kiểm tra sau triển khai", 13, False)],
      [("Monitor", 15, True), ("giám sát · cảnh báo · báo cáo", 13, False)]], sw=2.6, bh=58, step=76)
text(1065, 455, "Thay đổi hệ thống", 13, color="#b85450", italic=True)
text(1065, 474, "chỉ chạy khi người dùng bấm Duyệt", 13, color="#b85450", italic=True)
lane(1310, 250, "Cụm K3s", "máy chủ chạy ứng dụng", "#d5e8d4", "#f5faf4", "#82b366",
     ["Ứng dụng (Pod)", "Cơ sở dữ liệu", "Ingress · HTTPS", "Cô lập · giới hạn gói"])

# External
ellipse(305, 62, 95, 30, "#f5f5f5", "#666", "Người dùng")
ellipse(680, 62, 85, 30, "#f5f5f5", "#666", "GitHub")
ellipse(1065, 62, 90, 30, "#e8f1fd", "#3b6fb6", "Telegram")
ellipse(1065, 735, 95, 30, "#f5f5f5", "#666", "Docker Hub")
rect(975, 585, 180, 62, "#eeeeee", "#777", 8, 1.5, "6,4")
text(1065, 611, "Hermes LLM", 16, True)
text(1065, 632, "bộ não · đổi được model", 12.5, color="#444")

# Arrows
line([(305, 92), (305, 138)]); text(315, 120, "web", 12.5, anchor="start", color="#555")
line([(305, 32), (305, 26), (1065, 26), (1065, 30)], "#3b6fb6"); text(870, 19, "chat qua Telegram", 12.5, color="#3b6fb6")
line([(680, 92), (680, 138)]); text(690, 120, "push → webhook", 12.5, anchor="start", color="#555")
line([(1065, 138), (1065, 94)], "#3b6fb6", start=True); text(1075, 120, "chat · cảnh báo", 12.5, anchor="start", color="#3b6fb6")
line([(440, 345), (538, 345)]); text(489, 332, "REST", 12.5, color="#555"); text(489, 366, "API key", 12.5, color="#555")
line([(820, 323), (918, 323)]); text(869, 310, "sau mỗi", 12.5, color="#555"); text(869, 344, "lần deploy", 12.5, color="#555")
line([(1210, 265), (1308, 265)], "#b85450"); text(1259, 252, "restart · rollback", 12, color="#b85450")
line([(1308, 335), (1210, 335)]); text(1259, 356, "trạng thái · log", 12, color="#555")
line([(1065, 552), (1065, 583)], "#666666", dash="5,4", start=True); text(1075, 572, "hỏi ⇄ trả lời", 12, anchor="start", color="#666")
line([(680, 552), (680, 735), (968, 735)]); text(820, 724, "build · push image", 12.5, color="#555")
line([(1162, 735), (1435, 735), (1435, 552)]); text(1300, 724, "kéo image · chạy", 12.5, color="#555")

svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="1430" height="{H}" viewBox="150 0 1430 {H}"><defs>{defs}</defs><rect x="150" width="1430" height="{H}" fill="#ffffff"/>' + "".join(out) + "</svg>"
here = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(here, "system-overview.svg"), "w").write(svg)
