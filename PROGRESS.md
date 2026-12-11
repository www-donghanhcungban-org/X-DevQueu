# Bàn giao

## Ô CPU/RAM

- Đã làm nổi ô và chữ, chỉnh ngưỡng màu CPU/RAM; GHz đọc PDH `Actual Frequency`. Đã cài lại, thử đọc 3,93 GHz.
- Gate xanh: 113 test (2 bỏ qua), 15 test Windows đạt, coverage nhánh 100%; xem PNG GDI+ nhiều kích thước.

## Làm đẹp widget taskbar

- Râu bướm có tiết diện 3D và đổi lớp theo đầu; xem GDI+ 5 góc, 4 pha. Gate 193 test (6 bỏ qua).
- Chân và tay càng cua dựng trước phép chiếu, kiểm thứ tự trước/sau mai; xem GDI+ 5 góc, 3 bước. Gate 183 test (6 bỏ qua). Đo bờ biển dao động lớn, chưa kết luận hiệu năng; cần kiểm widget thực và DPI.
- Gốc hải quỳ có phản sáng mềm; xem GDI+ 12 pha. Cần kiểm cảnh thực và DPI.
- Lá rong có hai mặt và sống nổi quay theo dòng; xem GDI+ bốn pha, kiểm giới hạn sprite trong gate. Gate 181 test (6 bỏ qua), đã cài và chạy lại; cần xem trong cảnh thực ở các DPI.
- Ống bọt biển có thân thuôn 3D; xem GDI+, gate 181 test, đã cài lại. Cần kiểm cảnh thực và DPI.
- Đã cập nhật `main` local; mắt chim và đốm báo kiểm qua nhiều góc. Gate 181 test (6 bỏ qua), Windows 135 test đạt; cài lại.
- Voi có ngà, vòi và mắt 3D; xem GDI+ 5 góc, gate 198 test, Windows 1 test đạt; tải dao động.
- Mỏ và cánh mòng biển, choắt có chiều sâu, quay cùng đầu; xem GDI+, kiểm biên, cài lại. Gate 147 test (4 bỏ qua), Windows đạt.
- Càng cua có lòng và ngón 3D, kiểm 300 tư thế; 100 ảnh GDI+ giống pixel sau gộp mặt kề, cài lại.
- Sáu loài ăn cỏ có đuôi, mắt 3D; vằn mặt ngựa vằn bám đầu. Xem GDI+ 5 góc; gate 199 test, Windows 2 test đạt. Sprite chậm hơn; cảnh dao động.
- Hoa văn hươu cao cổ thành mảng liên tục trên thân và cổ; 52 ảnh GDI+ trước/sau gộp mặt trùng pixel, cài lại. Gate 153 test (6 bỏ qua), coverage 100%, Windows 4 test đạt.
- Chân thú dựng từ khớp 3D, vằn ngựa vằn bám ống. Xem GDI+ 13 loài × 5 góc; gate 201 test, Windows 2 test đạt; cài lại.
- Đuôi sư tử, báo, cáo, sói, lợn rừng và voi có 3D; xem GDI+, cài lại.
- Tai thú rừng đổi lớp theo góc quay; xem GDI+ 6 loài × 5 góc, cài lại. Cần kiểm widget thực và DPI.
- Thỏ, sóc có chân, đuôi, mắt, mũi 3D; xem GDI+ 5 góc, 2 tư thế. Gate 196 test, Windows 3 test đạt.
- Cá ngựa có vây, gai, gờ thân 3D và mắt bám mặt đầu; xem GDI+ 5 góc, 4 pha. Hiệu năng dao động.
- Đuôi manta có thể tích, xem GDI+ 5 góc, 4 pha và cảnh 4K; Windows 2 test, gate 190 test đạt. Gộp toàn bộ mặt làm khác pixel ở 104 tư thế, đã bỏ tối ưu đó.
- Sao biển có mặt nổi, gờ năm tay và cạnh dày; xem GDI+ nhiều góc, preview biển 1920×48, cài lại. Dựng nền median 221–225 → 235–240 ms (6 mẫu/lượt).
- Vây rùa xếp lớp, đuôi có thể tích, mắt bám mặt đầu; xem GDI+ 5 góc × 4 pha. Gate 191 test, Windows 2 test đạt. Sprite chậm hơn; thử gộp mặt chưa nhanh hơn, đã hoàn tác.
- Chân mòng biển, chim dẽ đi bộ là ống 3D; xem GDI+ 5 góc, hai tư thế, cài lại. Gate 169 test, Windows 127 test đạt; hiệu năng cảnh dao động.
- Vây ngực cá heo, cá mập có hai mặt, xếp lớp theo chiều sâu; xem GDI+, cài lại.
- Đuôi cá heo, cá mập có hai mặt theo sống thân; xem GDI+ 5 góc, hai pha, cài lại. Gate 171 test, Windows 129 test đạt.
- Cá nhỏ và cá mòi uốn thân 3D; đuôi, vây và hoa văn theo thân. Xem GDI+ 5 góc, hai pha; gate 172 test, Windows 130 test đạt. Lưới tối ưu 200 mẫu trùng chính xác.
- Taskbar thật 3840×120 DPI 240: lớp phủ đúng khung, 15 điểm dò không trúng; mask qua sáu chuyển cảnh đạt 234 phép kiểm. Chưa bấm thật hoặc thử DPI khác.
- Vây ngực cá có hai phía, vây xa bị thân che và vây gần nổi trên thân; xem GDI+ 5 góc, 2 pha, cài lại. Gate 173 test (6 bỏ qua), coverage 100%, Windows 131 test đạt.
- Sứa có xúc tu liên tục, cấu trúc trong chuông có chiều sâu. Xem GDI+ 20 pha; gate 174 test, Windows 132 test đạt.
- Vỏ sò nền biển có mặt lồi, gờ 3D và nhiều góc đặt; xem GDI+ 5 góc, cài lại. Gate 175 test (6 bỏ qua), Windows 133 test đạt.
- Đuôi cá có hai mặt; xem GDI+ 5 góc, 2 pha. Gate 176 test, Windows 134 test đạt; cài lại.
- Hải quỳ có 14 xúc tu ống 3D, xếp lớp và lắc theo dòng; xem GDI+ 12 pha, cài lại. Gate 177 test, Windows 135 test đạt.
- Hải quỳ cùng màu chia sẻ ảnh đệm; 48 khung trùng pixel, 66 → 22 ảnh đệm. Tốc độ 4K chưa rõ; gate 178 test đạt.
- Cánh chim bờ biển có sống nổi và đổi lớp; xem GDI+ 2 loài × 5 góc × 2 tư thế. Hiệu năng dao động; gate 179 test, Windows 137 test đạt; cài lại.
- Mặt thân thú mịn hơn; dải linh dương không lan lên cổ. Gate 200 test, Windows 2 test đạt. Sprite chậm hơn; hiệu năng cảnh dao động, hai tối ưu chậm hơn đã bỏ.
- Chân cò bay có khối 3D, xếp trước/sau thân; xem GDI+ 5 góc, 2 pha. Gate 199 test, Windows 3 test đạt; cài lại.
- Gạc hươu, sừng linh dương có khối 3D; xem GDI+ 5 góc, 2 tư thế, kiểm biên 80 tư thế; gate 199 test (6 bỏ qua), Windows 3 test đạt; cài lại.
- Nhánh phụ cây keo có mặt 3D; xem cảnh GDI+, gate 199 test (6 bỏ qua), Windows 4 test đạt; đã cài lại. PR #32 nháp.
- Móng thú ăn cỏ có bề rộng và quay theo chân 3D; xem GDI+ 6 loài × 5 góc, gate 202 test (6 bỏ qua), Windows 2 test đạt; cài và chạy lại widget. Chưa đánh giá hiệu năng hay DPI khác.
- Rễ tiền cảnh rừng có hai ống thuôn nổi; xem GDI+ toàn cảnh và phóng lớn. Dựng nền 1920×100 median 153–155 → 189–193 ms; gate 204 test, Windows 6 test đạt.
- Đầu nhánh san hô có thể tích tròn; xem GDI+ phóng lớn và cảnh 1920×48. Dựng nền biển 1920×100 median 126,26–126,79 → 188,71–190,90 ms (5 mẫu/lượt); gate 205 test, coverage 100%, Windows 6 test đạt. Cần đánh giá tốc độ và DPI khác.
- Gộp đa giác kín vào một lệnh GDI+, hình khác dùng đường cũ; ảnh thử 48 khung sáu cảnh trùng pixel và test fill/stroke/clip Windows đạt. ABBA 12 khung 1920×48 xóa cache: median savanna 450–577 → 392–439 ms, rừng 193–195 → 164–165 ms. Tải cao, vẫn cần cải thiện tốc độ.
- Tính sẵn vĩ độ lưới thân thú: 320 lưới trùng chính xác; median 1,493–1,518 → 1,283–1,290 ms/lưới. Sprite median 18,21–18,74 → 17,66–17,83 ms; tải dao động.
- Bàn chân cáo, sói, gấu, sư tử, báo có khối quay theo camera; xem GDI+ 5 góc và kiểm biên tư thế. Sprite đệm lạnh median 17,82–17,91 → 19,95–21,32 ms; đệm 512 lưới khoảng 4,8 MiB. Cần kiểm cảnh thực và DPI.

- Mục tiêu: chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đệm chia theo cảnh, xóa cảnh cũ sau hòa tan; đã kiểm sáu chuyển cảnh. Taskbar thật 3840×120 DPI 240 hiển thị đúng, 15 điểm dò không bị chặn; chưa click thật hay thử DPI thật khác. GDI+ ngoài màn hình kiểm sáu cảnh ở 48, 72, 96, 120 px: điểm nội dung, vùng khoét và biểu tượng đạt.
- Thú rừng có mũi 3D, mắt bám mặt đầu; xem GDI+ 6 loài × 5 góc. Gate 194 test, Windows 2 test đạt; hiệu năng cảnh dao động.
- Còn mở: các loài còn cách điệu, nhiều bộ phận và nền còn vector 2D. Cần tiếp tục chuyển đổi, tăng độ chân thật và kiểm widget ở các DPI, nền và cảnh khác nhau.

Repo hiện chỉ giữ widget taskbar Windows. Bản `devq` cũ đã cài trên máy chưa gỡ; cần người xác nhận trước khi gỡ.
