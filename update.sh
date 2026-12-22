#!/bin/bash
echo "Bắt đầu cập nhật Vibe Hosting API..."
cd /opt/vibe-hosting

# Xóa các thay đổi sửa tay lặt vặt trên VPS để ưu tiên code từ GitHub
git stash
git pull origin main

# Kích hoạt môi trường và cập nhật thư viện (nếu có)
source venv/bin/activate
pip install -r requirements.txt

# Khởi động lại Backend
systemctl restart vibe-api.service

# Kiểm tra sức khỏe: API phải trả HTTP 200 trong 60 giây, không thì báo lỗi để job deploy trên GitHub Actions thất bại
for _ in $(seq 1 30); do
    if curl -fs -m 5 -o /dev/null http://127.0.0.1:8080/openapi.json; then
        echo "Cập nhật và khởi động lại thành công!"
        exit 0
    fi
    sleep 2
done
echo "LỖI: vibe-api không phản hồi sau khi khởi động lại."
journalctl -u vibe-api.service -n 30 --no-pager
exit 1
