# Bàn giao

## Ô CPU/RAM

- Mục tiêu: làm nổi ô và chữ, RAM hiển thị số nguyên; CPU và RAM xanh lá đến 70%, vàng trên 70–80%, cam `#FF8C00` trên 80–90%, đỏ trên 90%.
- Đã thêm mép khối, thanh tải chuyển sáng/tối, nhãn đậm nổi, bóng chữ và tự thu font; chuyển đọc GHz sang PDH `Actual Frequency` do API cũ trả 2500 MHz cố định. Đã cài và khởi động lại widget, xác nhận cửa sổ tồn tại; bản đã cài đọc được khoảng 3367 MHz trong phép thử.
- Kiểm tra: `bash scripts/gate.sh` xanh, 109 test đạt, 2 test Windows bỏ qua trên Bash; 15 test widget Windows đạt; coverage nhánh 100%; lint cục bộ chưa chạy vì thiếu ruff. Đã xem PNG tạo từ cùng bộ vẽ GDI+ cho các màu, nhãn đậm và `128/128G`. Computer Use không kết nối được native pipe nên chưa quan sát trực tiếp trên taskbar.

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đã chỉnh ô kính và thanh tải; tạo lưới thân nhiều loài, nhiều đầu, chân, đuôi, vòi voi, vây rùa, cánh bướm, thân rong, san hô, mũ nấm và thân cây có chiếu phối cảnh. Cá hề, cá đuôi gai xanh/vàng và cá thiên thần hoàng đế có hoa văn trên lưới; cá, chim, ngựa và ngựa vằn quay đầu 3D ở tư thế trung gian; cánh cá đuối có chiếu phối cảnh. Đã đưa gốc cánh chim gần cổ hơn và nối cổ ngắn với thân. Thêm san hô, bọt biển, dừa, hoa rừng và cây keo; cài và khởi động lại widget, xác nhận cửa sổ tồn tại.
- Kiểm tra: `bash scripts/gate.sh` xanh, 105 test đạt, 1 test Windows bị bỏ qua; coverage nhánh 100% theo lệnh CI; lint cục bộ bỏ qua vì chưa có ruff. Đã xem preview cả sáu cảnh, cá, đại bàng và ngựa ở ba góc; có test gốc cánh gần cổ, giới hạn sprite, bốn chân, độ dày chính diện và thứ tự vẽ mặt xen kẽ A/B/A. Computer Use không kết nối được native pipe nên chưa xác nhận trực quan trực tiếp trên taskbar.
- Hiệu năng: một lượt đo 60 khung biển 3840×120 không có mask icon trên Windows cho khung đầu 179 ms, median 20 ms, p95 48 ms; đồng cỏ khi ép ngựa quay đồng thời 151/39/97 ms. Các lượt đo chịu ảnh hưởng tải máy. Rừng trước đó 306/20/54 ms; bờ biển 76/17/71 ms; thảo nguyên 121/21/65 ms. Cần đo lại cả mask, chuyển cảnh và các cảnh khác trước khi coi mục tiêu 20 FPS là đạt.
- Còn mở: hai tư thế cá, chim và ngựa nhìn ngang vẫn dùng cách vẽ cũ; nhiều loài khác vẫn quay bằng co ngang/lật, nhiều bộ phận và nền còn vector 2D, hình còn cách điệu. Cần tiếp tục mô hình riêng từng nhóm, chuyển các phần còn lại và chuyển động sang 3D, tăng độ chân thật, xem preview kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
