# Bàn giao

## Ô CPU/RAM

- Mục tiêu: làm nổi ô và chữ, RAM hiển thị số nguyên; CPU và RAM xanh lá đến 70%, vàng trên 70–80%, cam `#FF8C00` trên 80–90%, đỏ trên 90%.
- Đã thêm mép khối, thanh tải chuyển sáng/tối, nhãn đậm nổi, bóng chữ và tự thu font. GHz đọc PDH `Actual Frequency`, dùng `_Total` hoặc trung bình lõi hợp lệ nếu không có tổng, hiển thị hai chữ số thập phân: lấy max từng lõi trước đó thường làm tròn thành 2,5 GHz. Đã cài và khởi động lại, xác nhận cửa sổ tồn tại; bản cài đọc được 3,93 GHz trong phép thử.
- Kiểm tra: `bash scripts/gate.sh` xanh, 113 test đạt, 2 test Windows bỏ qua trên Bash; 15 test widget Windows đạt; coverage nhánh 100%; lint cục bộ chưa chạy vì thiếu ruff. Đã xem PNG cùng bộ vẽ GDI+ ở size 24/32/44 và `128/128G`. Computer Use không kết nối được native pipe nên chưa quan sát trực tiếp trên taskbar.

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đã chỉnh ô kính và thanh tải; tạo lưới thân nhiều loài, nhiều đầu, chân, đuôi, vòi voi, vây rùa, cánh bướm, thân rong, san hô, mũ nấm và thân cây có chiếu phối cảnh. Cá, rùa, chim bay, mòng biển/chim dẽ đi bộ, ngựa, ngựa vằn, hươu, linh dương, cáo và sói quay 3D ở tư thế trung gian; hươu/linh dương giữ gạc/sừng, cáo/sói có mõm, tai và đuôi riêng. Thêm san hô, bọt biển, dừa, hoa rừng và cây keo; cài và khởi động lại widget, xác nhận cửa sổ tồn tại.
- Cá heo và cá mập có thêm thân, vây và đuôi chiếu 3D khi quay, với hướng uốn đuôi riêng từng loài; hai tư thế nhìn ngang vẫn dùng hình cũ.
- Cá đuối manta dùng thân và vây xoay cùng hệ chiếu ở cả hai hướng và góc trung gian; cánh chia hai đoạn, sắp xếp theo độ sâu. Xem ảnh GDI+ ba góc và hai pha vây, chưa đạt chất ảnh thật.
- Gấu và lợn rừng có thân, đầu, bốn chân, đuôi và nanh/tai phù hợp loài khi quay; có lớp nền giảm đường hở ở các mặt thân, cổ và đầu của gấu, lợn rừng, cáo và sói. Đã xem ảnh GDI+ ba góc; hai tư thế nhìn ngang vẫn dùng cách vẽ cũ.
- Sư tử và báo săn quay phối cảnh với đầu và đuôi riêng, đốm bám lưới và vệt mặt báo. Đã xem ảnh GDI+ ba góc và kiểm các dáng bước, chạy và cúi; hai tư thế nhìn ngang vẫn dùng hình cũ.
- Hươu cao cổ quay với cổ ống thuôn theo trục, đầu, sừng, chân và hoa văn chiếu cùng góc; xem ảnh GDI+ ba góc và hai dáng, kiểm các dáng và giới hạn ảnh đệm. Hai tư thế nhìn ngang vẫn dùng hình cũ, hoa văn còn cách điệu.
- Voi quay với thân, đầu, bốn chân, hai tai, ngà tùy chọn và vòi uốn dạng ống theo cùng camera. Đã xem ảnh GDI+ ba góc, hai dáng và kiểm giới hạn qua tư thế bước và cúi; hai tư thế nhìn ngang vẫn dùng hình cũ.
- Cừu quay với thân, mặt tối, tai, chân và các cụm lông sáng tối theo góc nhìn; đã xem ảnh GDI+ ba góc và kiểm giới hạn qua các dáng. Hình vẫn cách điệu, hai tư thế nhìn ngang dùng hình cũ.
- Thỏ và sóc dùng một mô hình thân, cổ, tai, bốn chân và đuôi ở mọi góc; thêm mặt trong tai thỏ, dùng chung ảnh đệm cho các con cùng màu và tầng xa. Đã xem ảnh GDI+ ba góc và kiểm giới hạn khi nghỉ, nhảy; hình còn cách điệu.
- Mây động được sắp các cụm theo chiều sâu, chiếu phối cảnh và thêm sáng/tối riêng; ảnh GDI+ vẫn mang nét minh họa, chưa chân thật như mây thật. Kiểm tra ảnh đệm theo màu sáng/tối và giới hạn trên nhiều cảnh.
- Kiểm tra: `bash scripts/gate.sh` xanh, 120 test đạt, 2 test Windows bị bỏ qua; coverage nhánh 100% theo lệnh CI; lint cục bộ bỏ qua vì chưa có ruff. Đã xem preview cả sáu cảnh và các góc quay của cá, cá heo, cá mập, cá đuối, rùa, chim, ngựa, hươu, linh dương, cáo, sói; có test giới hạn sprite, chân, vây và gạc/sừng. Computer Use không kết nối được native pipe nên chưa xác nhận trực quan trực tiếp trên taskbar.
- Python Windows chạy riêng 78 test cảnh đều đạt. Chạy toàn bộ test bằng Python Windows trước đó có 11 lỗi ở bộ test dọn nhánh vì script shell trong bản sao thử nghiệm có CRLF; cùng bộ test chạy qua Bash trong gate thì đạt. Không sửa script dọn nhánh ngoài phạm vi thay đổi cảnh.
- Hiệu năng: một lượt đo 60 khung biển 3840×120 không có mask icon, ép rùa quay, khung đầu 146 ms, median 15 ms, p95 39 ms. Lượt bờ biển ép chim đi bộ quay là 127/15/62 ms trước khi thu nhỏ ảnh đệm chim; lượt rừng ép cáo/sói quay là 330/32/88 ms. Cần tiếp tục tối ưu và đo mask/chuyển cảnh.
- Một lượt đo cùng điều kiện, có một manta ép quay: khung đầu 133 ms, median 13 ms, p95 33 ms; đây không phải phép đo đầy đủ hiệu năng thực tế.
- Một lượt đo đồng cỏ 3840×120 không mask, bảy cừu ép quay: khung đầu 78 ms, median 15 ms, p95 53 ms; chưa đại diện hiệu năng taskbar thực tế.
- Một lượt đo rừng 3840×120 không mask: trước khi đổi góc nhìn ngang thỏ/sóc 141/15/43 ms (khung đầu/median/p95), sau khi đổi và chia sẻ ảnh đệm là 247/23/53 ms. Có chi phí khởi tạo và khung hình tăng, cần tối ưu và đo thêm ở kích thước, mask thực tế.
- Sau khi giảm mật độ lưới cho các phần nhỏ của thỏ/sóc và giữ lưới dày hơn ở đuôi sóc, một lượt đo cùng kịch bản là 198/15/45 ms. Đã xem lại ảnh ba góc; đây là phép đo đơn, chưa gồm mask và khung đầu vẫn chậm hơn bản trước.
- Một lượt đo trời 3840×120 không mask trước và sau thay đổi mây: 118/15/76 ms và 143/17/68 ms (khung đầu/median/p95); chỉ là phép đo đơn, chưa đại diện điều kiện thực tế.
- Còn mở: hai tư thế cá, chim và thú nhìn ngang vẫn dùng cách vẽ cũ; các loài khác vẫn quay bằng co ngang/lật, nhiều bộ phận và nền còn vector 2D, hình còn cách điệu. Cần tiếp tục mô hình riêng từng nhóm, chuyển các phần còn lại và chuyển động sang 3D, tăng độ chân thật, xem preview kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
