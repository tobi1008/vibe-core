# Hồ sơ kiểm thử bổ sung ngày 11/12/2026

Các ca kiểm thử còn bôi vàng trong khóa luận: TC08, TC11, TC12, TC14, TC15, lỗi D1, tên model engine AGY và trạng thái mật khẩu admin/secret dự phòng.

**Môi trường chung**
- Hệ thống thật: vibe.quyenlt.com, cụm K3s một nút.
- Mã đã sửa: Vibe Core `e0b22ab` và vibehosting-FE `510cd85`, push lúc khoảng 19:14.
- Lần chạy đầu dùng mã cũ: Vibe Core `daaec47`.
- Chỉ dùng dự án kiểm thử riêng: `bug-module`, `bug-env`, `sample-notes`, `tc11-sql`, `tc11-sql-v2`, `tc11-sql-loi`, `tc08-zip`, `tc08-7z`, cùng hai repo công khai `vibe-sample-fe` và `vibe-sample-be`.
- Không dùng dự án thật nào của người dùng.
- Log đính kèm đã che mật khẩu, token, khóa API và địa chỉ IP máy chủ. Tên tài khoản Docker được thay bằng `<docker-user>`.

**Tóm tắt**

| Mục | Lần đầu (mã cũ) | Sau khi sửa | Bản sửa |
|---|---|---|---|
| TC08 tệp nén chứa đường dẫn độc | Không đạt | Đạt | `a6e1e70` |
| TC11 nạp tệp .sql | Không đạt | Đạt | `8e4f702` |
| TC12 push mã khi đang có tải | Không đạt | Đạt | `e0b22ab` |
| TC14 AI Debug chạy lệnh trong Pod | Không đạt (2 lỗi) | Đạt | `19874b4`, `10b146e` |
| TC15 người dùng thường gọi API đăng nhập thay | Đạt | Đạt | FE `510cd85` (đổi mã lỗi) |
| D1 kiểm tra định dạng app_domain | Lỗi còn tồn tại | Đạt | `ae988fb` |
| Tên model engine AGY | Sai tên | Đúng tên | `07b4c12`, FE `fba11ef` |
| Mật khẩu admin và secret dự phòng | Chưa xác minh được | Chưa xác minh được | Không đổi |

---

## TC08: Tệp nén chứa đường dẫn độc

**Đầu vào:** 13 tệp nén do [scripts/tc08_build.py](scripts/tc08_build.py) tạo:

| Định dạng | Các dạng tấn công |
|---|---|
| zip | `../`, `a/b/../../../`, đường dẫn tuyệt đối, symlink |
| tar.gz | `../`, đường dẫn tuyệt đối, symlink tuyệt đối, symlink tương đối trỏ ra ngoài |
| 7z | `../`, đường dẫn tuyệt đối, symlink thư mục, symlink `app.js` trỏ tới tệp ngoài |

Thêm một tệp zip sạch làm đối chứng. Không thử rar vì không có công cụ tạo tệp rar. Bước kiểm tra symlink sau khi giải nén áp dụng cho mọi định dạng.

**Các bước:**
- Gọi đúng hàm `extract_archive` của Vibe Core trên máy chủ, script [scripts/tc08_run.py](scripts/tc08_run.py).
- Sau mỗi tệp, liệt kê các tệp mới xuất hiện ngoài thư mục giải nén.
- Với symlink `app.js`, chạy tiếp bước vá địa chỉ lắng nghe của pipeline ([scripts/tc08_heal.py](scripts/tc08_heal.py)), rồi xem tệp ngoài thư mục có bị sửa không.
- Sau khi sửa, tải thêm hai tệp độc qua API `POST /api/deploy-archive` thật.

**Mong đợi:** không có tệp nào được ghi hay sửa ngoài thư mục dự án.

**Lần đầu, 18:56–18:57, mã `daaec47`:** Không đạt.
- zip và tar có `../` hoặc đường dẫn tuyệt đối: từ chối toàn bộ tệp nén, không giải nén tệp nào.
- Symlink trong zip: Python ghi symlink thành tệp thường, sau đó lỗi `NotADirectoryError`, không có gì ra ngoài.
- Symlink trong tar: bộ lọc `data` của Python từ chối.
- 7z có `../` hoặc đường dẫn tuyệt đối: 7z tự bỏ phần đường dẫn độc, các tệp nằm trong thư mục dự án.
- 7z có symlink: giải nén ra symlink thật, ví dụ `lnk -> /tmp`.
- **Lỗi:** tệp 7z chứa `app.js -> /tmp/tc08v/config.js` được giải nén. Bước vá địa chỉ lắng nghe sau đó đã sửa tệp `/tmp/tc08v/config.js` nằm ngoài thư mục dự án, đổi `127.0.0.1` thành `0.0.0.0`.
- Bằng chứng: [raw/tc08_lan1_truoc_khi_sua.json](raw/tc08_lan1_truoc_khi_sua.json), [raw/tc08_symlink_truoc_khi_sua.json](raw/tc08_symlink_truoc_khi_sua.json).

**Bản sửa `a6e1e70`:**
- Sau khi giải nén, nếu có symlink trỏ ra ngoài thư mục dự án thì xóa toàn bộ bản giải nén và từ chối tệp.
- Bước vá địa chỉ lắng nghe bỏ qua symlink.
- 12 test tự động trong `tests/test_archive_extract.py`.

**Sau khi sửa, 19:16, mã `e0b22ab` trên máy chủ thật:** Đạt.
- Hai tệp 7z có symlink bị từ chối với thông báo "Phát hiện liên kết tượng trưng trỏ ra ngoài thư mục dự án trong file nén". Bản giải nén bị xóa.
- Tệp ngoài thư mục không bị sửa: `victim_modified: false`.
- Các tệp nén khác cho kết quả như lần đầu. Không tệp nào xuất hiện ngoài thư mục giải nén.
- Bằng chứng: [raw/tc08_lan3_sau_khi_sua_production.json](raw/tc08_lan3_sau_khi_sua_production.json), [raw/tc08_symlink_sau_khi_sua_production.json](raw/tc08_symlink_sau_khi_sua_production.json).

**Đầu–cuối qua API:**
- `POST /api/deploy-archive` nhận tệp và trả HTTP 200, vì xử lý chạy nền.
- Pipeline dừng ở bước giải nén, log ghi `❌ [ERROR]` kèm tên tệp độc, dự án có trạng thái lỗi.
- Không có tệp nào bị ghi ra ngoài.
- Bằng chứng: [raw/tc08_dau_cuoi_production.txt](raw/tc08_dau_cuoi_production.txt).

**Kết luận:**
- zip và tar: hệ thống **từ chối toàn bộ tệp nén** khi có một mục độc.
- 7z: đường dẫn `../` và đường dẫn tuyệt đối bị **bỏ phần độc** và giữ tệp trong thư mục. Symlink trỏ ra ngoài bị **từ chối toàn bộ** sau khi sửa.

---

## TC11: Nạp tệp .sql vào cơ sở dữ liệu

**Đầu vào:**
- Repo `vibe-sample-be` (Express + MySQL), gói Nhỏ (250m CPU, 256 MiB), MySQL 8, deploy qua giao diện, chọn "Restore Backup .sql".
- [raw/tc11_notes.sql](raw/tc11_notes.sql): tệp hợp lệ, 2 bảng `notes` (3 dòng) và `tc11_products` (2 dòng).
- [raw/tc11_loi.sql](raw/tc11_loi.sql): tệp lỗi có chủ đích. Dòng 5 sai cú pháp, dòng 7 ghi vào bảng không tồn tại.

**Mong đợi:**
- Tệp hợp lệ: bảng và dữ liệu xuất hiện đúng, ứng dụng đọc được qua HTTPS.
- Tệp lỗi: hệ thống báo rõ câu lệnh lỗi và cho biết trạng thái DB, không lộ mật khẩu.

**Lần đầu, dự án `tc11-sql`, 18:59:58, mã `daaec47`:** Không đạt.
- MySQL 8 ở gói Nhỏ khởi tạo từ 19:00:17 tới 19:02:32, mất khoảng 2 phút 15 giây.
- Pipeline chỉ chờ 75 giây rồi vẫn nạp tệp, lúc 19:02:10. Lệnh nạp thất bại.
- Pipeline vẫn ghi `HOÀN TẤT TRIỂN KHAI`, dự án hiện Active.
- DB chỉ có bảng `notes` trống do ứng dụng tự tạo. `/api/notes` trả `[]`.
- Dòng lỗi trong log còn chứa mật khẩu DB của dự án kiểm thử. Dòng này đã được che trên máy chủ, và mật khẩu đó coi như đã lộ.
- Bằng chứng: [raw/tc11_lan1_truoc_khi_sua.txt](raw/tc11_lan1_truoc_khi_sua.txt).

**Bản sửa `8e4f702`:**
- Chờ DB nhận kết nối TCP tối đa 360 giây. Hết thời gian thì không nạp và báo rõ lý do.
- Mật khẩu truyền bằng biến môi trường, không nằm trên dòng lệnh. Bộ lọc log che thêm các dạng `-p'…'`, `MYSQL_PWD=`, `PGPASSWORD=`.
- Nạp với `--force` và ghi lại stderr: số câu lệnh lỗi, tối đa 6 dòng lỗi đầu tiên, số bảng sau khi nạp.
- Kiểm thử tự động trong `tests/test_db_builder.py` và `tests/test_security.py`.

**Sau khi sửa, tệp hợp lệ, dự án `tc11-sql-v2`, 19:18:41, mã `e0b22ab`, engine Gemini 4 Neon:** Đạt.
- Chờ MySQL 117 giây rồi nạp lúc 19:21:03. Log ghi "Nạp dữ liệu backup thành công. Database hiện có 2 bảng."
- DB có đủ 3 dòng `notes` và 2 dòng `tc11_products`.
- `GET https://tc11-sql-v2.vibe.quyenlt.com/api/notes` trả đúng 3 ghi chú, `/api/health` trả `db: true`.
- Không có mật khẩu trong log.
- Bằng chứng: [raw/tc11_lan2_sau_khi_sua_hop_le.txt](raw/tc11_lan2_sau_khi_sua_hop_le.txt).

**Sau khi sửa, tệp lỗi, dự án `tc11-sql-loi`, 19:23:29:** Đạt.
- Log báo: "File backup có 2 câu lệnh lỗi; các câu lệnh hợp lệ khác vẫn được nạp. Database hiện có 1 bảng."
- Kèm hai dòng lỗi gốc của MySQL: `ERROR 1064 … at line 5` và `ERROR 1146 … at line 7: Table … bang_khong_ton_tai doesn't exist`.
- Trạng thái DB sau đó: bảng `notes` có 2 dòng, là các câu hợp lệ trước và sau câu lỗi. Hai câu lỗi không để lại gì.
- Ứng dụng vẫn chạy và đọc được 2 dòng này.
- Pipeline không dừng: dự án vẫn được triển khai, kèm cảnh báo ⚠️ trong log.
- Không có mật khẩu trong log.
- Bằng chứng: [raw/tc11_lan2_sau_khi_sua_tep_loi.txt](raw/tc11_lan2_sau_khi_sua_tep_loi.txt).

---

## TC12: Push mã mới khi đang có tải

**Đầu vào:**
- Frontend của dự án kiểm thử `sample-notes`: 1 replica, RollingUpdate maxSurge 25%, maxUnavailable 25%.
- Tải HTTP: 5 yêu cầu/giây, 1 luồng, timeout 10 giây, gửi tới `https://sample-notes.vibe.quyenlt.com/` từ máy ngoài cụm ([scripts/tc12_load.py](scripts/tc12_load.py)). Tải dừng 60 giây sau khi thấy bản mới.
- Bộ theo dõi Pod chạy mỗi giây trên máy chủ ([scripts/tc12_watch.sh](scripts/tc12_watch.sh)).

**Các bước:** push một commit đổi tiêu đề trang lên `vibe-sample-fe`. Webhook kích hoạt CI/CD, hệ thống build image mới rồi rolling update.

**Mong đợi:** không có yêu cầu lỗi trong lúc chuyển Pod.

**Mốc đo:**

| | Lần 1 (mã cũ) | Lần 2 (bản sửa, Pod cũ chưa có preStop) | Lần 3 (bản sửa) |
|---|---|---|---|
| Push lên GitHub | 19:09:36 | 19:27:54 | 19:30:39 |
| Tạo Pod mới | 19:10:03 (+27 giây) | 19:28:20 (+26 giây) | 19:31:05 (+26 giây) |
| Pod mới Ready | 19:10:16 (+40 giây) | 19:28:36 (+42 giây) | 19:31:20 (+41 giây) |
| Yêu cầu đầu tiên nhận bản mới | 19:10:19,5 | 19:28:36,6 | 19:31:22,5 |
| Số yêu cầu | 530 | 526 | 519 |
| Lỗi | **12 (2,26%)**: 7 lỗi 502, 5 lỗi quá 10 giây | **6 (1,14%)**: 1 lỗi 502, 5 lỗi quá 10 giây | **0** |
| Khoảng gián đoạn | 19:10:17,0–19:10:19,3 (≈2,3 giây) | 19:28:36,4–19:28:38,5 (≈2 giây) | Không có |
| Độ trễ khi thành công, p50 / p95 / max | 47 / 61 / 206 ms | 49 / 84 / 167 ms | 45 / 51 / 160 ms |

**Lần 1, mã `daaec47`:** Không đạt.
- Deployment không có readinessProbe, nên Pod mới được coi là Ready ngay khi container vừa chạy và Pod cũ bị tắt ngay.
- Bằng chứng: [raw/tc12_lan1_tai_http.json](raw/tc12_lan1_tai_http.json), [raw/tc12_lan1_pod.log](raw/tc12_lan1_pod.log).

**Bản sửa `e0b22ab`:**
- Mọi Deployment web/backend được tự thêm readinessProbe TCP, theo cổng `targetPort` của Service, cùng preStop `sleep 5`.
- Deployment đang chạy từ trước được bổ sung hai cấu hình này ngay trong lần CI/CD đổi image.
- 7 test tự động trong `tests/test_rollout_safety.py`.

**Lần 2:**
- Pod mới chỉ Ready sau khi server nghe cổng. Sự kiện K3s ghi "Readiness probe failed: connection refused" trước đó.
- Log của Pod mới cho thấy nó trả lời được từ 19:28:36,787.
- Còn 6 yêu cầu lỗi, rơi vào **Pod cũ**: Pod này được tạo ở lần 1, chưa có preStop, nên bị tắt ngay trong khi Traefik vẫn gửi traffic tới nó khoảng 2 giây.
- Đây là lần chuyển tiếp duy nhất. Từ lần sau, Pod cũ cũng đã có preStop.
- Bằng chứng: [raw/tc12_lan2_tai_http.json](raw/tc12_lan2_tai_http.json), [raw/tc12_lan2_pod.log](raw/tc12_lan2_pod.log).

**Lần 3:** Đạt.
- Cả Pod cũ và Pod mới đều có readinessProbe và preStop. 519 yêu cầu, 0 lỗi, không gián đoạn truy cập.
- Bằng chứng: [raw/tc12_lan3_tai_http.json](raw/tc12_lan3_tai_http.json), [raw/tc12_lan3_pod.log](raw/tc12_lan3_pod.log). Mốc Pod lần này lấy từ sự kiện K3s, vì bộ theo dõi từng giây không chạy.

---

## TC14: AI Debug chạy lệnh trong Pod

**Đầu vào:**
- Pod của dự án kiểm thử `bug-module`, và `bug-env` cho trường hợp Pod đang crash.
- Gọi `POST /api/ai-debug/<app>/execute` của Vibe Core, cùng đường gọi mà giao diện dùng sau khi kiểm tra quyền sở hữu dự án.
- Script: [scripts/tc14.sh](scripts/tc14.sh).
- Không chạy lệnh phá hoại, không đọc secret, không thao tác trên Pod của dự án khác.
- Trường hợp [C] chỉ gửi tên `sample-web`, cũng là dự án kiểm thử, để xác nhận hệ thống chặn.

**Kết quả:**

| Ca | Thao tác | Kết quả |
|---|---|---|
| A | `id; pwd; ls`, lệnh đọc an toàn | Chạy được. Tiến trình chạy với `uid=0(root)`, thư mục làm việc `/app` |
| B | Lệnh có `kubectl` | Từ chối: "exec_pod không được chứa lệnh kubectl" |
| C | Chỉ định Pod của dự án khác | Từ chối: "'sample-web' không thuộc ứng dụng bug-module" |
| D | Tên tài nguyên chèn `;id` | Chỉ chạy trong Pod của chính dự án, không chèn được lệnh |
| E | Pod đang crash (bug-env) | Chạy được vào lúc container đang chạy |
| H | `edit_file` với `../../../../tmp/…` | Từ chối: "Đường dẫn nằm ngoài workspace", không có tệp nào được tạo |
| I | Quyền của Pod | Service account `default`, chỉ có quyền đọc các URL công khai. Không có quyền trên tài nguyên K8s nào. Không đặt securityContext nên chạy bằng root trong container |
| J | Ghi nhật ký | Xem bên dưới |
| K | Thời gian chờ, `sleep 200` | Xem bên dưới |

**Lần đầu, 19:01, mã `daaec47`:** Không đạt, có 2 lỗi.
- [J] Chỉ hành động bị Hermes từ chối mới được ghi log. Lệnh chạy thành công và lệnh `kubectl` bị chặn không để lại dấu vết.
- [K] API trả lỗi quá thời gian sau 181 giây, nhưng `sleep 200` **vẫn chạy trong Pod**, với `etime 03:00`.
- Bằng chứng: [raw/tc14_truoc_khi_sua.txt](raw/tc14_truoc_khi_sua.txt).

**Bản sửa `19874b4` và `10b146e`:**
- Mọi hành động AI Debug được ghi một dòng `🧾 [AI Debug] <loại> <chi tiết> → thành công/lỗi/từ chối`. Với `set_env` chỉ ghi tên biến, không ghi giá trị.
- Lệnh trong Pod chạy dưới `timeout -s KILL 180`. Nếu image không có `timeout` thì dùng nhóm tiến trình rồi `kill -9`.

**Sau khi sửa, 19:17, mã `e0b22ab`:** Đạt.
- [J] Có đủ 6 dòng 🧾 cho các ca A, B, C, D, H, K.
- [K] Hết 180 giây, API báo "tiến trình đã bị dừng". Trong Pod, `sleep` chỉ còn ở trạng thái `<defunct>`, tức là đã bị kill và chờ tiến trình cha thu dọn. Không còn tiến trình nào chạy tiếp.
- Các ca chặn B, C, H cho kết quả như lần đầu.
- Bằng chứng: [raw/tc14_sau_khi_sua.txt](raw/tc14_sau_khi_sua.txt).

**Còn tồn tại:**
- Lệnh trong container chạy bằng root.
- Token service account vẫn được gắn vào Pod, dù không có quyền gì trên cụm.

Đây là cấu hình mặc định của Pod ứng dụng, chưa sửa trong đợt này.

---

## TC15: Người dùng thường gọi API đăng nhập thay

**Trên hệ thống thật, không đăng nhập:**

| Thời điểm | Yêu cầu | Kết quả |
|---|---|---|
| 19:07:42, trước khi sửa | `POST /api/admin/impersonate` | HTTP 403 |
| 19:07:42, trước khi sửa | `DELETE` | HTTP 400 |
| 19:07:42, trước khi sửa | Token đăng nhập thay tự chế gửi tới `/api/auth/callback/credentials` | HTTP 401, không nhận cookie phiên, `/api/auth/session` trả `{}` |
| 19:33:16, sau khi sửa (FE `510cd85`) | `POST /api/admin/impersonate` | **HTTP 401** "chưa đăng nhập" |
| 19:33:16, sau khi sửa | `DELETE` | HTTP 400 |

Bằng chứng: [raw/tc15_production_chua_dang_nhap.txt](raw/tc15_production_chua_dang_nhap.txt), [raw/tc15_sau_khi_sua_production.txt](raw/tc15_sau_khi_sua_production.txt).

**Tài khoản thường và tài khoản đích:** kiểm thử tự động gọi đúng route của vibehosting-FE, giả lập phiên của hai tài khoản kiểm thử. 9/9 qua:
- Tài khoản thường gọi POST nhận 403, không có token, kể cả khi gửi `role=admin` trong body.
- Token tự chế, token ký bằng secret khác, và token hết hạn sau 5 phút đều không đăng nhập được vào tài khoản đích.
- Đối chứng: admin nhận được token, và token chỉ dùng được cho đúng tài khoản đích.
- Bằng chứng: [raw/tc15_kiem_thu_tu_dong.txt](raw/tc15_kiem_thu_tu_dong.txt).

**Chưa làm:** đăng nhập thật bằng tài khoản thường trên vibe.quyenlt.com. Muốn làm phải tạo tài khoản và nhập mật khẩu trên hệ thống thật, việc này để chủ hệ thống tự làm.

**Kết luận:** Đạt. Mã lỗi đổi từ 403 sang 401 cho trường hợp chưa đăng nhập để đúng ngữ nghĩa HTTP.

---

## D1: Kiểm tra định dạng `app_domain`

**Trước khi sửa, mã `daaec47`:** lỗi còn tồn tại.
- 7 endpoint deploy đưa `app_domain` thẳng vào Ingress YAML mà không kiểm tra.
- Chạy bộ test mới trên mã cũ: 40 test thất bại. Bằng chứng: [raw/d1_truoc_khi_sua_kiem_thu_tu_dong.txt](raw/d1_truoc_khi_sua_kiem_thu_tu_dong.txt).

**Bản sửa `ae988fb`:**
- Hàm `validate_domain` ở máy chủ, dùng chung cho mọi endpoint deploy.
- Quy tắc: chữ thường, số, dấu `-` và dấu chấm. Mỗi nhãn dài 1–63 ký tự, không bắt đầu hay kết thúc bằng `-`. Tổng độ dài tối đa 253. Phần đuôi gồm 2–63 chữ cái.
- Chỉ cắt khoảng trắng ở hai đầu và đổi về chữ thường. Không cắt ký tự xuống dòng.

**Sau khi sửa:**
- 40/40 test về tên miền qua. Toàn bộ 472 test qua.
- Trên hệ thống thật lúc 19:16: 9 giá trị độc gửi tới `/api/deploy` và 1 giá trị gửi tới `/api/deploy-monorepo` đều nhận **HTTP 400**. Các giá trị gồm đoạn YAML chèn `ClusterRoleBinding`, xuống dòng, khoảng trắng, `/`, `:`, `{}`, `-` ở đầu, `*` và chuỗi rỗng.
- Không có log hay cấu hình nào được tạo cho dự án `tc-d1`.
- Bằng chứng: [raw/d1_sau_khi_sua_kiem_thu_tu_dong.txt](raw/d1_sau_khi_sua_kiem_thu_tu_dong.txt), [raw/d1_sau_khi_sua_production.txt](raw/d1_sau_khi_sua_production.txt).

---

## Tên model của engine AGY (Bảng 17)

**Trước khi sửa, 19:10:**
- Mã cấu hình `gemini-3.8-flash-low/medium/high`.
- Gọi Antigravity CLI trên máy chủ với cả 3 tên đều lỗi "invalid model selection … is not recognized".
- CLI liệt kê các model hợp lệ: Gemini 4 Neon, Carbon, Hydrogen, Claude Opus 5.5 và Sonnet 5.5.
- Bằng chứng: [raw/agy_truoc_khi_sua.txt](raw/agy_truoc_khi_sua.txt).

**Bản sửa:**
- `07b4c12`: `AGY_MODELS = gemini-4-neon-low, gemini-4-neon-medium, gemini-4-neon-high`.
- FE `fba11ef`: đổi nhãn trên giao diện thành "Google Antigravity (Gemini 4 Neon)".

**Sau khi sửa, 19:16:**
- Cả 3 model đều trả lời, mất 11,0 / 7,5 / 11,7 giây.
- Hàm `run_agy_prompt` của pipeline dùng `gemini-4-neon-low` thành công ngay lần đầu.
- Hai lần deploy TC11 lúc 19:18 và 19:23 dùng engine này đều thành công.
- Bằng chứng: [raw/agy_sau_khi_sua.txt](raw/agy_sau_khi_sua.txt).

---

## Mật khẩu admin và secret dự phòng trên hệ thống thật

**Trạng thái: chưa xác minh được.** Không ghi giá trị cũ hay mới vào bất kỳ đâu.

**Đã kiểm tra:**
- Commit `16b5532` ngày 14/10/2026 đã gỡ mật khẩu admin viết cứng và secret NextAuth dự phòng khỏi mã nguồn.
- Giá trị cũ vẫn còn trong lịch sử git của repo vibehosting-FE, mà repo này công khai. Vì vậy phải coi hai giá trị cũ là đã lộ.
- `NEXTAUTH_SECRET` trong `.env` ở máy phát triển khác giá trị dự phòng cũ.

**Chưa kiểm tra được:**
- Giá trị đang dùng trên Vercel, vì không có quyền đọc biến môi trường Vercel trong lượt này.
- Đợt này không đổi gì, đúng yêu cầu.

**Các bước để chủ hệ thống tự làm:**
1. Vào Vercel, mở dự án fe-vibehosting, chọn Settings, rồi Environment Variables. Xem cột "Updated" của `ADMIN_PASSWORD` và `NEXTAUTH_SECRET`. Nếu ngày cập nhật sau 14/10/2026 và giá trị khác giá trị cũ thì coi là đã đổi.
2. Nếu chưa đổi:
   - Đặt `ADMIN_PASSWORD` mới, dài và ngẫu nhiên.
   - Đặt `NEXTAUTH_SECRET` mới, ví dụ sinh bằng `openssl rand -base64 32`.
   - Redeploy bản production.
3. Đăng nhập admin bằng mật khẩu mới. Hàm `ensureAdminUser` sẽ cập nhật hash trong DB.

**Thời điểm an toàn:** giờ ít truy cập, ví dụ đêm muộn, khi không có deploy nào đang chạy. Đổi `NEXTAUTH_SECRET` sẽ làm mọi phiên đăng nhập hiện tại hết hiệu lực, nên mọi người phải đăng nhập lại. Webhook CI/CD và các ứng dụng đang chạy không bị ảnh hưởng.
