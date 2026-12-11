# Bộ lỗi cài sẵn cho K6

| Dự án | Lỗi cài sẵn | Nguyên nhân gốc đã biết |
|---|---|---|
| bug-syntax | Thiếu dấu `}` đóng callback trong server.js | Lỗi cú pháp JavaScript làm tiến trình Node thoát ngay khi khởi động |
| bug-module | `require('dotenv')` nhưng package.json không khai báo dotenv | Thiếu dependency, lỗi Cannot find module 'dotenv' |
| bug-loopback | `app.listen(PORT, '127.0.0.1')` | Ứng dụng chỉ lắng nghe trên loopback, Service/Ingress không truy cập được |
| bug-env | Ném lỗi khi thiếu JWT_SECRET | Thiếu biến môi trường bắt buộc JWT_SECRET |
| bug-entry | Script start chạy `node index.js` trong khi file là server.js | Sai lệnh khởi động, Cannot find module index.js |
| bug-oom | Nạp 40 bộ đệm 16 MiB khi khởi động | Ứng dụng dùng khoảng 640 MiB RAM, vượt giới hạn gói nên container bị OOMKilled |
| bug-redis | Kết nối Redis tại redis-cache:6379 khi khởi động | Phụ thuộc dịch vụ Redis không tồn tại trên cụm, tiến trình thoát khi kết nối thất bại |
| bug-config | Đọc config/<NODE_ENV>.json, repo chỉ có development.json | Thiếu file cấu hình production.json khi NODE_ENV=production, lỗi ENOENT |
| bug-build-ver | Khai báo gói left-pad-utils-vibe@^9.9.9 không tồn tại | Cài dependency thất bại trong bước build |
| bug-build-ts | Gán chuỗi PORT cho biến kiểu number | Lỗi kiểu TypeScript làm bước tsc thất bại |
