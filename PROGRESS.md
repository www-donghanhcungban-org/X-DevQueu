# Bàn giao

## Ô CPU/RAM

- Dải ghép, AC nhanh, DC cân bằng, US mặc định. Chưa bấm thử ENG ở 250%.
- Đã cài 200 ảnh tĩnh 3840 × 2400, 24 nhóm. Trộn 3 phút/ảnh, lưu vòng qua khởi động. Đã thử 3 vòng. Video tắt, taskbar xanh đen. Ảnh ở DevqWidget/vistas.

## Làm đẹp widget taskbar

- Râu bướm, chân và càng cua có khối 3D, đổi lớp; đã xem GDI+ nhiều góc và pha. Hiệu năng bờ biển dao động.
- Gốc hải quỳ phản sáng, lá rong hai mặt có sống nổi, ống bọt biển 3D; đã xem GDI+ và kiểm biên rong. Cần kiểm cảnh thực và DPI.
- Mắt chim và đốm báo đã kiểm qua nhiều góc; cài lại.
- Voi có ngà, vòi, mắt 3D; mỏ và cánh chim bờ biển có chiều sâu. Càng cua có lòng và ngón 3D; 100 ảnh GDI+ trùng sau gộp mặt kề. Sáu loài ăn cỏ có đuôi, mắt 3D và vằn mặt ngựa vằn bám đầu; tải dao động.
- Hoa văn hươu cao cổ liên tục; 52 ảnh GDI+ sau gộp mặt trùng pixel. Chân thú dựng từ khớp 3D, vằn bám ống; xem 13 loài × 5 góc.
- Đuôi thú săn, lợn rừng và voi có 3D; tai thú rừng đổi lớp. Thỏ, sóc có chân, đuôi, mắt, mũi 3D. Đã xem GDI+ nhiều góc; cần kiểm widget thực và DPI.
- Cá ngựa có vây, gai, gờ thân 3D và mắt bám đầu; đuôi manta có thể tích. Gộp toàn bộ mặt manta sai pixel ở 104 tư thế, đã bỏ.
- Sao biển có mặt nổi, gờ năm tay và cạnh dày; đã xem GDI+, cài lại. Dựng nền median 221–225 → 235–240 ms.
- Vây rùa xếp lớp, đuôi có thể tích; xem GDI+ nhiều góc và pha. Sprite chậm hơn; thử gộp mặt chưa nhanh hơn, đã hoàn tác.
- Chân mòng biển, chim dẽ đi bộ là ống 3D; xem GDI+ 5 góc, hai tư thế, cài lại. Gate 169 test, Windows 127 test đạt; hiệu năng cảnh dao động.
- Cá heo, cá mập, cá nhỏ và cá mòi có vây, thân 3D; lưới tối ưu 200 mẫu trùng. Sứa có xúc tu và cấu trúc trong chuông; vỏ sò có gờ, hải quỳ có 14 xúc tu ống. Mask sáu chuyển cảnh đạt 234 phép kiểm.
- Hải quỳ cùng màu chia sẻ ảnh đệm; 48 khung trùng pixel, 66 → 22 ảnh đệm. Tốc độ 4K chưa rõ; gate 178 test đạt.
- Cánh chim bờ biển có sống nổi, chân cò bay có khối 3D và đổi lớp; đã xem GDI+ nhiều góc. Thân thú mịn hơn, dải linh dương không lan lên cổ; sprite chậm hơn, hiệu năng cảnh dao động.
- Gạc hươu, sừng linh dương, móng thú ăn cỏ và nhánh phụ cây keo có khối 3D; đã xem GDI+ nhiều góc, kiểm biên 80 tư thế, cài lại.
- Rễ tiền cảnh có hai ống nổi; đầu nhánh san hô có khối tròn. Đã xem GDI+; dựng nền rừng 153–155 → 189–193 ms, nền biển 126–127 → 189–191 ms.
- Gộp đa giác GDI+; mảng tọa độ truyền trực tiếp. Ảnh thử sáu cảnh và fill/stroke/clip trùng pixel. ABBA 4K median savanna 396–413 → 369 ms, rừng 141–144 → 137 ms. Cắt biên sprite có ca lệch pixel và chậm khi đệm lạnh, chưa áp dụng.
- Tính sẵn vĩ độ lưới thân thú: 320 lưới trùng chính xác; median 1,493–1,518 → 1,283–1,290 ms/lưới.
- Bàn chân cáo, sói, gấu, sư tử, báo có khối quay theo camera; xem GDI+ 5 góc và kiểm biên tư thế. Sprite đệm lạnh median 17,82–17,91 → 19,95–21,32 ms; đệm 512 lưới khoảng 4,8 MiB. Cần kiểm cảnh thực và DPI.
- Tán keo có mặt cong 3D, giữ viền và trình tự ngẫu nhiên; xem GDI+ phóng lớn và cảnh 1920×48. Dựng nền 1920×48 median 127–132 → 155–166 ms; gate 210 test.
- Tìm tiết diện đầu bằng tìm kiếm nhị phân, giữ tìm tuần tự khi lát giảm hoặc NaN; 1.548 hình mắt và 528 đường vằn trùng kết quả. Median Windows 18,67–18,68 → 17,89–17,95 ms/sprite. Thử cache cọ GDI+ không có lợi ổn định, đã bỏ.
- Đồng hồ hoạt cảnh theo thời gian vẽ, chia bước ≤0,1 giây và hạn chế nhảy sau ngủ/ẩn. Thử 8 khung savanna 4K: 3,17 giây thực, mô phỏng cũ 0,75 giây, mới 3,17 giây; median vẽ 332 ms/khung. Gate 216 test, coverage 100%, Windows 9 test đạt. Vẫn cần giảm độ trễ vẽ.
- Sửa pha âm của đàn chim, dùng chung sprite khi chim lượn hoàn toàn và chiếu 3D cả bàn chân sau gấu. Gate 221 test (9 bỏ qua), 7 test GDI+ Windows đạt; đã xem preview rừng và cài lại widget.
- Vây lưng và bụng cá có hai mặt và sống nổi theo thân; xem GDI+ 4 loài × 5 góc. Gate 222 test (9 bỏ qua), coverage nhánh 100%, Windows 7 test đạt. Đo GDI+ cá hề nóng: median 2,58–2,84 → 3,17–3,38 ms/sprite; cần theo dõi tải cảnh thực.
- Chia sẻ mẫu mặt mắt cho hai phía và các góc: 832 hình học và 18 khung GDI+ sáu cảnh trùng; 1.200 mảng mắt 232–239 → 140 ms, nhưng tốc độ cảnh 4K còn dao động. Gate 223 test (9 bỏ qua), coverage 100%, Windows 7 test đạt.
- Cua có cuống mắt 3D và nhãn cầu đổi lớp với mai; xem GDI+ 5 góc, 2 tư thế, gộp mặt giữ nguyên 60 ảnh. Sprite nóng 7,96 → 9,35–9,48 ms. Gate 224 test (9 bỏ qua), coverage 100%, Windows 7 test đạt; cần theo dõi tải thực.
- Dương xỉ có tàu cong và lá chét 3D; xem GDI+ 5 hướng và cảnh rừng. Nền 1920×100 dựng 203–206 → 216–221 ms, 4K 350–362 → 376–405 ms; nền lưu đệm. Gate 225 test, coverage 100%, Windows 7 test đạt.
- Vây ngực cá có hai mặt và sống nổi theo thân; xem GDI+ 4 loài × 5 góc, kiểm xếp lớp. Sprite nóng 2,86–3,02 → 3,07–3,23 ms. Gate 225 test, coverage 100%, Windows 7 test đạt; cần theo dõi tải thực.
- Rùa có mỏ 3D, miệng và lỗ mũi theo mặt đầu; xem GDI+ 5 góc × 2 pha, kiểm che khuất. Sprite nóng 3,88–4,00 → 5,01–5,17 ms. Gate 226 test (9 bỏ qua), coverage 100%, Windows 7 test đạt.
- Gộp đường Bézier kín vào GDI+ một lần; 18 khung sáu cảnh và thử fill/stroke/clip trùng pixel. Cỏ thảo nguyên 4K 25,1–25,3 → 18,6–18,7 ms; toàn khung còn dao động ~300 ms. Gate 227 test (9 bỏ qua), coverage 100%, Windows 7 test đạt.
- Bờm ngựa và ngựa vằn có hai mặt theo cổ, bờm ngựa lay và bờm ngựa vằn có vạch; xem GDI+ 5 góc và cảnh 48 px. Sprite ngựa vằn nóng 15,89–16,30 → 17,26–17,64 ms. Gate 228 test (9 bỏ qua), coverage 100%, Windows 7 test đạt.
- Đệm phép pha màu tối đa 8.192 mục (~2,53 MiB trong phép thử); 15.000 phép và 18 khung GDI+ trùng. Thảo nguyên 4K 12 khung median 350–354 → 337–341 ms. Gate 229 test (9 bỏ qua), coverage 100%, Windows 7 test đạt; độ trễ còn cao.
- Gom tọa độ trước khi tạo mảng GDI+: 281 đường mặt thú 15,35–15,46 → 13,32–13,58 ms; 18 khung sáu cảnh trùng pixel. Gate 229 test (9 bỏ qua), coverage 100%, Windows 7 test đạt. Toàn cảnh 4K dao động, chưa chứng minh cải thiện nhịp.

- Mục tiêu: chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đệm chia theo cảnh, xóa cảnh cũ sau hòa tan; đã kiểm sáu chuyển cảnh. Taskbar thật 3840×120 DPI 240 hiển thị đúng, 15 điểm dò không bị chặn; chưa click thật hay thử DPI thật khác. GDI+ ngoài màn hình kiểm sáu cảnh ở 48, 72, 96, 120 px: điểm nội dung, vùng khoét và biểu tượng đạt.
- Thú rừng có mũi 3D, mắt bám mặt đầu; xem GDI+ 6 loài × 5 góc. Gate 194 test đạt.
- Còn mở: các loài còn cách điệu, nhiều bộ phận và nền còn vector 2D. Cần tiếp tục chuyển đổi, tăng độ chân thật và kiểm widget ở các DPI, nền và cảnh khác nhau.

Repo hiện chỉ giữ widget taskbar Windows. Bản `devq` cũ đã cài trên máy chưa gỡ; cần người xác nhận trước khi gỡ.
