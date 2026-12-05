# Widget taskbar: CPU, RAM và hàng đợi devq

Một module duy nhất, `devqueue/widget.py`, chỉ dùng thư viện chuẩn (và `ctypes` trên Windows) và không import phần còn lại của gói `devqueue`. Vì vậy cùng một file chạy được bằng Python của Windows lẫn được đóng gói, cài đặt cùng devq như mọi module khác. Lệnh người dùng: `devq widget install|status|uninstall` (xem README, mục "Widget trên taskbar Windows").

## Giao diện

- Ba ô chữ nhật bo góc nhỏ, có viền, cao 32 px (theo DPI), luôn nổi trên cùng, không chiếm focus. Chuột phải mở menu **Làm mới / Thoát**.
- Vẽ bằng GDI+ trên cửa sổ trong suốt từng điểm ảnh, khai báo DPI từng màn hình nên chữ và cạnh sắc nét. Tiêu đề, số và thanh trong mọi cột đều căn giữa.
- Nền ô lấy mẫu màu taskbar thật ở mép trên taskbar, bên trái widget (không trúng biểu tượng ứng dụng); sáng/tối suy ra từ độ sáng của màu đó (dự phòng: giao diện hệ thống).
- Widget tự neo sát mép trái khay (`TrayNotifyWnd`); `offsetX` là khoảng hở thêm.
- Ô **CPU** và **RAM** theo dõi **Windows**, không phải WSL: CPU % toàn máy (`GetSystemTimes`), tiêu đề kèm xung nhịp hiện tại cao nhất của CPU (GHz, `CallNtPowerInformation`), RAM đã dùng/tổng G (`GlobalMemoryStatusEx`). Thanh dưới mỗi ô là mức tải; màu xanh lá < 60%, vàng < 85%, đỏ từ 85%. Hai ô này vẫn chạy khi WSL không phản hồi.
- Ô **hàng đợi** lấy từ WSL (devq), chia ba cột có đường kẻ ngăn, nhãn tiếng Anh cho ngắn:
  - **RUN**: số việc đang chạy trong hàng đợi (xanh dương).
  - **WAIT**: số việc đang chờ trong hàng đợi (cam).
  - **OUT**: số tiến trình đang chạy **ngoài** hàng đợi, từ `devq outside` (việc lọt khỏi devq, ví dụ chạy test trực tiếp). Cam nếu CPU của chúng dưới nửa tổng lõi WSL, đỏ từ nửa trở lên; thanh = CPU của chúng so với tổng lõi.
  - Cột 0 việc màu xám; thanh RUN/WAIT đầy dần tới 10 việc. Khi không đọc được WSL: RUN/WAIT hiện đỏ `!`, OUT hiện `--`.

## Dữ liệu và hành vi

- RUN, WAIT: `wsl.exe -d <distro> -- bash -lc "devq status --json"`. OUT: `devq outside --json --seconds 1 --threshold 10` (mất khoảng 1–2 giây nên chạy ở luồng nền riêng). Mọi nguồn lấy ở luồng nền mỗi `intervalSeconds` giây (mặc định 1) để giao diện không bị giật. `bash -lc` để có `devq` trong PATH.
- Widget **không đánh thức WSL**: trước mỗi lần lấy dữ liệu nó kiểm tra bằng `wsl.exe -l -q --running` và bỏ qua nếu distro đang tắt. Nhờ vậy `wsl --shutdown` và việc WSL tự tắt khi rảnh vẫn có tác dụng.
- Chỉ một bản widget chạy mỗi phiên đăng nhập (khoá `Local\DevqWidget`); bản thứ hai tự thoát.
- Cấu hình tuỳ chọn `config.json` cạnh file widget: `distro`, `command`, `intervalSeconds`, `size` (24–44), `offsetX`, `offsetY`. Thiếu file thì dùng mặc định.

## Cài đặt

`devq widget install [--start] [--reset-config]` (chạy từ WSL hoặc từ Python Windows) chép chính `widget.py` sang `%LOCALAPPDATA%\DevqWidget\taskbar_widget.py`, tạo `config.json` mặc định nếu chưa có, và ghi khoá `HKCU\...\Run\DevqWidget` (chỉ tài khoản hiện tại, không cần admin). Chạy lại để cập nhật bản đã cài; `config.json` được giữ nguyên trừ khi có `--reset-config`. Nếu đang có widget chạy, lệnh đóng nó, chờ thoát hẳn rồi mở lại bản mới.
`status` xem trạng thái; `uninstall [--purge]` thoát widget, xoá khoá Run và (với `--purge`) cả thư mục cài.
Từ WSL, lệnh được chuyển cho `python.exe` của Windows (qua `wslpath -w` và interop) vì registry và taskbar nằm ở Windows; không có `python.exe` trong PATH thì lệnh báo lỗi rõ ràng.

## Kiểm thử

- `tests/test_widget.py`: đếm việc, màu, GHz, CPU/RAM, cột RUN/WAIT/OUT, cấu hình, gọi WSL và việc không đánh thức WSL.
- `tests/test_widget_install.py`: cài/gỡ, `devq widget`, chuyển lệnh sang Windows, và **test hợp đồng** đọc JSON thật từ `Daemon.status()` và `outside.sample()` để đổi định dạng ở devq làm test đỏ.
- Độ phủ nhánh 100% của gói `devqueue` vẫn giữ; phần cần Windows thật (cửa sổ GDI+, registry, `ctypes`) đánh dấu `# pragma: no cover` và chỉ kiểm bằng tay.

Chưa có: tooltip, sparkline.
