# Bàn giao

## Ô CPU/RAM

- Đã làm nổi ô và chữ, chỉnh ngưỡng màu CPU/RAM; GHz đọc PDH `Actual Frequency`. Đã cài lại, thử đọc 3,93 GHz.
- Gate xanh: 113 test (2 bỏ qua), 15 test Windows đạt, coverage nhánh 100%; xem PNG GDI+ nhiều kích thước.

## Làm đẹp widget taskbar

- Râu bướm có tiết diện 3D và đổi lớp theo đầu; xem GDI+ 5 góc, 4 pha. Gate 193 test (6 bỏ qua).
- Chân và tay càng cua dựng trước phép chiếu, kiểm thứ tự trước/sau mai; xem GDI+ 5 góc, 3 bước. Gate 183 test (6 bỏ qua). Đo bờ biển dao động lớn, chưa kết luận hiệu năng; cần kiểm widget thực và DPI.
- Gốc hải quỳ có phản sáng mềm; xem GDI+ 12 pha. Cần kiểm cảnh thực và DPI.
- Lá rong có hai mặt và sống nổi quay theo dòng; xem GDI+ bốn pha, kiểm giới hạn sprite trong gate. Gate 181 test (6 bỏ qua), đã cài và chạy lại; cần xem trong cảnh thực ở các DPI.
- Ống bọt biển có thân thuôn gồm các mặt chiếu sáng, xem GDI+ phóng lớn ba chiều cao; gate 181 test (6 bỏ qua), đã cài và chạy lại. Cần xem trong cảnh thực và kiểm các DPI.
- Đã cập nhật `main` local; mắt chim và đốm báo kiểm qua nhiều góc. Gate 181 test (6 bỏ qua), Windows 135 test đạt; cài lại.
- Voi có ngà, vòi và mắt 3D; mắt còn thấy chính diện. Xem GDI+ 5 góc; gate 198 test, Windows 1 test đạt. Sprite median trước 26,26–26,50, sau 26,51–27,29 ms; tải dao động.
- Mỏ và cánh mòng biển, choắt có chiều sâu, quay cùng đầu; xem GDI+, kiểm biên, cài lại. Gate 147 test (4 bỏ qua), Windows đạt.
- Càng cua có lòng và ngón 3D, kiểm 300 tư thế; 100 ảnh GDI+ giống pixel sau gộp mặt kề, cài lại.
- Sáu loài ăn cỏ có đuôi, mắt 3D; vằn mặt ngựa vằn bám đầu. Xem GDI+ 5 góc; gate 199 test, Windows 2 test đạt. Sprite median trước 30,13–32,39, sau 36,14–36,19 ms; giảm mẫu không nhanh hơn. Cảnh: trước 102,17, sau 98,92–110,09 ms; p95 539–548 ms, chưa đủ kết luận.
- Hoa văn hươu cao cổ thành mảng liên tục trên thân và cổ; 52 ảnh GDI+ trước/sau gộp mặt trùng pixel, cài lại. Gate 153 test (6 bỏ qua), coverage 100%, Windows 4 test đạt.
- Chân thú được đổi kích thước theo phối cảnh và tô tối theo thứ tự che khuất; xem GDI+, cài lại. Gate 159 test (6 bỏ qua), Windows 4 test, coverage 100%.
- Đuôi sư tử, báo, cáo, sói, lợn rừng và voi có 3D; xem GDI+, cài lại.
- Tai thú rừng đổi lớp theo góc quay; xem GDI+ 6 loài × 5 góc, cài lại. Cần kiểm widget thực và DPI.
- Thỏ, sóc có chân, đuôi, mắt, mũi 3D; xem GDI+ 5 góc, 2 tư thế. Gate 196 test (6 bỏ qua), Windows 3 test đạt. Sprite median trước 11,12–11,17, sau 11,62–11,71 ms; cảnh rừng 1920×48 trước 22,18–24,58, sau 24,32–25,20 ms (tải dao động).
- Cá ngựa có vây, gai và gờ thân 3D; mõm xếp lớp, mắt bám mặt đầu. Xem GDI+ 5 góc, 4 pha; kiểm gờ qua góc chính diện. Đo sprite dao động, chưa kết luận hiệu năng.
- Đuôi manta có thể tích, xem GDI+ 5 góc, 4 pha và cảnh 4K; Windows 2 test, gate 190 test đạt. Sprite median trước 2,57–2,60, sau 3,11–3,13 ms; cảnh 4K median trước 63,69–70,09, sau 68,70–73,32 ms (tải cao). Gộp toàn bộ mặt làm khác pixel ở 104 tư thế, đã bỏ tối ưu đó.
- Sao biển có mặt nổi, gờ năm tay và cạnh dày; xem GDI+ nhiều góc, preview biển 1920×48, cài lại. Dựng nền median 221–225 → 235–240 ms (6 mẫu/lượt).
- Vây rùa xếp lớp, đuôi có thể tích, mắt bám mặt đầu; xem GDI+ 5 góc × 4 pha. Gate 191 test, 2 test Windows đạt. Sprite median trước 6,52–6,70, sau 7,53–7,61 ms; cảnh 4K trước 67,61–71,22, sau 67,18–72,52 ms, tải cao. Thử gộp mặt chưa nhanh hơn, đã hoàn tác.
- Chân mòng biển, chim dẽ đi bộ là ống 3D, ngón đổi kích thước theo chiều sâu; xem GDI+ 5 góc, hai tư thế, cài lại. Gate bản PR 169 test (6 bỏ qua), coverage 100%, Windows 127 test đạt. Bờ biển 1920×48 median 11,81–12,23 → 11,02–11,57 ms, p95 34,07–34,35 → 34,19–35,50 ms; lượt khác dao động lớn.
- Vây ngực cá heo, cá mập có hai mặt, xếp lớp theo chiều sâu; xem GDI+, cài lại.
- Đuôi cá heo, cá mập có hai mặt theo sống thân; xem GDI+ 5 góc, hai pha, cài lại. Gate 171 test, Windows 129 test đạt.
- Cá nhỏ và cá mòi uốn thân 3D; đuôi, vây và hoa văn theo thân. Xem GDI+ 5 góc, hai pha, cài lại. Gate 172 test (6 bỏ qua), Windows 130 test đạt. Lưới tối ưu 200 mẫu trùng chính xác; đệm 512 lưới khoảng 16 MiB.
- Taskbar thật 3840×120 DPI 240: lớp phủ đúng khung, 15 điểm dò không trúng; mask qua sáu chuyển cảnh đạt 234 phép kiểm. Chưa bấm thật hoặc thử DPI khác.
- Vây ngực cá có hai phía, vây xa bị thân che và vây gần nổi trên thân; xem GDI+ 5 góc, 2 pha, cài lại. Gate 173 test (6 bỏ qua), coverage 100%, Windows 131 test đạt.
- Xúc tu và thùy sứa lặp liên tục; bốn cấu trúc trong chuông đặt theo chiều sâu dưới lưới trong suốt. Xem GDI+ 20 pha, cài lại. Gate 174 test (6 bỏ qua), coverage 100%, Windows 132 test đạt.
- Vỏ sò nền biển có mặt lồi, gờ 3D và nhiều góc đặt; xem GDI+ 5 góc, cài lại. Gate 175 test (6 bỏ qua), Windows 133 test đạt.
- Đuôi cá có hai mặt và sống nổi theo tiếp tuyến thân; xem GDI+ 5 góc, 2 pha, cài lại. Gate 176 test, Windows 134 test đạt.
- Hải quỳ có 14 xúc tu ống 3D, xếp lớp và lắc theo dòng; xem GDI+ 12 pha, cài lại. Gate 177 test, Windows 135 test đạt.
- Hải quỳ cùng màu chia sẻ ảnh đệm theo cảnh; 48 khung GDI+ giống pixel, 6 hải quỳ/2 màu: 66 → 22 ảnh đệm. Thời gian 4K dao động lớn, chưa kết luận tốc độ. Gate 178 test (6 bỏ qua), coverage 100%, Windows 136 test đạt; cài lại.
- Hai cánh chim bờ biển có sống nổi, lông theo chiếu 3D và đổi lớp; xem GDI+ 2 loài × 5 góc × 2 tư thế. Bờ biển 1920×48: median 22,87–25,19 → 19,88–29,60 ms, p95 84,08–90,76 → 75,03–89,68 ms (90 khung/lượt; dao động). Gate 179 test (6 bỏ qua), coverage 100%, Windows 137 test đạt; cài lại.
- Chân cò bay có khối 3D, xếp trước/sau thân; xem GDI+ 5 góc, 2 pha. Gate 199 test (6 bỏ qua), Windows 3 test đạt; cài lại. Sprite median 5,24–5,31 → 6,12–6,17 ms; chưa đo cảnh.
- Gạc hươu, sừng linh dương có khối 3D; xem GDI+ 5 góc, 2 tư thế, kiểm biên 80 tư thế; gate 199 test (6 bỏ qua), Windows 3 test đạt; cài lại.
- Nhánh phụ cây keo có mặt 3D; xem cảnh GDI+, gate 199 test (6 bỏ qua), Windows 4 test đạt; đã cài lại. PR #32 nháp.

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đệm chia theo cảnh, xóa cảnh cũ sau hòa tan; kiểm Windows sáu chuyển cảnh và giới hạn đệm. Cần kiểm tương tác thật.
- Taskbar 3840×120 hiện biểu tượng, CPU/RAM; DevqNature trong suốt, không lấy focus. Chưa thử click hay DPI khác.
- Thú rừng có mũi 3D, mắt bám mặt đầu; xem GDI+ 6 loài × 5 góc. Gate 194 test, 2 test Windows đạt. Sprite median trước 24,03–24,21, sau 25,09–25,19 ms; cảnh rừng dao động. Đệm lát đầu không nhanh hơn, đã bỏ; 78 ảnh trùng pixel.
- Còn mở: các loài còn cách điệu, nhiều bộ phận và nền còn vector 2D. Cần tiếp tục chuyển đổi, tăng độ chân thật và kiểm widget ở các DPI, nền và cảnh khác nhau.

Repo hiện chỉ giữ widget taskbar Windows. Bản `devq` cũ đã cài trên máy chưa gỡ; cần người xác nhận trước khi gỡ.
