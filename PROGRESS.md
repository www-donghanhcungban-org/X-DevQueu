# Bàn giao

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đã chỉnh ô kính và thanh tải; tạo lưới thân cá, cá ngựa, cá heo, cá mập, mai rùa, mũ sứa, chim, cua, thỏ, thú bốn chân, san hô và thân cây gần có chiếu phối cảnh. Thêm san hô và hoa rừng; cài và khởi động lại widget, xác nhận cửa sổ tồn tại.
- Kiểm tra: `bash scripts/gate.sh` xanh, 89 test đạt, 1 test Windows bị bỏ qua; lint cục bộ bỏ qua vì chưa có ruff. Đã xem preview biển, bầu trời, rừng và kiểm `git diff --check`.
- Hiệu năng: đo 60 khung 3840×120 không có mask icon trên Windows: biển khung đầu 404 ms, median 30 ms, p95 108 ms; rừng 298/20/48 ms. Bản biển trước các thay đổi lần lượt 183/29/85 ms. Cần tối ưu cache và đo lại cả mask, chuyển cảnh, cảnh khác trước khi coi mục tiêu 20 FPS là đạt.
- Còn mở: đầu, chân, một số cánh và các đối tượng khác vẫn là vector 2D; cần tiếp tục lần lượt chuyển đổi, tăng độ chân thật, xem preview ở kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
