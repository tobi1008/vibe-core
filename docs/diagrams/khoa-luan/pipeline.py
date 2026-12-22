"""Sơ đồ hoạt động pipeline triển khai (Hình 11 của khóa luận), khổ dọc, ít chữ.

Cột trái: chuẩn bị mã nguồn → AI sinh cấu hình → build và triển khai (thử lại tối đa 3 lần).
Cột phải: Hermes Verifier. Ô tím là bước có gọi AI; trạng thái DONE/ERROR do K3s quyết định.

Chạy: python3 pipeline.py && rsvg-convert -z 2 -b white 06-pipeline-trien-khai.svg -o 06-pipeline-trien-khai.png
"""
import os
from boxlib import Canvas, PAL

HERE = os.path.dirname(os.path.abspath(__file__))
RED, GREEN = "#b85450", "#82b366"
AI_FILL = PAL["purple"][0]

c = Canvas(1000, 960)


def step(cx, y, text, w=250, h=46, ai=False):
    if ai:
        c.box(cx - w / 2, y, w, h, [text], pal="purple", fill=AI_FILL, size=15, first_bold=True)
    else:
        c.box(cx - w / 2, y, w, h, [text], pal="gray", size=15)
    return y + h


def diamond(cx, cy, w, h, lines, size=14):
    stroke = PAL["yellow"][1]
    c.raw(f'<polygon points="{cx},{cy-h/2} {cx+w/2},{cy} {cx},{cy+h/2} {cx-w/2},{cy}" '
          f'fill="{PAL["yellow"][0]}" stroke="{stroke}" stroke-width="1.5"/>')
    c.lines(cx, cy, lines, size)


def grp(x, y, w, h, title, pal, **kw):
    c.group(x, y, w, h, "", pal, **kw)
    c.text(x + 16, y + 26, title, 17, True, anchor="start")


def down(cx, y1, y2, **kw):
    c.arrow([(cx, y1), (cx, y2)], **kw)


L, R = 290, 750  # tâm cột trái, cột phải

# --- Bắt đầu ---
c.raw(f'<circle cx="{L}" cy="22" r="11" fill="#333"/>')
c.text(L + 22, 27, "Người dùng bấm Triển khai", 14, anchor="start", color="#444")

# --- Cột trái ---
grp(20, 55, 460, 235, "Chuẩn bị mã nguồn", "blue")
grp(20, 310, 460, 170, "Sinh cấu hình bằng AI", "gray")
grp(20, 500, 460, 340, "Build và triển khai", "green")
down(L, 33, 110)
step(L, 110, "Clone repo")
down(L, 156, 172)
step(L, 172, "Sửa localhost → 0.0.0.0")
down(L, 218, 234)
step(L, 234, "Quét cấu trúc mã nguồn")
down(L, 280, 365)
step(L, 365, "AI sinh nixpacks.toml + manifest", w=300, ai=True)
down(L, 411, 427)
step(L, 427, "Ghi đè image, gói tài nguyên, readinessProbe", w=330)
down(L, 473, 555)
step(L, 555, "Build image (Nixpacks)")
down(L, 601, 610)
diamond(L, 650, 150, 80, ["Build OK?"])
down(L, 690, 715, label="Có", lpos=(L + 18, 707))
step(L, 715, "Push lên Docker Hub")
down(L, 761, 777)
step(L, 777, "kubectl apply")

# Thử lại: tối đa 3 lần, kèm log lỗi
diamond(85, 650, 120, 80, ["Còn lượt?", "(tối đa 3)"], size=13)
c.arrow([(L - 75, 650), (145, 650)], label="Không", color=RED, lpos=(180, 642))
c.arrow([(85, 610), (85, 578), (30, 578), (30, 388), (L - 150, 388)], color=RED)
c.text(98, 594, "Có, gửi", 13, color=RED, anchor="start", halo=True)
c.text(98, 609, "log lỗi", 13, color=RED, anchor="start", halo=True)

# --- Cột phải: Hermes Verifier ---
grp(520, 55, 460, 715, "Hermes Verifier", "orange", sw=2.4)
step(R, 110, "Chờ rollout (tối đa 10 phút)", w=280)
down(R, 156, 186)
step(R, 186, "Theo dõi Pod ổn định 45 giây", w=280)
down(R, 232, 262)
step(R, 262, "Thu thập trạng thái Pod, log", w=280)
down(R, 308, 340)
diamond(R, 380, 170, 80, ["Pod Ready?"])
OK, BAD = 652, 862  # tâm hai nhánh
c.arrow([(R - 85, 380), (OK, 380), (OK, 540)], label="Có", color=GREEN, lpos=(OK + 14, 372))
c.arrow([(R + 85, 380), (BAD, 380), (BAD, 460)], label="Không", color=RED, lpos=(BAD + 26, 372))
step(BAD, 460, "Phân loại lỗi theo luật", w=205)
down(BAD, 506, 540)
step(OK, 540, "Hermes LLM tóm tắt", w=185, ai=True)
step(BAD, 540, "Hermes LLM giải thích lỗi", w=205, ai=True)
down(OK, 586, 654)
down(BAD, 586, 654)
c.ellipse(OK, 690, 75, 36, ["DONE"], pal="green", size=17)
c.ellipse(BAD, 690, 75, 36, ["ERROR"], pal="red", size=17)

# kubectl apply → Verifier
c.arrow([(L + 125, 800), (500, 800), (500, 133), (R - 140, 133)])
# Hết lượt thử: bỏ qua chờ rollout, vào thẳng bước thu thập với trạng thái lỗi
c.arrow([(85, 690), (85, 905), (535, 905), (535, 285), (R - 140, 285)], color=RED, dash="6,4")
c.text(85, 712, "Không", 13, color=RED, halo=True)

# Chú thích
c.raw(f'<rect x="600" y="800" width="26" height="18" rx="3" fill="{AI_FILL}" stroke="{PAL["purple"][1]}" stroke-width="1.5"/>')
c.text(638, 814, "Bước có gọi AI", 14, anchor="start", color="#444")
c.text(600, 846, "DONE / ERROR do K3s quyết định,", 14, anchor="start", color="#444")
c.text(600, 866, "AI chỉ giải thích nguyên nhân.", 14, anchor="start", color="#444")

c.save(os.path.join(HERE, "06-pipeline-trien-khai.svg"))
