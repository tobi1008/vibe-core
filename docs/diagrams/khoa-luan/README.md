# Sơ đồ cho khóa luận Vibe Hosting

Đề tài: *Xây dựng nền tảng triển khai tự động ứng dụng vibe coding trên Kubernetes tích hợp AI Agent*. AI Agent của hệ thống là **Hermes Agent** (Butler, Verifier, Monitor, với Hermes LLM làm bộ não), nên các sơ đồ đặt Hermes ở trung tâm.

Các sơ đồ sinh từ mã nguồn (vibe-core và vibehosting-FE), cùng bố cục với mục 2.2 "Kiến trúc tổng thể" và 2.3 "Hệ thống theo mô hình UML" của tiểu luận. Mỗi hình có file PNG (chèn vào Word, độ phân giải x2) và SVG (phóng to không vỡ).

| File | Tên hình gợi ý | Vị trí trong khóa luận |
|---|---|---|
| `01-kien-truc-tong-the.png` | Kiến trúc tổng thể (Hermes Agent ở trung tâm) | 3.1 Kiến trúc tổng thể |
| `02-bieu-do-use-case.png` | Biểu đồ use case tổng quát của Vibe Hosting | 2.3 Biểu đồ use case |
| `03-so-do-thanh-phan.png` | Sơ đồ thành phần (UML component diagram), tầng Hermes Agent | 3.2 Thiết kế thành phần |
| `04-so-do-trien-khai.png` | Sơ đồ triển khai (UML deployment diagram) | 3.6 Thiết kế triển khai |
| `05-so-do-lop.png` | Sơ đồ lớp (UML class diagram) | 3.3 Thiết kế dữ liệu |
| `seq-01-trien-khai-repo.png` | Sơ đồ tuần tự UML: triển khai ứng dụng từ repo GitHub | 3.5.1 Luồng triển khai repo đơn |
| `seq-02-cicd-push.png` | Sơ đồ tuần tự UML: CI/CD khi push code | 3.5.3 Luồng CI/CD |
| `seq-03-ai-debug.png` | Sơ đồ tuần tự UML: AI Debug chẩn đoán và sửa lỗi có duyệt | 3.5.4 Luồng AI Debug |
| `seq-04-hermes-butler.png` | Sơ đồ tuần tự UML: Hermes Agent (Butler) qua Telegram | 3.5 (luồng bổ sung) |

Sơ đồ hoạt động của pipeline (AI tự sửa lỗi build, Hermes Verifier) đã có sẵn ở `../autonomous-build-pipeline.drawio`.

## Sinh lại

Cần `graphviz` (lệnh `dot`) và `librsvg` (lệnh `rsvg-convert`), cài bằng Homebrew.

```bash
cd docs/diagrams/khoa-luan
python3 ../system-overview.py && rsvg-convert -z 2 ../system-overview.svg -o 01-kien-truc-tong-the.png && cp ../system-overview.svg 01-kien-truc-tong-the.svg
python3 kien-truc.py && python3 sequences.py && python3 uml-graphviz.py
for f in 0[2-4]*.svg seq-*.svg; do rsvg-convert -z 2 "$f" -o "${f%.svg}.png"; done
```

- `boxlib.py`: vẽ khối theo phong cách draw.io (khung nhóm màu xanh dương / tím / cam / xanh lá).
- `seqlib.py`: vẽ sơ đồ tuần tự UML (lifeline, activation, khối loop / alt / opt).
- `../system-overview.py`: hình 01. `kien-truc.py`: hình 02–04. `sequences.py`: 4 sơ đồ tuần tự. `uml-graphviz.py`: sơ đồ lớp (Graphviz).
- `pipeline.py`: Hình 11, sơ đồ hoạt động pipeline triển khai (`06-pipeline-trien-khai.png`), khổ dọc.
- `kl/`: bản chèn vào khóa luận (bỏ dòng tiêu đề trong ảnh vì khóa luận đã có chú thích) cho Hình 8, 10, 12, 14.
- `sequences_kl.py`: Hình 4.3 và 4.5 trong khóa luận (`kl/seq-01`, `kl/seq-02`), rút gọn cột và phóng chữ cho bản in A4.
