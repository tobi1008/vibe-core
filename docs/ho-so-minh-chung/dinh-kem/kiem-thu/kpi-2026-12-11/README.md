# Đo lại K1–K6 trên hệ thống thật ngày 11/12/2026

Môi trường: cụm K3s một nút đang chạy vibe.quyenlt.com, backend vibe-core ở commit 731343c. Mọi lượt triển khai dùng engine Gemini 4 Hydrogen và gói Nhỏ 250m · 256 MiB.

Thư mục `raw/` gồm:
- `<app>.build.log`: log pipeline do backend ghi.
- `<app>-MMDD-HHMMSS.tslog`: cùng log đó, mỗi dòng có thêm mốc giờ máy chủ lúc được ghi. Dùng để tính thời gian.
- `k6-<app>.json`: kết quả gọi `POST /api/ai-debug/analyze`. `k6-times.txt` ghi giờ bắt đầu và kết thúc của từng lượt.

`known_causes.md` liệt kê nguyên nhân gốc của các lỗi cài sẵn, được viết trước khi chạy AI Debug.

## Dự án mẫu

| Dự án | Kiểu | Nguồn | Số lần thử | Thời gian pipeline | Kết quả |
|---|---|---|---|---|---|
| sample-web | Repo đơn React/Vite | tobi1008/vibe-sample-fe | 1 | 17:12:21 → 17:13:39, 1 phút 18 giây | HTTPS 200 |
| sample-api | Repo Express + MySQL | tobi1008/vibe-sample-be | 1 | 17:12:49 → 17:14:23, 1 phút 34 giây | DONE. Backend khởi động lại 4 lần trong lúc MySQL khởi tạo lần đầu, HTTPS 200 và `db:true` lúc 17:16:55 |
| sample-notes | Fullstack FE + BE + MySQL | vibe-sample-fe, vibe-sample-be | 2 | Lần 1: 16:35:50 → 16:46:35, ERROR. Lần 2: 16:49:56 → 16:54:21, 4 phút 25 giây | Lần 1 lỗi do mysql2 không xác thực được với caching_sha2_password, đã sửa ở commit 731343c. Lần 2 HTTPS 200, `db:true` |
| wp-demo | CMS WordPress + MySQL | WordPress/WordPress | 1 | 16:24:16 → 16:28:27, 4 phút 11 giây | HTTPS 200, trang cài đặt WordPress. MySQL 128 MiB, 0 lần khởi động lại |
| bug-module | Tệp nén Node.js thiếu dependency | bug-module.zip | 1 | 16:38:11 → 16:42:21, 4 phút 10 giây | AI bổ sung dotenv, HTTPS 200 |

## Kết quả KPI

| KPI | Cách tính | Số đo | Mục tiêu | Đạt |
|---|---|---|---|---|
| K1 | Lượt triển khai dự án mẫu kết thúc DONE / tổng số lượt. Không tính 10 dự án cài lỗi có chủ đích | 5/6, 83,3%. Gồm wp-demo, sample-notes lần 2, sample-notes CI/CD, sample-web, sample-api. Lượt lỗi là sample-notes lần 1 | ≥ 80% | Đạt |
| K2 | Bấm Deploy repo Node nhỏ tới khi pipeline xác nhận HTTPS hoạt động | sample-web: bấm 17:12:16, DONE 17:13:39, 1 phút 23 giây | ≤ 10 phút | Đạt |
| K3 | Phiên có lỗi build mà lần thử 2–3 build thành công / số phiên có lỗi build | 1/2, 50%. bug-build-ver thành công ở lần thử 2. bug-build-ts lỗi kiểu TypeScript, thất bại cả 3 lần | ≥ 50% | Đạt, mẫu nhỏ |
| K4 | git push tới khi Pod bản mới Ready | Push vibe-sample-fe 16:59:25, webhook tới 16:59:27 HTTP 200, Pod mới Ready 17:01:08, 1 phút 43 giây | ≤ 5 phút | Đạt |
| K5 | Bấm xác nhận Rollback tới khi Pod Ready | sample-notes-fe về phiên bản #2: bấm 17:10:39, Pod Ready 17:10:43, khoảng 4 giây | ≤ 1 phút | Đạt |
| K6 | AI Debug chẩn đoán đúng nguyên nhân gốc / số lỗi runtime cài sẵn | 5/5, 100%. Gồm bug-syntax, bug-env, bug-oom, bug-redis, bug-config, mỗi lượt 10–19 giây | ≥ 70% | Đạt |

## Ghi chú

- Ba lỗi cài sẵn bug-module, bug-loopback và bug-entry được AI của pipeline sửa ngay trong lần triển khai, nên không còn lỗi runtime để đưa vào K6.
- Hermes Verifier đánh giá sai cho bug-oom, bug-redis, bug-config và sample-api. Lúc kiểm tra, Pod vừa Ready nên Hermes kết luận "Hoạt động ổn định", nhưng ít giây sau container mới crash. Với sample-api, app tự hồi phục sau khi MySQL khởi tạo xong. Lỗi này đã sửa ở commit 3b9952c: Hermes chỉ kết luận ổn định khi Pod chạy liên tục 45 giây. Lúc 17:47–17:52 cùng ngày, triển khai lại bug-oom, bug-redis, bug-config được ghi ERROR đúng, bug-module vẫn DONE.
- Khi đo K4, chỉ repo frontend của sample-notes có webhook. Lỗi này đã sửa ở vibehosting-FE commit 3228dc6, chưa push lúc đo.
- Các dự án test được giữ lại để demo.
