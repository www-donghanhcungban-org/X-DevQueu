# Widget taskbar: CPU, RAM và hàng đợi devq

Chạy trên Windows 11 (Python 3, chỉ thư viện chuẩn + ctypes): `pythonw scripts/widget/taskbar_widget.py [config.json]`.

- Ba ô chữ nhật bo góc nhỏ, có viền, cao 40 px (theo DPI), luôn nổi trên cùng, không chiếm focus. Chuột phải mở menu **Làm mới / Thoát**.
- Vẽ bằng GDI+ trên cửa sổ trong suốt từng điểm ảnh, khai báo DPI từng màn hình nên chữ và cạnh sắc nét.
- Nền ô lấy mẫu màu taskbar thật ngay bên trái widget; sáng/tối suy ra từ độ sáng của màu đó (dự phòng: giao diện hệ thống).
- Ô **CPU**: % CPU của các job devq (trên tổng lõi devq quản lý), tiêu đề kèm xung nhịp hiện tại cao nhất của CPU Windows (GHz).
- Ô **RAM**: đã dùng/tổng G của WSL. Thanh dưới mỗi ô là mức tải; màu xanh lá < 60%, vàng < 85%, đỏ từ 85%.
- Ô **CHỜ**: số việc đang chờ. Cam nếu có việc chờ, xanh nếu 0 chờ nhưng đang chạy, xám khi rảnh, đỏ `!` khi không đọc được.
- Widget tự neo sát mép trái khay (`TrayNotifyWnd`); `offsetX` là khoảng hở thêm.
- Dữ liệu: `wsl.exe -d <distro> -- bash -lc "devq status --json"`, lấy ở luồng nền mỗi `intervalSeconds` giây (mặc định 1) để giao diện không bị giật. `bash -lc` để có `devq` trong PATH.
- `scripts/widget/config.json`: `distro`, `command`, `intervalSeconds`, `size` (24–44), `offsetX`, `offsetY`.

Chưa có: tooltip, sparkline, tự khởi động cùng Windows.
Phần logic (đếm, màu, GHz, cấu hình, gọi WSL) có test ở `tests/test_taskbar_widget.py`; phần cửa sổ chỉ kiểm bằng tay.
