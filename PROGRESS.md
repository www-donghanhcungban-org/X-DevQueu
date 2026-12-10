# Bàn giao

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đã chỉnh ô kính và thanh tải; tạo lưới thân nhiều loài, nhiều đầu, chân, đuôi, vòi voi, vây rùa, cánh bướm, thân rong, san hô và thân cây có chiếu phối cảnh; vây đuôi cá xoay 3D. Thêm san hô, bọt biển, dừa, hoa rừng và cây keo; cài và khởi động lại widget, xác nhận cửa sổ tồn tại.
- Kiểm tra: `bash scripts/gate.sh` xanh, 91 test đạt, 1 test Windows bị bỏ qua; lint cục bộ bỏ qua vì chưa có ruff. Đã xem preview cả sáu cảnh và kiểm `git diff --check`.
- Hiệu năng: đo 60 khung 3840×120 không có mask icon trên Windows: biển khung đầu 352 ms, median 31 ms, p95 107 ms (trước thêm vây rùa và chân chim); rừng sau khi thêm chân 306/20/54 ms; bờ biển 76/17/71 ms; thảo nguyên sau thêm đuôi và cây keo 121/21/65 ms. Bản biển trước các thay đổi lần lượt 183/29/85 ms. Cần tối ưu cache và đo lại cả mask, chuyển cảnh, cảnh khác trước khi coi mục tiêu 20 FPS là đạt.
- Còn mở: nhiều bộ phận, loài và nền vẫn là vector 2D; hình còn cách điệu. Cần tiếp tục lần lượt chuyển đổi, tăng độ chân thật, xem preview ở kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
