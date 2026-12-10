# Bàn giao

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đã chỉnh ô kính và thanh tải; tạo lưới thân cá, cá heo, cá mập, mai rùa, mũ sứa và san hô 3D có chiếu phối cảnh. Đã tăng mật độ san hô, cài và khởi động lại widget; xác nhận cửa sổ tồn tại.
- Kiểm tra: `bash scripts/gate.sh` xanh, 88 test đạt, 1 test Windows bị bỏ qua; lint cục bộ bỏ qua vì chưa có ruff. Đã xem preview cảnh biển và kiểm `git diff --check`.
- Hiệu năng: đo 60 khung biển 3840×120 không có mask icon trên Windows, khung đầu 430 ms, median 33 ms, p95 117 ms; bản trước lần lượt 183/29/85 ms trên cùng máy. Cần tối ưu cache và đo lại cả mask, chuyển cảnh, cảnh khác trước khi coi mục tiêu 20 FPS là đạt.
- Còn mở: các bộ phận khác của loài biển, chim, bướm, thú, cua, cây cối và nền cảnh vẫn là vector 2D; cần tiếp tục lần lượt chuyển đổi, tăng độ chân thật, xem preview ở kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
