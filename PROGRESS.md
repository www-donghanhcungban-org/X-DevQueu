# Bàn giao

## Ô CPU/RAM

- Đã làm nổi ô và chữ, chỉnh ngưỡng màu CPU/RAM; GHz đọc PDH `Actual Frequency`. Đã cài lại, thử đọc 3,93 GHz.
- Gate xanh: 113 test (2 bỏ qua), 15 test Windows đạt, coverage nhánh 100%; xem PNG GDI+ nhiều kích thước.

## Làm đẹp widget taskbar

- Chân và tay càng cua dựng trước phép chiếu, kiểm thứ tự trước/sau mai; xem GDI+ 5 góc, 3 bước. Gate 183 test (6 bỏ qua). Đo bờ biển dao động lớn, chưa kết luận hiệu năng; cần kiểm widget thực và DPI.
- Gốc hải quỳ có phản sáng mềm; xem GDI+ 12 pha. Cần kiểm cảnh thực và DPI.
- Lá rong có hai mặt và sống nổi quay theo dòng; xem GDI+ bốn pha, kiểm giới hạn sprite trong gate. Gate 181 test (6 bỏ qua), đã cài và chạy lại; cần xem trong cảnh thực ở các DPI.
- Ống bọt biển có thân thuôn gồm các mặt chiếu sáng, xem GDI+ phóng lớn ba chiều cao; gate 181 test (6 bỏ qua), đã cài và chạy lại. Cần xem trong cảnh thực và kiểm các DPI.
- Đã fetch và cập nhật `main` local tới `origin/main`; nhánh 3D đã chứa commit này. Giữ các thay đổi chưa commit về đốm báo và mắt chim; thêm kiểm tra mắt bị che/cắt khi quay. Gate 181 test (6 bỏ qua), `git diff --check` đạt; 135 test thiên nhiên trên Windows đạt. Đã cài và chạy lại widget; xem ảnh GDI+ hai loài chim, hai tư thế và năm góc, cùng báo ở năm góc. Cần kiểm widget thực tế ở các DPI và tiếp tục chuyển các chi tiết 2D sang 3D trước khi kết luận hoàn tất.
- Voi có ngà 3D được vòi che, nếp vòi theo mặt và tai chuyển sáng; xem GDI+, kiểm vùng đệm, cài lại. Gate 145 test (4 bỏ qua), Windows đạt.
- Mỏ và cánh mòng biển, choắt có chiều sâu, quay cùng đầu; xem GDI+, kiểm biên, cài lại. Gate 147 test (4 bỏ qua), Windows đạt.
- Càng cua có lòng và ngón 3D, kiểm 300 tư thế; 100 ảnh GDI+ giống pixel sau gộp mặt kề, cài lại.
- Đuôi sáu loài ăn cỏ lắc 3D; lưới vằn ngựa vằn mịn hơn. Xem GDI+, kiểm tư thế, cài lại. Gate 151 test (5 bỏ qua), coverage 100%, Windows đạt.
- Hoa văn hươu cao cổ thành mảng liên tục trên thân và cổ; 52 ảnh GDI+ trước/sau gộp mặt trùng pixel, cài lại. Gate 153 test (6 bỏ qua), coverage 100%, Windows 4 test đạt.
- Chân thú được đổi kích thước theo phối cảnh và tô tối theo thứ tự che khuất; xem GDI+, cài lại. Gate 159 test (6 bỏ qua), Windows 4 test, coverage 100%.
- Đuôi sư tử, báo, cáo, sói, lợn rừng và voi có 3D; xem GDI+, cài lại.
- Tai thú săn, thú rừng đổi lớp và hiện lòng tai theo góc quay; xem GDI+ 6 loài × 5 góc, cài lại. Còn kiểm widget thực tế và DPI.
- Chân thỏ, sóc thành ống 3D; đuôi sóc cong và lắc theo chiều sâu. Xem GDI+, cài lại.
- Cá ngựa có vây, gai và gờ thân 3D; mõm xếp lớp, mắt bám mặt đầu. Xem GDI+ 5 góc, 4 pha; kiểm gờ qua góc chính diện. Đo sprite dao động, chưa kết luận hiệu năng.
- Đuôi manta có thể tích, xem GDI+ 5 góc, 4 pha và cảnh 4K; Windows 2 test đạt, gate 190 test (6 bỏ qua). Sprite median trước 2,57–2,60, sau 3,11–3,13 ms (đệm nóng); cần theo dõi hiệu năng.
- Sao biển có mặt nổi, gờ năm tay và cạnh dày; xem GDI+ nhiều góc, preview biển 1920×48, cài lại. Dựng nền median 221–225 → 235–240 ms (6 mẫu/lượt).
- Vây rùa xếp lớp theo chiều sâu; mắt bám mặt đầu, cắt khi khuất và nhìn rõ hơn chính diện. Xem GDI+ 5 góc × 4 pha; gate 188 test (6 bỏ qua).
- Chân mòng biển, chim dẽ đi bộ là ống 3D, ngón đổi kích thước theo chiều sâu; xem GDI+ 5 góc, hai tư thế, cài lại. Gate bản PR 169 test (6 bỏ qua), coverage 100%, Windows 127 test đạt. Bờ biển 1920×48 median 11,81–12,23 → 11,02–11,57 ms, p95 34,07–34,35 → 34,19–35,50 ms; lượt khác dao động lớn.
- Vây ngực cá heo, cá mập có hai mặt, nghiêng theo nhịp, xếp lớp theo chiều sâu; xem GDI+ 5 góc, cài lại. Gate bản PR 170 test (6 bỏ qua), coverage 100%, Windows 128 test đạt. Biển 1920×48 median 12,87–13,36 → 12,20–12,72 ms, p95 32,30–34,32 → 31,37–37,59 ms.
- Đuôi cá heo, cá mập có hai mặt, xoay theo tiếp tuyến sống thân; xem GDI+ 5 góc, hai pha, cài lại. Gate bản PR 171 test (6 bỏ qua), coverage 100%, Windows 129 test đạt. Biển 1920×48 median 9,99–11,33 → 10,13–11,11 ms, p95 28,82–28,87 → 26,23–29,07 ms.
- Cá nhỏ và cá mòi uốn thân 3D; đuôi, vây và hoa văn theo thân. Xem GDI+ 5 góc, hai pha, cài lại. Gate 172 test (6 bỏ qua), Windows 130 test đạt. Lưới tối ưu 200 mẫu trùng chính xác; đệm 512 lưới khoảng 16 MiB.
- Taskbar thật 3840×120 DPI 240: lớp phủ đúng khung, 15 điểm dò không trúng; mask qua sáu chuyển cảnh đạt 234 phép kiểm. Chưa bấm thật hoặc thử DPI khác.
- Vây ngực cá có hai phía, vây xa bị thân che và vây gần nổi trên thân; xem GDI+ 5 góc, 2 pha, cài lại. Gate 173 test (6 bỏ qua), coverage 100%, Windows 131 test đạt.
- Xúc tu và thùy sứa lặp liên tục; bốn cấu trúc trong chuông đặt theo chiều sâu dưới lưới trong suốt. Xem GDI+ 20 pha, cài lại. Gate 174 test (6 bỏ qua), coverage 100%, Windows 132 test đạt.
- Vỏ sò nền biển có mặt lồi, gờ 3D và nhiều góc đặt; xem GDI+ 5 góc, cài lại. Dựng nền 1920×48: median 150,53–152,28 → 126,54–131,97 ms (6 mẫu/lượt; dao động). Gate 175 test (6 bỏ qua), coverage 100%, Windows 133 test đạt.
- Đuôi cá riêng lẻ có hai mặt và sống nổi theo tiếp tuyến thân; xem GDI+ 5 góc, 2 pha, cài lại. Biển 3840×120 không mask: median 33,78–36,10 → 33,18–35,25 ms, p95 65,56–85,11 → 68,48–77,68 ms (60 khung/lượt, tải dao động). Gate 176 test (6 bỏ qua), coverage 100%, Windows 134 test đạt.
- Hải quỳ có 14 xúc tu ống 3D, xếp lớp quanh gốc và lắc theo dòng nước; xem GDI+ 12 pha, cài lại. Gate 177 test (6 bỏ qua), coverage 100%, Windows 135 test đạt. Biển 3840×120 không mask: median 28,30–32,12 → 35,31–36,04 ms, p95 62,53–80,21 → 77,10–88,32 ms (60 khung/lượt; dao động).
- Hải quỳ cùng màu chia sẻ ảnh đệm theo cảnh; 48 khung GDI+ giống pixel, 6 hải quỳ/2 màu: 66 → 22 ảnh đệm. Thời gian 4K dao động lớn, chưa kết luận tốc độ. Gate 178 test (6 bỏ qua), coverage 100%, Windows 136 test đạt; cài lại.
- Hai cánh chim bờ biển có sống nổi, lông theo chiếu 3D và đổi lớp; xem GDI+ 2 loài × 5 góc × 2 tư thế. Bờ biển 1920×48: median 22,87–25,19 → 19,88–29,60 ms, p95 84,08–90,76 → 75,03–89,68 ms (90 khung/lượt; dao động). Gate 179 test (6 bỏ qua), coverage 100%, Windows 137 test đạt; cài lại.
- PR #32 nháp.

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đệm chia theo cảnh, xóa cảnh cũ sau hòa tan; kiểm Windows sáu chuyển cảnh và giới hạn đệm. Gate 135 test (3 bỏ qua); cần kiểm tương tác thật.
- Taskbar 3840×120 hiện biểu tượng, CPU/RAM; DevqNature layered, transparent, no-activate. Chưa thử click hay DPI khác.
- Thú rừng đã dùng 3D cả hai hướng; xem GDI+, kiểm giới hạn, cài lại.
- Còn mở: thay đổi đốm báo ban đầu chưa commit; các loài còn cách điệu, nhiều bộ phận và nền còn vector 2D. Cần tiếp tục chuyển đổi, tăng độ chân thật và kiểm widget ở các DPI, nền và cảnh khác nhau.

Repo hiện chỉ giữ widget taskbar Windows. Bản `devq` cũ đã cài trên máy chưa gỡ; cần người xác nhận trước khi gỡ.
