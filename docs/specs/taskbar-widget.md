# Widget taskbar: CPU, RAM và hàng đợi devq

Một module duy nhất, `devqueue/widget.py`, chỉ dùng thư viện chuẩn (và `ctypes` trên Windows) và không import phần còn lại của gói `devqueue`. Vì vậy cùng một file chạy được bằng Python của Windows lẫn từ WSL. Lệnh người dùng: `python3 -m devqueue install|status|uninstall` (xem README). Repo này chỉ còn widget: daemon và hàng đợi `devq` đã bị gỡ, nên các cột RUN/WAIT/OUT chỉ có số liệu nếu máy vẫn cài một bản `devq` riêng; nếu không, chúng hiện `!` / `--` còn CPU và RAM vẫn chạy.

## Giao diện

- Ba ô chữ nhật bo góc nhỏ, có viền, cao 32 px (theo DPI), luôn nổi trên cùng, không chiếm focus. Chuột phải mở menu **Làm mới / Thoát**.
- Khi cảnh thiên nhiên đang phủ taskbar, ba ô **trong suốt, không viền, không kẻ ngăn** (nền alpha 1 để vẫn nhận chuột): nhãn (CPU, RAM, RUN, WAIT, OUT) và số xám ("0", "--") tô **xanh đậm theo màu nền taskbar** (`Panel.ink`), số liệu dùng bảng màu đậm của nền sáng (xanh lá, cam, đỏ, xanh dương), mọi chữ có quầng sáng mờ để đọc được trên cả cảnh tối; rãnh thanh tải sáng. Tắt cảnh (hay khi toàn màn hình) thì ô trở lại nền màu taskbar có viền.
- Vẽ bằng GDI+ trên cửa sổ trong suốt từng điểm ảnh, khai báo DPI từng màn hình nên chữ và cạnh sắc nét. Tiêu đề, số và thanh trong mọi cột đều căn giữa.
- Nền ô lấy mẫu màu taskbar thật ở mép trên taskbar, bên trái widget (không trúng biểu tượng ứng dụng); sáng/tối suy ra từ độ sáng của màu đó (dự phòng: giao diện hệ thống).
- Widget tự neo sát mép trái khay (`TrayNotifyWnd`); `offsetX` là khoảng hở thêm.
- Ô **CPU** và **RAM** theo dõi **Windows**, không phải WSL: CPU % toàn máy (`GetSystemTimes`), tiêu đề kèm xung nhịp hiện tại cao nhất của CPU (GHz, `CallNtPowerInformation`), RAM đã dùng/tổng G (`GlobalMemoryStatusEx`). Thanh dưới mỗi ô là mức tải; màu xanh lá < 60%, vàng < 85%, đỏ từ 85%. Hai ô này vẫn chạy khi WSL không phản hồi.
- Ô **hàng đợi** lấy từ WSL (devq), chia ba cột có đường kẻ ngăn, nhãn tiếng Anh cho ngắn:
  - **RUN**: số việc đang chạy trong hàng đợi (xanh dương).
  - **WAIT**: số việc đang chờ trong hàng đợi (cam).
  - **OUT**: số tiến trình đang chạy **ngoài** hàng đợi, từ `devq outside` (việc lọt khỏi devq, ví dụ chạy test trực tiếp). Cam nếu CPU của chúng dưới nửa tổng lõi WSL, đỏ từ nửa trở lên; thanh = CPU của chúng so với tổng lõi.
  - Cột 0 việc màu xám; thanh RUN/WAIT đầy dần tới 10 việc. Khi không đọc được WSL: RUN/WAIT hiện đỏ `!`, OUT hiện `--`.

## Cảnh thiên nhiên

Cả taskbar thành một cảnh thiên nhiên tràn viền: cá bơi, chim bay, thú chạy nhảy luồn qua các biểu tượng ứng dụng. Module riêng `devqueue/widget_nature.py` (cũng chỉ thư viện chuẩn + GDI+), widget nạp nó từ cùng thư mục; thiếu file hay lỗi khi tạo thì widget vẫn chạy như cũ.

- **Sáu cảnh**, đổi đúng mốc đồng hồ mỗi `natureMinutes` phút (mặc định 5), chuyển bằng hoà tan 2,5 giây:
  - **Dưới nước**: tia nắng xuyên nước, rong lượn, hải quỳ có cặp cá hề, cá đuôi gai xanh/vàng, cá thiên thần, đàn cá mòi, rùa biển, sứa, bọt khí; đàn cá heo nhấp nhô, cá mập vây đen, cá đuối manta vỗ vây, cá ngựa cạnh rong.
  - **Bờ biển**: sóng vỗ lên bãi cát (vệt bọt, cát ướt), mặt biển lấp lánh, dừa; cua bò ngang giơ càng, chim dẽ chạy và mổ, mòng biển đi bộ và bay, bồ nông liệng.
  - **Rừng**: tán lá khép kín, thân cây mờ dần trong sương, vệt nắng, lá rơi, nấm, dương xỉ; hươu (có con đực gạc), cáo, sói, lợn rừng, gấu nâu, thỏ và sóc nhảy, bướm, chim sẻ, cú.
  - **Bầu trời**: biển mây phía dưới, mây trôi hai lớp; đại bàng liệng, mòng biển, én, cò trắng, kền kền, bồ câu, vẹt đuôi dài, đàn ngỗng bay hình chữ V.
  - **Đồng cỏ**: núi tuyết, đồi, cỏ lay theo gió; ngựa (bốn màu lông) gặm cỏ, đi, kiệu, phi; đàn cừu, thỏ, bướm, cò, én, đàn chim nhỏ.
  - **Thảo nguyên**: chiều vàng, núi lửa đỉnh tuyết, cây keo tán dù, gò mối, cỏ vàng; ngựa vằn, linh dương (nhảy bật bốn chân), voi mẹ và voi con, hươu cao cổ (đi một bên), sư tử, báo săn (phi gập duỗi lưng), kền kền lượn.
- **Vẽ cho giống thật** trong 40–50 px chiều cao: hình vector mượt (đường cong Bézier qua các điểm), tô dải màu kiểu đổ bóng ngược (lưng tối, bụng sáng), sáng từ trên, bóng đổ dưới chân, vật xa nhỏ hơn và nhạt theo màu sương (phối cảnh không khí). Chuyển động theo con vật: cá quẫy đuôi và nghiêng theo hướng bơi; chim có cánh ba chiều (xương cánh tay, cẳng cánh, bàn cánh), vỗ xuống duỗi thẳng, vỗ lên gập ở khuỷu và cổ tay, bàn cánh trễ nhịp, thấy mặt trên/dưới cánh tuỳ góc nhìn, chim sẻ gập cánh bay nhấp nhô, chim lớn liệng; thú bốn chân có khung xương: dáng đi theo chuỗi ảnh Muybridge (đi bốn nhịp, kiệu chéo, đi một bên, phi nhỏ, phi nước đại, phi xoay của báo, nhảy bật), thời điểm đặt từng chân, quỹ đạo móng khi nhấc, khớp vai/hông lắc, thân nhấp nhô chúi ngóc, cổ gật theo bước, lưng gập duỗi khi phi; dáng chọn theo tốc độ (tăng tốc thì đi → kiệu → phi), đổi dáng có tư thế trung gian, pha bước tỉ lệ quãng đi nên móng không trượt; thỏ/sóc nhảy từng cú rồi nghỉ, mọi con quay mình mượt khi đổi hướng.
- **Nhẹ máy**: nền tĩnh mỗi cảnh vẽ một lần vào ảnh đệm; mỗi tư thế con vật (pha chuyển động đã lượng tử hoá, bóng đổ vẽ sẵn bên trong) vẽ một lần rồi tái dùng (`SpriteCache`, LRU giới hạn 48 MB điểm ảnh, xoá khi đổi cảnh). Thú cùng loài, cùng bộ lông, cùng tầng xa (z làm tròn 0,1) dùng chung ảnh đệm; lúc đổi dáng chỉ thêm một tư thế trung gian. Con vật không xoay thì chép thẳng ảnh đệm vào điểm ảnh nguyên (đường nhanh của GDI+); lỗ khoét biểu tượng là một đường GDI+ dựng sẵn mỗi lần chụp. Đo trên taskbar 3840×120 px (màn 250%): 3–6 ms/khung, widget ~20% một lõi (≈1% CPU toàn máy 20 luồng), 80–120 MB bộ nhớ ở 20 khung/giây; giảm `natureFps` nếu cần nhẹ hơn. Tạm ẩn khi có ứng dụng toàn màn hình.
- **Phủ cả taskbar, biểu tượng vẫn thật**: lớp phủ trong suốt từng điểm ảnh, bấm xuyên qua (`WS_EX_TRANSPARENT`), nằm trên taskbar và dưới widget. Mỗi 2 giây chụp riêng cửa sổ taskbar (`PrintWindow`, không dính lớp phủ hay widget), tìm các cụm biểu tượng (ứng dụng, khay, đồng hồ; khe hẹp gộp thành một cụm) rồi tách từng cụm (`cut_cluster`), **không có ô hay viền** nào quanh biểu tượng:
  - Mỗi cụm chia thành mảnh theo các cột liền nhau khác nền. Lớp trắng rất mờ (ô sáng khi rê chuột, viền ô ứng dụng đang mở) coi như nền.
  - Mảnh có màu (biểu tượng ứng dụng, chấm "đang chạy") được **khoét đúng hình**: phần lõi thành lỗ trong suốt để biểu tượng thật hiện qua và đổi trạng thái tức thì, mép chống răng cưa vẽ lại nửa trong suốt từ ảnh chụp.
  - Mảnh trắng/xám (chữ ENG, đồng hồ, ngày, wifi, loa, pin, mũi tên khay) không khoét mà **vẽ lại bằng màu xanh** (`ink_color`: chính màu nền taskbar nếu là xanh đậm, không thì xanh navy), độ phủ theo độ trắng, kèm quầng sáng mờ.
  - Cụm không đổi điểm ảnh thì dùng lại kết quả tách cũ, nên mỗi lần chụp chỉ tốn vài ms (lần đầu ~0,2 s).

  Con vật ở xa (z ≥ 0,25) lượn **sau** biểu tượng ứng dụng, con vật ở gần lướt **trước**; khay hệ thống và đồng hồ (các cụm bên phải widget) thì không con nào che. Không chụp được taskbar thì không phủ (không bao giờ che mất biểu tượng). Màu nền của ba ô số liệu lấy từ ảnh chụp này vì màu trên màn hình đã bị cảnh phủ.
- Chuột phải vào widget: **Đổi cảnh**, **Tắt/Bật cảnh thiên nhiên** (trong phiên chạy; tắt hẳn bằng `"nature": false`).
- Xem trước thiết kế không cần chạy widget (Windows): `python devqueue/widget_nature.py preview out.png --scene forest --width 1600 --height 200`.

## Dữ liệu và hành vi

- RUN, WAIT: `wsl.exe -d <distro> -- bash -lc "devq status --json"`. OUT: `devq outside --json --seconds 1 --threshold 10` (mất khoảng 1–2 giây nên chạy ở luồng nền riêng). Mọi nguồn lấy ở luồng nền mỗi `intervalSeconds` giây (mặc định 1) để giao diện không bị giật. `bash -lc` để có `devq` trong PATH.
- Widget **không đánh thức WSL**: trước mỗi lần lấy dữ liệu nó kiểm tra bằng `wsl.exe -l -q --running` và bỏ qua nếu distro đang tắt. Nhờ vậy `wsl --shutdown` và việc WSL tự tắt khi rảnh vẫn có tác dụng.
- Chỉ một bản widget chạy mỗi phiên đăng nhập (khoá `Local\DevqWidget`); bản thứ hai tự thoát.
- Cấu hình tuỳ chọn `config.json` cạnh file widget: `distro`, `command`, `intervalSeconds`, `size` (24–44), `offsetX`, `offsetY`, `nature` (bật cảnh thiên nhiên, mặc định `true`), `natureMinutes` (1–120, mặc định 5), `natureFps` (5–60, mặc định 20). Thiếu file thì dùng mặc định.

## Cài đặt

`python3 -m devqueue install [--start] [--reset-config]` (chạy từ WSL hoặc từ Python Windows) chép chính `widget.py` sang `%LOCALAPPDATA%\DevqWidget\taskbar_widget.py` (kèm `widget_nature.py` cạnh nó), tạo `config.json` mặc định nếu chưa có, và ghi khoá `HKCU\...\Run\DevqWidget` (chỉ tài khoản hiện tại, không cần admin). Chạy lại để cập nhật bản đã cài; `config.json` được giữ nguyên trừ khi có `--reset-config`. Nếu đang có widget chạy, lệnh đóng nó, chờ thoát hẳn rồi mở lại bản mới.
`status` xem trạng thái; `uninstall [--purge]` thoát widget, xoá khoá Run và (với `--purge`) cả thư mục cài.
Từ WSL, lệnh được chuyển cho `python.exe` của Windows (qua `wslpath -w` và interop) vì registry và taskbar nằm ở Windows; không có `python.exe` trong PATH thì lệnh báo lỗi rõ ràng.

## Kiểm thử

- `tests/test_widget.py`: đếm việc, màu, GHz, CPU/RAM, cột RUN/WAIT/OUT, cấu hình, gọi WSL và việc không đánh thức WSL.
- `tests/test_widget_nature.py`: lịch đổi cảnh, đo chỗ trống taskbar, hình học (Bézier, dải, động học chân), mô phỏng 60 giây mọi cảnh vẽ vào `Recorder` (lưu/khôi phục cân bằng, màu hợp lệ, khoá ảnh đệm băm được), hành vi từng loài, mọi loài thú × mọi dáng đi, mọi loài chim, và tách biểu tượng trên ảnh chụp tổng hợp (khoét lõi, mép mờ, bỏ ô sáng, chữ trắng thành xanh có quầng).
- `tests/test_widget_install.py`: cài/gỡ, lối vào `python -m devqueue` và chuyển lệnh sang Windows.
- Độ phủ nhánh 100% của gói `devqueue` vẫn giữ; phần cần Windows thật (cửa sổ GDI+, registry, `ctypes`) đánh dấu `# pragma: no cover` và chỉ kiểm bằng tay.

Chưa có: tooltip, sparkline.
