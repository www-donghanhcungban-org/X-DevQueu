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

### Điều khiển thanh tác vụ

- **Khay hệ thống** gộp các chỉ báo vào thanh CPU/RAM. Nhấn mũi tên ở đầu trái để mở khay ẩn, nhấn mã ngôn ngữ để chọn bàn phím. Ở đầu phải, nhấn Wi-Fi, loa hoặc pin để mở cài đặt nhanh, nhấn giờ để mở lịch. Nhấp phải thanh CPU/RAM → **Điều khiển** → **Khay hệ thống** để bật hoặc tắt. Tắt công tắc hay thoát widget sẽ hiện lại các mục gốc.
- Nhấn **lá** để chọn Tiết kiệm pin hoặc **tia sét** để chọn Hiệu năng cao. Nhấn lại nút đang chọn để về Cân bằng. Nút nằm ở mép phải thanh số liệu, kể cả khi thu gọn.
- Nhấp phải để mở **Điều khiển**. Công tắc **Tự đổi khi cắm hoặc rút sạc** chọn Hiệu năng cao khi cắm sạc và Cân bằng khi dùng pin. Bạn vẫn có thể đổi thủ công cho tới khi đổi nguồn hoặc khởi động lại widget. Khi tắt tự động, Windows giữ lựa chọn riêng cho mỗi nguồn.
- Dấu chọn cho biết chế độ đã lưu. Chấm đỏ báo Windows đang áp dụng chế độ khác. Xem dòng dưới ba nút nguồn để biết trạng thái. Tiết kiệm pin chọn chế độ Best Power Efficiency và giới hạn hoạt cảnh ở 6 khung/giây. Công tắc Energy Saver riêng của Windows giữ nguyên.
- Nhấp trái lên số liệu để mở **Hiệu năng**. Nhấn một hàng để đổi biểu đồ trong 60 mẫu gần nhất. Nhấn lại thanh số liệu, nút đóng hoặc nhấp ngoài bảng để đóng.

### Cảnh nền và Desktop

Nhấp phải widget và chọn thẻ **Cảnh nền**. Nhấn mũi tên ở ảnh đầu bảng để chuyển nhanh sang cảnh tiếp theo.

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
