# X-DevQueu — widget taskbar Windows

[![Tests](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml/badge.svg)](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml)

X-DevQueu cho Windows 11 cung cấp thư viện phong cảnh 4K và thanh tác vụ có các chỉ số **CPU** (%, GHz, W và °C khi máy hỗ trợ) và **RAM** của Windows, cùng cảnh thiên nhiên cho taskbar và desktop. Daemon, hàng đợi `devq`, shim, hook, dashboard và ô hàng đợi RUN | WAIT | OUT đã được gỡ; widget không còn gọi WSL.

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

Mở **X-DevQueu - Vistas 4K** từ Start hoặc nhấp phải thanh CPU/RAM và chọn **Mở thư viện 4K**. Trình cài dùng WPF và trình biên dịch .NET Framework 4 của Windows 64 bit. Đóng thư viện trước khi cập nhật.

- **152 ảnh 4K** thuộc 23 chủ đề, từ núi rừng, động vật và vũ trụ đến thành phố, âm nhạc và ẩm thực. Cả 152 ảnh đều dùng được ở chế độ tĩnh với độ phân giải 3840 × 2400. Trong đó có 48 cảnh hỗ trợ hiệu ứng động. Tìm kiếm có hoặc không có dấu và bấm trái tim để lưu vào **Yêu thích**.
- **Ghim cảnh** giữ một ảnh. Để trộn cả bộ, mở **Tất cả**, chọn thời lượng **3 phút** trong menu đồng hồ rồi bật **Ngẫu nhiên**. Mỗi ảnh hiện một lần trong một vòng 7 giờ 36 phút. Tiến độ được lưu khi khởi động lại. Bạn cũng có thể lọc theo chủ đề rồi áp dụng lịch cho nhóm đang xem.
- Trong **Cảnh nền** trên taskbar, duyệt 19 trang ảnh hoặc dùng **Bộ cảnh cổ điển** cho ba cảnh hồ OpenGL và sáu cảnh minh họa. Bấm mũi tên cạnh tên cảnh để chuyển nhanh.
- Chọn **Tắt**, **Tĩnh** hoặc **Động** cho từng lớp. Taskbar và desktop dùng chung lịch. Tắt Desktop để hiện lại hình nền Windows. Bản cài mới mặc định tắt Desktop.
- Độ phủ taskbar điều chỉnh độ đậm. Ưu tiên biểu tượng giữ biểu tượng ở phía trước. Trên máy có OpenGL 3.3, các hiệu ứng và mô hình 3D chạy trực tiếp trên ảnh chụp. 18 ảnh có chuyển động cho chính các con vật trong ảnh, gồm chớp mắt, nhịp thở, chuyển động tai, cánh và vây. Động tác được mô phỏng từ một góc chụp. Cá nhỏ ở xa chuyển động theo đàn. Khi thiếu OpenGL, bộ 4K dùng ảnh tĩnh.

[Nguồn và giấy phép của 152 ảnh](devqueue/vistas/CREDITS.md) · [48 liên kết Pexels để tham khảo](docs/anh-pexels.md) · Xem [cách đọc số liệu và các giới hạn](docs/specs/taskbar-widget.md).

## Phát triển

```bash
python3 -m unittest discover -s tests
bash scripts/gate.sh
```

Quy tắc dự án: [AGENTS.md](AGENTS.md), quy trình merge: [docs/git-merge.md](docs/git-merge.md).
