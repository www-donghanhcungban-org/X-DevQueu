# Bàn giao

## Ô CPU/RAM

- Mục tiêu: làm nổi ô và chữ, RAM hiển thị số nguyên; CPU và RAM xanh lá đến 70%, vàng trên 70–80%, cam `#FF8C00` trên 80–90%, đỏ trên 90%.
- Đã thêm mép khối, thanh tải chuyển sáng/tối, nhãn đậm nổi, bóng chữ và tự thu font. GHz đọc PDH `Actual Frequency`, dùng `_Total` hoặc trung bình lõi hợp lệ nếu không có tổng, hiển thị hai chữ số thập phân: lấy max từng lõi trước đó thường làm tròn thành 2,5 GHz. Đã cài và khởi động lại, xác nhận cửa sổ tồn tại; bản cài đọc được 3,93 GHz trong phép thử.
- Kiểm tra: `bash scripts/gate.sh` xanh, 113 test đạt, 2 test Windows bỏ qua trên Bash; 15 test widget Windows đạt; coverage nhánh 100%; lint cục bộ chưa chạy vì thiếu ruff. Đã xem PNG cùng bộ vẽ GDI+ ở size 24/32/44 và `128/128G`. Computer Use không kết nối được native pipe nên chưa quan sát trực tiếp trên taskbar.

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đồng bộ `origin/main`: ba hàm đọc CPU/RAM/giao diện trùng bản sửa; giữ Actual Frequency và test tương ứng. Windows 15 test widget + 1 test GDI+ đạt; gate 135 test (3 bỏ qua Linux). PR #32 đã chuyển base sang main; CI đang chạy.
- Manta có vây chuyển sáng theo bốn đoạn, xem ba góc GDI+, đã cài lại. Gate 135 test (3 bỏ qua), coverage 100%; đo đơn 1920×48 khi máy tải, median trước/sau 36,1/35,8 ms, p95 98/92 ms, cần đo lại.
- Biển thêm vệt sáng chuyển động, gộp theo độ sáng; xem GDI+, đã cài lại. Gate 135 test (3 bỏ qua), coverage 100%; đo xen kẽ 1920×48 khi máy tải: median trước/sau 34–35/33–34 ms, p95 91–93/94–98 ms; cần đo lại.
- Mai rùa có đốm bám bề mặt và ẩn theo góc; vây có chuyển sáng và đường gân; xem GDI+ ba góc, hai nhịp, kiểm giới hạn. Gate 134 test (3 bỏ qua), coverage 100%, đã cài lại; cần đo hiệu năng khi máy ổn định.
- Bờ biển có phản chiếu mặt trời lấp lánh; gộp vệt theo 8 mức sáng. Đo xen kẽ 1920×48 không mask: median trước 21,6–26,3 ms, sau 22,2–23,4 ms, p95 dao động 73–89/73–76 ms, chưa kết luận tốc độ; đã cài lại. Phản chiếu thay đổi theo thời gian; xem GDI+, gate 134 test (3 bỏ qua), coverage 100%, đã cài lại. Đo đơn 1920×48 không mask trước/sau median 24/26 ms, p95 50/87 ms; cần đo lại khi tải ổn định.
- Đồng cỏ thêm hoa nhiều lớp và cây xa có chuyển sáng, đã xem GDI+ và cài lại. Bỏ nhánh vẽ thú cũ không còn được gọi; coverage nhánh 100%, gate 133 test (3 bỏ qua Linux), test GDI+ Windows đạt; đã cài lại.
- Rừng có đom đóm lập lòe, xem preview GDI+; gate 133 test (3 bỏ qua), đã cài lại. Đo đơn rừng 1920×48 không mask: trước/sau median 17,9/13,8 ms, p95 139/143 ms khi máy tải cao; cần đo lại.
- Test Windows GDI+ kiểm thứ tự thú gần/xa, lỗ khoét và màu biểu tượng trong sáu chuyển cảnh ở 900×48 và 1800×96; chạy Python Windows đạt, gate 132 test (3 bỏ qua trên Linux). Chưa thay thế kiểm tương tác taskbar thật.
- Thêm sao biển có bóng và chuyển sắc trong nền biển tĩnh; xem preview GDI+, đã cài lại. Đo xen kẽ sứa trước/sau: median 37–38 ms, p95 102–106 ms khi máy tải cao; cần đo lại khi ổn định.
- Sứa có xúc tu xếp quanh chuông theo chiều sâu, vẽ lớp trước/sau; đã xem bốn pha GDI+, kiểm vùng đệm 20 pha. Gate xanh 131 test (2 bỏ qua), đã cài lại; cần đo hiệu năng cảnh biển.
- Bướm có thân, gân, đốm và râu phối cảnh, quay mượt theo hướng bay; xem GDI+ ba góc, hai nhịp, kiểm vùng đệm 13 góc. Gate xanh 130 test (2 bỏ qua), đã cài lại. Đo đơn thêm chi tiết đồng cỏ 1920×48 không mask: median 27,1/26,0 ms, p95 114/104 ms; máy tải cao, cần đo lại.
- Đã cài và khởi động lại bản hiện tại, giữ config; checksum cảnh khớp, cửa sổ widget và thiên nhiên tồn tại, lớp thiên nhiên hiện tại 1536×48. Đã xem taskbar thảo nguyên thực tế ở 3840×120, biểu tượng và ô CPU/RAM hiện; chưa kiểm DPI khác.
- Thu tiếp ảnh đệm ngang thú săn và lợn rừng: 7,58 xuống 7,30 MB ở 1920×48; p95 dao động, chưa chứng minh nhanh hơn. Kiểm nhiều tư thế, xem GDI+, gate 129 test (2 bỏ qua), đã cài lại.
- Cáo, sói, gấu, lợn rừng, báo săn đã dùng 3D ở cả hai hướng; xem ảnh GDI+, kiểm giới hạn và cài lại. Sư tử đã có bờm 3D và dùng mô hình quay ở mọi hướng; xem GDI+, gate 129 test (2 bỏ qua), đã cài lại.
- Nhánh `feat/tiep-tuc-3d`: cua có mai 3D với đốm sáng, chân theo chiều sâu, càng và xoay nhẹ; đã xem ba góc và cài lại. Cá ngựa 3D: đầu cùng camera và nối cổ, vạch theo hướng; đã xem ba góc GDI+, còn cách điệu. Dựng lệnh Recorder sau làm nóng: 0,11 ms/lần; chưa đo khung hình Windows. Gate xanh: 128 test, 2 bỏ qua. Đã xem GDI+ cảnh bờ biển và ba góc cua; còn cần kiểm trên taskbar Windows và tiếp tục các phần 3D bên dưới.
- Đã chỉnh ô kính và thanh tải; thêm mô hình có phối cảnh cho nhiều loài, cây, rong, san hô và nấm. Thêm bọt biển, dừa và hoa rừng; đã cài và khởi động widget.
- Hươu cao cổ quay với cổ ống thuôn theo trục, đầu, sừng, chân và hoa văn chiếu cùng góc; xem ảnh GDI+ ba góc và hai dáng, kiểm các dáng và giới hạn ảnh đệm. Hai hướng ngang đã chuyển sang 3D; hoa văn còn cách điệu.
- Voi quay với thân, đầu, bốn chân, hai tai, ngà tùy chọn và vòi uốn dạng ống theo cùng camera. Đã xem ảnh GDI+ ba góc, hai dáng và kiểm giới hạn qua tư thế bước và cúi; hai hướng ngang đã chuyển sang 3D.
- Thỏ và sóc dùng một mô hình thân, cổ, tai, bốn chân và đuôi ở mọi góc; thêm mặt trong tai thỏ, dùng chung ảnh đệm cho các con cùng màu và tầng xa. Đã xem ảnh GDI+ ba góc và kiểm giới hạn khi nghỉ, nhảy; hình còn cách điệu.
- Kiểm tra: gate xanh, 126 test đạt, 2 test Windows bị bỏ qua; coverage nhánh 100%; lint cục bộ thiếu ruff. Đã xem preview sáu cảnh và nhiều góc các loài, kiểm giới hạn sprite; Computer Use lỗi native pipe nên chưa quan sát trực tiếp trên taskbar.
- Còn mở: các loài đã chuyển vẫn còn cách điệu; các loài khác vẫn quay bằng co ngang/lật, nhiều bộ phận và nền còn vector 2D, hình còn cách điệu. Cần tiếp tục chuyển đổi, tăng độ chân thật, xem preview kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
