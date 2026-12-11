# Bàn giao

## Ô CPU/RAM

- Mục tiêu: làm nổi ô và chữ, RAM hiển thị số nguyên; CPU và RAM xanh lá đến 70%, vàng trên 70–80%, cam `#FF8C00` trên 80–90%, đỏ trên 90%.
- Đã thêm chiều sâu ô và chữ. GHz đọc PDH `Actual Frequency`, dùng `_Total` hoặc trung bình lõi hợp lệ, hiển thị hai chữ số thập phân. Đã cài lại; phép thử đọc 3,93 GHz.
- Gate xanh: 113 test (2 bỏ qua), 15 test Windows đạt, coverage nhánh 100%; xem PNG GDI+ nhiều kích thước.

## Làm đẹp widget taskbar

- Bọt biển có bóng, miệng nổi; giữ sửa thân chim. Dừa có lá chét 3D; mỏ chim có thể tích và che khuất theo hướng. Xem GDI+, cài lại; gate 137 test (3 bỏ qua), Windows đạt.
- Cánh chim đổi sáng, thêm lông; xem GDI+. Cảnh trời 3840×120 mask median/p95 15,17/19,40–15,47/19,89 ms.
- Rong thêm lá; kiểm 20 pha, cài lại. Gate 139 test (3 bỏ qua), Windows đạt. Taskbar biển, bờ biển hiện biểu tượng, CPU/RAM; chưa kiểm DPI khác.
- Gộp nét bong bóng không giao nhau: 30 khung GDI+ giống pixel ở ba kích thước, kể cả chồng nhau; cài lại. Gate 141 test (4 bỏ qua), Windows 2 test đạt; cần tối ưu biển, kiểm DPI thực.
- Thùy sứa xoắn 3D; xem GDI+, kiểm biên 20 pha, cài lại. Biển 3840×120 mask median/p95 32,06/57,09–31,88/57,80 ms. Gate 141 test (4 bỏ qua), Windows 2 test đạt.
- Cây gần thêm nhánh 3D; xem GDI+, cài lại. Dựng nền rừng 3840×120 median 215/261 ms. Gate 141 test (4 bỏ qua), Windows đạt.
- Lá rơi lật 3D, có hai mặt và gân; xem GDI+, kiểm 24 pha, cài lại. Rừng 3840×120 mask median/p95 19,13/43,15–18,74/40,58 ms. Gate 142 test (4 bỏ qua), Windows đạt. Gộp cỏ không cải thiện ổn định, đã bỏ.
- Núi tuyết thảo nguyên có sườn sáng/tối; xem GDI+, cài lại. Nền 3840×120 median 119,7/116,9 ms; gate 142 test (4 bỏ qua), Windows đạt.
- Voi có ngà 3D được vòi che, nếp vòi theo mặt và tai chuyển sáng; xem GDI+, kiểm vùng đệm, cài lại. Thảo nguyên p95 92,86–113,51 ms khi máy tải; gate 145 test (4 bỏ qua), Windows 2 test đạt.
- Mỏ và cánh mòng biển, choắt có chiều sâu, quay và cúi cùng đầu; xem GDI+, kiểm biên, cài lại. Bờ biển 3840×120 mask median trước/sau 28,06/28,28 và 28,34/28,19 ms; gate 147 test (4 bỏ qua), Windows đạt.
- Càng cua có lòng và ngón 3D, xoay cùng mai, sắp lớp theo độ sâu; mở rộng sprite, kiểm 300 tư thế. Gộp mặt kề đồng màu: 100 ảnh GDI+ giống pixel ở bốn tỷ lệ; vẽ riêng median 13,41 xuống 11,85 ms (100 mẫu, máy tải), cài lại. Hai lượt toàn cảnh dao động. Gate 150 test (5 bỏ qua), Windows 3 test đạt.
- Đuôi sáu loài ăn cỏ quay, lắc 3D; lưới vằn ngựa vằn mịn hơn. Xem GDI+ bốn góc, kiểm tư thế, cài lại. Thảo nguyên 3840×120 mask median trước/sau 8,88/9,40 và 8,78/9,57 ms (60 khung/lượt). Gate 151 test (5 bỏ qua), coverage 100%, Windows 3 test đạt.
- Hoa văn hươu cao cổ thành các mảng liên tục trên thân và cổ; gộp mặt kề cùng màu. Xem GDI+ nhiều góc; 52 ảnh gộp/trước gộp trùng pixel, cài lại. Thảo nguyên 3840×120 mask median 9,67/9,49 và 10,08/9,45 ms; p95 26,09/26,92 và 26,02/28,02 ms. Gate 153 test (6 bỏ qua), coverage 100%, Windows 4 test đạt.
- Bọt mép sóng bờ biển có nhiều mảng mờ; xem GDI+, cài lại. 3840×120 mask median/p95 trước/sau 11,90/26,83–12,08/27,76 ms (60 mẫu). Gate 153 test (6 bỏ qua), Windows 4 test, coverage 100%.
- Vỏ sò biển có bản lề, gờ tỏa và bóng; xem GDI+, cài lại.
- Núi đồng cỏ có sườn sáng tối dưới tuyết; xem GDI+, cài lại. PR #32 nháp; kiểm CI khi cập nhật.

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đệm chia theo cảnh, xóa cảnh cũ sau hòa tan. Kiểm Windows sáu chuyển cảnh, mask, giới hạn đệm; gate 135 test (3 bỏ qua). Sau hòa tan 3840×120 từ 95–144 xuống 3–4 ms; cần kiểm tương tác thật.
- Đảo xa chuyển sáng; xem GDI+, gate 135 test (3 bỏ qua). Vây cá: biển 1920×48 median 9,0–9,2/9,2–11,7 ms.
- Vây cá heo, cá mập chuyển sáng; xem GDI+, kiểm 13 góc. Gate 135 test (3 bỏ qua), coverage 100%; cần đo toàn cảnh.
- Phép chiếu thú tối ưu, 208 lưới giống chính xác; median 81–84 xuống 60–61 ms; gate 135 test (3 bỏ qua).
- Tối ưu dựng cỏ: 32 pha GDI+ giống pixel; Recorder median đồng cỏ 1,5–2,4 xuống 0,8–1,1 ms, thảo nguyên 2,2–2,7 xuống 1,0–1,5 ms; gate 135 test (3 bỏ qua).
- Thu đệm cỏ: 32 pha giống pixel, giảm 14,56 xuống 13,15 MB; thảo nguyên median/p95 40,6/136,3 xuống 35,4/110,1 ms khi máy tải thay đổi. Gate 135 test (3 bỏ qua).
- Bầu trời có tia nắng; gate 135 test, coverage 100%.
- Đồng bộ `origin/main`, giữ Actual Frequency. Windows 15 test widget và GDI+ đạt; gate 135 test (3 bỏ qua). PR #32 đã chuyển base sang main.
- Vây manta chuyển sáng; xem GDI+, gate 135 test (3 bỏ qua); cần đo lại hiệu năng khi máy ổn định.
- Biển có vệt sáng động; xem GDI+, gate 135 test (3 bỏ qua), coverage 100%; cần đo lại hiệu năng khi máy ổn định.
- Mai rùa có đốm theo góc, vây có gân và chuyển sáng; xem GDI+, gate 134 test (3 bỏ qua). Cần đo hiệu năng.
- Đồng cỏ có hoa, cây xa chuyển sáng; bỏ mã thú cũ. Gate 133 test (3 bỏ qua), GDI+ Windows đạt.
- Windows GDI+ kiểm lớp thú, lỗ khoét và màu biểu tượng qua sáu chuyển cảnh ở 900×48 và 1800×96; gate 132 test (3 bỏ qua Linux). Cần kiểm tương tác taskbar thật.
- Thêm sao biển có bóng và chuyển sắc trong nền biển tĩnh; xem preview GDI+, đã cài lại. Đo xen kẽ sứa trước/sau: median 37–38 ms, p95 102–106 ms khi máy tải cao; cần đo lại khi ổn định.
- Sứa có xúc tu theo chiều sâu; xem GDI+, kiểm 20 pha.
- Bướm phối cảnh; xem GDI+, kiểm 13 góc; cần đo lại hiệu năng đồng cỏ.
- Taskbar thực 3840×120 hiện biểu tượng và ô CPU/RAM; DevqNature có cờ layered, transparent, no-activate. Chưa thử click hay DPI khác.
- Cáo, sói, gấu, lợn rừng, báo săn đã dùng 3D ở cả hai hướng; xem ảnh GDI+, kiểm giới hạn và cài lại. Sư tử đã có bờm 3D và dùng mô hình quay ở mọi hướng; xem GDI+, gate 129 test (2 bỏ qua), đã cài lại.
- Đã chỉnh ô kính và thanh tải; thêm mô hình có phối cảnh cho nhiều loài, cây, rong, san hô và nấm. Thêm bọt biển, dừa và hoa rừng; đã cài và khởi động widget.
- Còn mở: các loài đã chuyển vẫn còn cách điệu; nhiều bộ phận và nền còn vector 2D. Cần tiếp tục chuyển đổi, tăng độ chân thật, xem preview kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
