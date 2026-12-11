# Bàn giao

## Ô CPU/RAM

- Mục tiêu: làm nổi ô và chữ, RAM hiển thị số nguyên; CPU và RAM xanh lá đến 70%, vàng trên 70–80%, cam `#FF8C00` trên 80–90%, đỏ trên 90%.
- Đã thêm chiều sâu ô và chữ; GHz đọc PDH `Actual Frequency`. Đã cài lại; phép thử đọc 3,93 GHz.
- Gate xanh: 113 test (2 bỏ qua), 15 test Windows đạt, coverage nhánh 100%; xem PNG GDI+ nhiều kích thước.

## Làm đẹp widget taskbar

- Bọt biển có bóng, miệng nổi; dừa có lá chét 3D, mỏ chim có thể tích. Xem GDI+, cài lại; gate 137 test, Windows đạt.
- Cánh chim thêm lông, đổi sáng.
- Rong thêm lá; kiểm 20 pha, cài lại. Gate 139 test (3 bỏ qua), Windows đạt. Taskbar biển, bờ biển hiện biểu tượng, CPU/RAM; chưa kiểm DPI khác.
- Gộp nét bong bóng: 30 khung GDI+ giống pixel, đã cài; gate 141 test (4 bỏ qua), Windows đạt.
- Thùy sứa xoắn 3D; xem GDI+, kiểm 20 pha, cài lại. Gate 141 test (4 bỏ qua), Windows đạt.
- Cây gần thêm nhánh 3D; xem GDI+, cài lại. Gate 141 test (4 bỏ qua), Windows đạt.
- Lá rơi lật 3D, có hai mặt và gân; xem GDI+, kiểm 24 pha, cài lại. Gate 142 test (4 bỏ qua), Windows đạt.
- Núi tuyết có sườn sáng/tối; xem GDI+, cài lại.
- Voi có ngà 3D được vòi che, nếp vòi theo mặt và tai chuyển sáng; xem GDI+, kiểm vùng đệm, cài lại. Gate 145 test (4 bỏ qua), Windows đạt.
- Mỏ và cánh mòng biển, choắt có chiều sâu, quay cùng đầu; xem GDI+, kiểm biên, cài lại. Gate 147 test (4 bỏ qua), Windows đạt.
- Càng cua có lòng và ngón 3D, sắp lớp theo độ sâu; kiểm 300 tư thế. Gộp mặt kề: 100 ảnh GDI+ giống pixel; median 13,41 xuống 11,85 ms, cài lại. Gate 150 test (5 bỏ qua), Windows 3 test đạt.
- Đuôi sáu loài ăn cỏ lắc 3D; lưới vằn ngựa vằn mịn hơn. Xem GDI+, kiểm tư thế, cài lại. Gate 151 test (5 bỏ qua), coverage 100%, Windows đạt.
- Hoa văn hươu cao cổ thành mảng liên tục trên thân và cổ; 52 ảnh GDI+ trước/sau gộp mặt trùng pixel, cài lại. Gate 153 test (6 bỏ qua), coverage 100%, Windows 4 test đạt.
- Cá có mang, tia đuôi theo phép quay và chuyển sáng thân mịn hơn; xem GDI+ 12 tư thế, cài lại.
- Chân thú được đổi kích thước theo phối cảnh và tô tối theo thứ tự che khuất; xem GDI+, cài lại. Gate 159 test (6 bỏ qua), Windows 4 test, coverage 100%.
- Đuôi sư tử và báo là ống cong 3D; xem GDI+, cài lại.
- Đuôi cáo, sói lắc theo chiều sâu; đuôi lợn rừng thành ống 3D. Xem GDI+, cài lại.
- Đuôi voi có 3D theo bước và góc quay; xem GDI+, cài lại.
- Tai thú săn, thú rừng đổi lớp và hiện lòng tai theo góc quay; đã xem GDI+ 6 loài × 5 góc, cả đốm báo. Gate 161 test (6 bỏ qua), Windows nature 115 và GDI+ 4 test đạt; đã cài và chạy. Còn kiểm widget thực tế và DPI.
- Chân thỏ, sóc thành ống quay 3D; đuôi sóc cong và lắc theo chiều sâu. Xem GDI+, cài lại. Đo sprite lại bằng canvas đúng phiên bản: median 6,45–6,89 → 6,44–6,60 ms (3 mẫu/lượt), dao động lớn. Rừng 1920×48 median 23,44–24,06 → 22,36–22,96 ms, p95 160–175 → 167–168 ms.
- Vây lưng cá ngựa quay 3D, tia vây đổi lớp; xem GDI+ 5 góc, 4 pha, cài lại. Đo sprite lại bằng canvas đúng phiên bản: median 2,68–2,71 → 2,38–2,78 ms (3 mẫu/lượt), dao động lớn. Biển 1920×48 median 51,5–52,9 → 52,0–53,4 ms, p95 138–148 → 137–149 ms.
- Sao biển có mặt nổi, gờ năm tay và cạnh dày; xem GDI+ nhiều góc, preview biển 1920×48, cài lại. Gate 165 test (6 bỏ qua), coverage 100%, Windows 119 test cảnh và 4 GDI+ đạt. Dựng nền tĩnh median 221–225 → 235–240 ms (6 mẫu/lượt).
- Chim bay có đầu lưới elipsoid và cổ ống cùng camera; mắt dùng tọa độ chưa chiếu. Xem GDI+ 6 loài × 5 góc, preview trời 1920×48; cài lại. Gate 166 test (6 bỏ qua), coverage 100%, Windows 120 test cảnh và 4 GDI+ đạt. Cảnh trời median 9,58–10,61 → 9,44–10,18 ms, p95 49,69–50,82 → 50,62–52,94 ms.
- Vây rùa có hai mặt, sống nổi và loại mặt khuất; xem GDI+ 5 góc × 4 pha, cài lại. Gate 167 test (6 bỏ qua), coverage 100%, Windows 121 test cảnh và 4 GDI+ đạt. Sprite median 4,82–5,05 → 5,23–5,38 ms (4 mẫu/lượt).
- Đuôi chim bay có sống nổi, mặt lông và gân quay theo camera; xem GDI+ 6 loài × 5 góc, cài lại. Gate worktree 168 test (gồm test đốm báo), bản PR 167; mỗi bản bỏ qua 6 test, coverage 100%. Windows bản PR: 121 test cảnh và 4 GDI+ đạt. Trời 1920×48 median 5,87–6,82 → 5,77–6,57 ms, p95 30,0–33,12 → 31,29–33,75 ms.
- Mắt và mảng mặt chim bám elipsoid và bị che theo camera; mắt cú hướng trước. Xem GDI+ 6 loài × 5 góc, cài lại. Gate bản PR 168 test (6 bỏ qua), coverage 100%, Windows 126 test đạt; trời 1920×48 median 7,63–7,85 → 7,49–8,71 ms.
- PR #32 nháp.

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đệm chia theo cảnh, xóa cảnh cũ sau hòa tan; kiểm Windows sáu chuyển cảnh và giới hạn đệm. Gate 135 test (3 bỏ qua); cần kiểm tương tác thật.
- Vây cá heo, cá mập chuyển sáng; xem GDI+, kiểm 13 góc. Gate 135 test, coverage 100%.
- Phép chiếu thú tối ưu, 208 lưới giống chính xác; gate 135 test.
- Tối ưu dựng cỏ: 32 pha GDI+ giống pixel; gate 135 test (3 bỏ qua).
- Thu đệm cỏ: 32 pha giống pixel, giảm 14,56 xuống 13,15 MB. Gate 135 test (3 bỏ qua).
- Trời có tia nắng; gate 135 test, coverage 100%.
- Đồng bộ `origin/main`, giữ Actual Frequency; gate 135 test và Windows đạt. PR #32 nhắm main.
- Vây manta chuyển sáng; gate 135 test.
- Biển có vệt sáng động; gate 135 test.
- Mai rùa có đốm theo góc, vây có gân và chuyển sáng; gate 134 test.
- Đồng cỏ có hoa, cây xa chuyển sáng; gate 133 test, Windows đạt.
- Windows GDI+ kiểm lớp thú và biểu tượng qua sáu chuyển cảnh; gate 132 test. Cần kiểm tương tác taskbar thật.
- Thêm sao biển ở nền biển; đã cài lại.
- Taskbar 3840×120 hiện biểu tượng, CPU/RAM; DevqNature layered, transparent, no-activate. Chưa thử click hay DPI khác.
- Cáo, sói, gấu, lợn rừng, báo và sư tử đã dùng 3D cả hai hướng; xem GDI+, kiểm giới hạn, cài lại.
- Đã chỉnh ô kính và thanh tải; thêm mô hình có phối cảnh cho nhiều loài, cây, rong, san hô và nấm. Thêm bọt biển, dừa và hoa rừng; đã cài và khởi động widget.
- Còn mở: thay đổi đốm báo ban đầu chưa commit; các loài còn cách điệu, nhiều bộ phận và nền còn vector 2D. Cần tiếp tục chuyển đổi, tăng độ chân thật và kiểm widget ở các DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
