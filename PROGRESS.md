# Bàn giao

## Ô CPU/RAM

- Mục tiêu: làm nổi ô và chữ, RAM hiển thị số nguyên; CPU và RAM xanh lá đến 70%, vàng trên 70–80%, cam `#FF8C00` trên 80–90%, đỏ trên 90%.
- Đã thêm mép khối, thanh tải chuyển sáng/tối, nhãn đậm nổi, bóng chữ và tự thu font. GHz đọc PDH `Actual Frequency`, dùng `_Total` hoặc trung bình lõi hợp lệ nếu không có tổng, hiển thị hai chữ số thập phân: lấy max từng lõi trước đó thường làm tròn thành 2,5 GHz. Đã cài và khởi động lại, xác nhận cửa sổ tồn tại; bản cài đọc được 3,93 GHz trong phép thử.
- Kiểm tra: `bash scripts/gate.sh` xanh, 113 test đạt, 2 test Windows bỏ qua trên Bash; 15 test widget Windows đạt; coverage nhánh 100%; lint cục bộ chưa chạy vì thiếu ruff. Đã xem PNG cùng bộ vẽ GDI+ ở size 24/32/44 và `128/128G`. Computer Use không kết nối được native pipe nên chưa quan sát trực tiếp trên taskbar.

## Làm đẹp widget taskbar

- Mục tiêu: lần lượt chuyển các loài sang 3D chân thật, thêm cây cối và san hô, khởi động lại widget.
- Đã chỉnh ô kính và thanh tải; thêm mô hình có phối cảnh cho nhiều loài, cây, rong, san hô và nấm. Thêm bọt biển, dừa và hoa rừng; đã cài và khởi động widget.
- Cá heo và cá mập dùng mô hình 3D ở mọi hướng, với mõm cá heo, khe mang và chót vây cá mập; xem ảnh ba góc, kiểm giới hạn qua các pha bơi.
- Cá đuối manta dùng thân và vây xoay cùng hệ chiếu ở cả hai hướng và góc trung gian; cánh chia hai đoạn, sắp xếp theo độ sâu. Xem ảnh GDI+ ba góc và hai pha vây, chưa đạt chất ảnh thật.
- Gấu và lợn rừng có thân, đầu, bốn chân, đuôi và nanh/tai phù hợp loài khi quay; có lớp nền giảm đường hở ở các mặt thân, cổ và đầu của gấu, lợn rừng, cáo và sói. Đã xem ảnh GDI+ ba góc; hai tư thế nhìn ngang vẫn dùng cách vẽ cũ.
- Sư tử và báo săn quay phối cảnh với đầu và đuôi riêng, đốm bám lưới và vệt mặt báo. Đã xem ảnh GDI+ ba góc và kiểm các dáng bước, chạy và cúi; hai tư thế nhìn ngang vẫn dùng hình cũ.
- Hươu cao cổ quay với cổ ống thuôn theo trục, đầu, sừng, chân và hoa văn chiếu cùng góc; xem ảnh GDI+ ba góc và hai dáng, kiểm các dáng và giới hạn ảnh đệm. Hai tư thế nhìn ngang vẫn dùng hình cũ, hoa văn còn cách điệu.
- Voi quay với thân, đầu, bốn chân, hai tai, ngà tùy chọn và vòi uốn dạng ống theo cùng camera. Đã xem ảnh GDI+ ba góc, hai dáng và kiểm giới hạn qua tư thế bước và cúi; hai tư thế nhìn ngang vẫn dùng hình cũ.
- Cừu quay với thân, mặt tối, tai, chân và các cụm lông sáng tối theo góc nhìn; đã xem ảnh GDI+ ba góc và kiểm giới hạn qua các dáng. Hình vẫn cách điệu, hai tư thế nhìn ngang dùng hình cũ.
- Thỏ và sóc dùng một mô hình thân, cổ, tai, bốn chân và đuôi ở mọi góc; thêm mặt trong tai thỏ, dùng chung ảnh đệm cho các con cùng màu và tầng xa. Đã xem ảnh GDI+ ba góc và kiểm giới hạn khi nghỉ, nhảy; hình còn cách điệu.
- Mây động được sắp các cụm theo chiều sâu, chiếu phối cảnh và thêm sáng/tối riêng; ảnh GDI+ vẫn mang nét minh họa, chưa chân thật như mây thật. Kiểm tra ảnh đệm theo màu sáng/tối và giới hạn trên nhiều cảnh.
- Cá riêng lẻ dùng lưới 3D ở mọi góc, thêm vây ngực, vây bụng, đuôi theo loài và mõm cá đuôi gai vàng; đàn cá mòi dùng lưới ít mặt ở mọi góc. Đã xem ảnh ba góc và kiểm giới hạn suốt chu kỳ quẫy.
- Chim bay dùng mô hình phối cảnh ở mọi hướng, có gốc cánh sát ngực, đuôi theo loài, chân cò, mỏ và các dấu màu chính. Đã xem đại bàng, bồ nông, cò ba góc; kiểm vị trí vai và giới hạn sprite qua các dáng.
- Rùa biển dùng một mô hình ở mọi hướng, với đường ráp mai theo bề mặt cong; đã xem ba góc, hai pha vây và kiểm giới hạn sprite.
- Chim dẽ và mòng biển đi bộ dùng cùng mô hình ở mọi hướng, có hai chân và ngón; đã xem ba góc và kiểm các tư thế chạy, mổ.
- Ngựa, ngựa vằn, hươu và linh dương dùng mô hình phối cảnh ở mọi hướng; giữ bờm, sọc, gạc/sừng. Đã xem ảnh ba góc; các nét sọc chân gộp cho ảnh thử giống pixel trước đó.
- Kiểm tra: `bash scripts/gate.sh` xanh, 126 test đạt, 2 test Windows bị bỏ qua; coverage nhánh 100% theo lệnh CI; lint cục bộ bỏ qua vì chưa có ruff. Đã xem preview cả sáu cảnh và các góc quay của cá, cá heo, cá mập, cá đuối, rùa, chim, ngựa, hươu, linh dương, cáo, sói; có test giới hạn sprite, chân, vây và gạc/sừng. Computer Use không kết nối được native pipe nên chưa xác nhận trực quan trực tiếp trên taskbar.
- Python Windows chạy riêng 83 test cảnh đều đạt. Chạy toàn bộ test bằng Python Windows trước đó có 11 lỗi ở bộ test dọn nhánh vì script shell trong bản sao thử nghiệm có CRLF; cùng bộ test chạy qua Bash trong gate thì đạt. Không sửa script dọn nhánh ngoài phạm vi thay đổi cảnh.
- Hiệu năng: các phép đo đơn 3840×120 không mask; rừng sau tối ưu thỏ/sóc 198/15/45 ms, trời sau đổi mây 143/17/68 ms, biển sau đổi cá 402/45/94 ms (khung đầu/median/p95). Biển trước đổi cá 377/40/96 ms. Cần đo lại khi máy ổn định và kiểm mask/chuyển cảnh; lịch sử số đo khác có trong Git.
- Đo thảo nguyên 1920×48 trước/sau thú móng guốc: 574/111/353 ms và 590/116/376 ms (khung đầu/median/p95), máy tải cao; cần tối ưu và đo lại, chưa gồm mask.
- Đo trời trước/sau chuyển chim bay, tối ưu vùng đệm và chia sẻ ảnh: 171/17/77 ms và 159/26/74 ms cùng điều kiện; median tăng, p95 gần tương đương. Phép đo đơn không gồm mask.
- Thu hẹp ảnh đệm chim ở hai góc ngang và gộp nét lông: ảnh thử GDI+ của đại bàng, bồ nông, cò không khác pixel; kiểm 16 pha, 5 mức liệng, 2 góc nhìn và 2 hướng. Một lượt đo trời trước/sau 154/26/90 ms và 183/22/62 ms (khung đầu/median/p95), không mask; kết quả phụ thuộc tải máy.
- Còn mở: thú lớn vẫn dùng hình cũ ở hai hướng nhìn ngang; các loài khác vẫn quay bằng co ngang/lật, nhiều bộ phận và nền còn vector 2D, hình còn cách điệu. Cần tiếp tục chuyển đổi, tăng độ chân thật, xem preview kích thước taskbar thật và kiểm widget ở các mức DPI, nền và cảnh khác nhau.

Mục tiêu: repo chỉ giữ widget taskbar Windows (theo yêu cầu "xoá hết, chỉ giữ lại widget").

Đã làm (nhánh `chore/chi-giu-widget`): xoá daemon/hàng đợi/shim/hook/dashboard, installer, script phát hành, test và docs liên quan; bỏ job `kernel-enforcement` và `release` khỏi `tests.yml` (script của chúng đã xoá); bỏ mục menu "Tắt điều phối" khỏi widget; lối vào mới `python3 -m devqueue install|status|uninstall`.

Kết quả kiểm: 96 test, coverage nhánh 100%, `bash scripts/gate.sh` xanh.

Còn mở:
- PR đổi workflow cần reviewer độc lập ở đúng commit sẽ merge (docs/git-merge.md).
- Cột RUN/WAIT/OUT của widget vô dụng nếu không còn `devq`; quyết định bỏ hay giữ.
- Bản `devq` đã cài trên máy (`~/.local/share/devqueue`, daemon `serve`, shim auto trong `.bashrc`) chưa gỡ; cần người xác nhận.
