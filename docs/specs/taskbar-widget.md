# Widget taskbar: số việc trong hàng đợi devq

Chạy trên Windows 11 (Python 3, chỉ thư viện chuẩn + ctypes): `pythonw scripts/widget/taskbar_widget.py [config.json]`.

- Vòng tròn 28 px, sát góc phải thanh taskbar, luôn nổi trên cùng, không chiếm focus. Chuột phải để thoát.
- Số = việc `running`/`blocked` + `queued`. Màu: xám rảnh, xanh đang chạy, cam có việc chờ, đỏ `!` khi không đọc được.
- Dữ liệu: `wsl.exe -d <distro> -- bash -lc "devq status --json"` mỗi 3 giây (dùng `bash -lc` để có `devq` trong PATH).
- `scripts/widget/config.json`: `distro`, `command`, `intervalSeconds`, `size`, `offsetX`, `offsetY`. Tăng `offsetX` nếu widget đè lên khay hệ thống.

Chưa có: tooltip, sparkline, kiểu hai dòng, vẽ GDI+ mượt hơn, tự khởi động cùng Windows.
Phần logic (đếm, màu, cấu hình, gọi WSL) có test ở `tests/test_taskbar_widget.py`; phần cửa sổ chỉ kiểm bằng tay.
