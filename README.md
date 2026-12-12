# X-DevQueu — widget taskbar Windows

[![Tests](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml/badge.svg)](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml)

Repo này chỉ còn widget taskbar Windows 11: thanh **CPU** (%, GHz, W và °C khi máy hỗ trợ) và **RAM** của Windows, cùng cảnh thiên nhiên cho taskbar và desktop. Daemon, hàng đợi `devq`, shim, hook, dashboard và ô hàng đợi RUN | WAIT | OUT đã được gỡ; widget không còn gọi WSL.

## Dùng

Cần Python cho Windows trong `PATH` (thường là `python.exe`). Từ WSL hoặc PowerShell, ở thư mục repo:

```bash
python3 -m devqueue install --start     # chép sang %LOCALAPPDATA%\DevqWidget, tự chạy khi đăng nhập, chạy ngay
python3 -m devqueue status
python3 -m devqueue uninstall [--purge] # thoát widget, tắt tự khởi động; --purge xoá luôn thư mục cài
```

Chạy lại `install` để cập nhật; `config.json` đã chỉnh được giữ nguyên (trừ khi có `--reset-config`).

- **Nhấp trái** để xem 60 mẫu gần nhất với biểu đồ, giá trị hiện tại, trung bình và đỉnh. Nhấp lại để đóng hoặc chờ 30 giây.
- **Nhấp phải** để chọn giao diện theo Windows, đêm hoặc ban ngày, bật chế độ thu gọn, đổi cảnh, làm mới hoặc thoát. Widget lưu giao diện và chế độ thu gọn khi bạn thay đổi.

### Cảnh nền và Desktop

Nhấp phải widget, chọn **Cảnh nền và Desktop…** hoặc mở **Hiệu năng → Cảnh nền**.

- Chọn một trong chín ảnh để ghim cảnh. Ba ảnh đầu dùng cùng địa hình hồ núi 3D với ba kiểu ánh sáng. Các ảnh còn lại là sáu cảnh thiên nhiên minh họa. Chọn 1, 5 hoặc 15 phút để tự luân phiên cả chín.
- Chọn **Tắt**, **Tĩnh** hoặc **Động** riêng cho taskbar và desktop. Hai lớp dùng chung cảnh. Tắt Desktop sẽ làm hiện lại hình nền Windows. Bản cài mới để Desktop tắt cho đến khi bạn bật.
- **Độ phủ taskbar** điều chỉnh độ đậm của cảnh. **Ưu tiên biểu tượng** giữ biểu tượng ở trước hoạt cảnh. Chọn **Tiết kiệm** để giảm tốc độ vẽ hoặc **Cân bằng** để giữ chuyển động vừa phải.
- Hồ 3D cần driver OpenGL 3.3 tương thích. Nếu không dùng được lớp nền của Explorer, widget báo trạng thái ở góc bảng cảnh.

Xem [cách đọc số liệu và các giới hạn](docs/specs/taskbar-widget.md).

## Phát triển

```bash
python3 -m unittest discover -s tests
bash scripts/gate.sh
```

Quy tắc dự án: [AGENTS.md](AGENTS.md), quy trình merge: [docs/git-merge.md](docs/git-merge.md).
