# Bàn giao

## Làm đẹp widget taskbar

- Mục tiêu: tinh chỉnh giao diện hai ô CPU/RAM cho taskbar sáng, tối và cảnh thiên nhiên.
- Đã chỉnh màu, nét chữ, góc bo, viền và thanh tải; mức 0% không còn vệt màu.
- Kiểm tra: `bash scripts/gate.sh` xanh, 85 test đạt, 1 test Windows bị bỏ qua; lint cục bộ bỏ qua vì chưa có ruff. `git diff --check` sạch.
- Còn mở: kiểm tra trực quan widget trên Windows thật với các mức DPI, nền sáng/tối và cảnh thiên nhiên; cần phiên Windows có taskbar để thực hiện.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
