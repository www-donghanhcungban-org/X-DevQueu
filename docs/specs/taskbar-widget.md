# Widget taskbar: CPU và RAM

Một module duy nhất, `devqueue/widget.py`, chỉ dùng thư viện chuẩn (và `ctypes` trên Windows) và không import phần còn lại của gói `devqueue`. Vì vậy cùng một file chạy được bằng Python của Windows lẫn từ WSL. Lệnh người dùng: `python3 -m devqueue install|status|uninstall` (xem README). Repo này chỉ còn widget; ô hàng đợi RUN | WAIT | OUT đã bị gỡ cùng daemon `devq`, nên widget không còn gọi WSL.

## Giao diện

- Hai ô chữ nhật bo góc nhỏ, có viền, cao 32 px (theo DPI), luôn nổi trên cùng, không chiếm focus. Chuột phải mở menu **Làm mới / Đổi cảnh / Bật-tắt cảnh / Thoát**.
- Khi cảnh thiên nhiên đang phủ taskbar, hai ô là kính bán trong suốt với viền sáng và chuyển sắc tạo chiều sâu; cảnh vẫn hiện xuyên qua. Nhãn và giá trị chưa có dữ liệu dùng màu nền taskbar (`Panel.ink`); số liệu có màu theo mức tải, kèm quầng sáng và bóng tạo độ nổi. Tắt cảnh (hay khi toàn màn hình) thì ô trở lại nền màu taskbar có viền.
- Vẽ bằng GDI+ trên cửa sổ trong suốt từng điểm ảnh, khai báo DPI từng màn hình nên chữ và cạnh sắc nét. Tiêu đề, số và thanh trong mọi cột đều căn giữa.
- Ô có góc bo mềm, cạnh nổi và vệt sáng; nhãn CPU/RAM và số liệu in đậm có bóng. Chữ tự thu để không tràn khỏi ô. Thanh tải có đầu tròn và chuyển sắc; mức 0% để trống hoàn toàn.
- Nền ô lấy mẫu màu taskbar thật ở mép trên taskbar, bên trái widget (không trúng biểu tượng ứng dụng); sáng/tối suy ra từ độ sáng của màu đó (dự phòng: giao diện hệ thống).
- Widget tự neo sát mép trái khay (`TrayNotifyWnd`); `offsetX` là khoảng hở thêm.
- Ô **CPU** và **RAM** theo dõi **Windows**, không phải WSL: CPU % toàn máy (`GetSystemTimes`), tiêu đề kèm xung nhịp tổng hợp của Windows theo PDH `Actual Frequency` (GHz với hai số thập phân, trung bình trong khoảng lấy mẫu). Nếu không có `_Total`, dùng trung bình các bộ xử lý hợp lệ; nếu không có dữ liệu thì không hiện GHz. RAM đã dùng/tổng G làm tròn số nguyên (`GlobalMemoryStatusEx`). Chữ số và thanh tải cùng màu: xanh lá đến 70%, vàng trên 70% đến 80%, cam 🟠 (`#FF8C00`) trên 80% đến 90%, đỏ trên 90%.

- Ô **CPU** hiển thị GHz ở tiêu đề. Hàng dưới gồm mức tải, công suất gói CPU màu xanh dương và nhiệt độ. Nhiệt độ chuyển cam từ 80°C và đỏ từ 90°C theo giá trị hiển thị. Thanh bên dưới chỉ biểu thị mức tải CPU. Widget chỉ đọc số liệu, không điều chỉnh điện, xung hay quạt.
- Công suất lấy từ PDH `Energy Meter`, bộ đếm `Power` của `RAPL_Package0_PKG`, đổi mW sang W. Nhiệt độ lấy từ `EsifDeviceInformation` của Intel, kênh PCI kết thúc bằng `_0` trả về °C trên máy hỗ trợ. Thiếu dữ liệu nào thì ẩn riêng số đó. Các truy vấn chạy trong luồng nền bằng thư viện chuẩn của Python trên Windows.

## Cảnh thiên nhiên

Cả taskbar thành một cảnh thiên nhiên tràn viền: cá bơi, chim bay, thú chạy nhảy luồn qua các biểu tượng ứng dụng. Module riêng `devqueue/widget_nature.py` (cũng chỉ thư viện chuẩn + GDI+), widget nạp nó từ cùng thư mục; thiếu file hay lỗi khi tạo thì widget vẫn chạy như cũ.

- **Sáu cảnh**, đổi đúng mốc đồng hồ mỗi `natureMinutes` phút (mặc định 5), chuyển bằng hoà tan 2,5 giây:
  - **Dưới nước**: tia nắng xuyên nước, rong lượn, hải quỳ có cặp cá hề, cá đuôi gai xanh/vàng, cá thiên thần, đàn cá mòi, rùa biển, sứa, bọt khí; đàn cá heo nhấp nhô, cá mập vây đen, cá đuối manta vỗ vây, cá ngựa cạnh rong.
  - **Bờ biển**: sóng vỗ lên bãi cát (vệt bọt, cát ướt), mặt biển lấp lánh, dừa; cua bò ngang giơ càng, chim dẽ chạy và mổ, mòng biển đi bộ và bay, bồ nông liệng.
  - **Rừng**: tán lá khép kín, thân cây mờ dần trong sương, vệt nắng, lá rơi, nấm, dương xỉ; hươu (có con đực gạc), cáo, sói, lợn rừng, gấu nâu, thỏ và sóc nhảy, bướm, chim sẻ, cú.
  - **Bầu trời**: biển mây phía dưới, mây trôi hai lớp; đại bàng liệng, mòng biển, én, cò trắng, kền kền, bồ câu, vẹt đuôi dài, đàn ngỗng bay hình chữ V.
  - **Đồng cỏ**: núi tuyết, đồi, cỏ lay theo gió; ngựa (bốn màu lông) gặm cỏ, đi, kiệu, phi; đàn cừu, thỏ, bướm, cò, én, đàn chim nhỏ.
  - **Thảo nguyên**: chiều vàng, núi lửa đỉnh tuyết, cây keo tán dù, gò mối, cỏ vàng; ngựa vằn, linh dương (nhảy bật bốn chân), voi mẹ và voi con, hươu cao cổ (đi một bên), sư tử, báo săn (phi gập duỗi lưng), kền kền lượn.
- Thân cá nhỏ, cá heo, cá mập, cá ngựa, chim, cua, thỏ và thú bốn chân cùng mai rùa dùng lưới 3D có chiếu phối cảnh và ánh sáng theo mặt; nhiều đầu, vây rùa, chân chim và thú, đuôi thú, vòi voi, chân và càng cua cũng có khối 3D. Cánh bướm, vây đuôi cá và lá rong xoay trong không gian. Mũ sứa dùng nửa cầu 3D bán trong suốt; mũ nấm dùng mặt cầu 3D. Thân rong, xúc tu hải quỳ, san hô, thân dừa, cây keo và cây gần trong rừng là ống 3D; có thêm bọt biển, dừa và hoa dại. Một số bộ phận, hoa văn và nhiều đối tượng khác vẫn vẽ vector 2D: đây chưa phải chuyển đổi 3D toàn cảnh.
- Cá heo và cá mập dùng lưới thân, vây và đuôi cùng hệ chiếu ở mọi hướng; vây ngực có hai mặt, nghiêng theo nhịp bơi và xếp lớp theo chiều sâu. Vây đuôi có hai mặt và xoay theo tiếp tuyến thân: cá heo gập dọc, cá mập quẫy ngang; cá mập có khe mang và chót vây đen.
- Cá ngựa có vây lưng xoay quanh gốc trong không gian; các tia vây cùng chuyển động và đổi lớp trước hoặc sau thân.
- Sao biển nằm trên đáy cát có mặt nổi năm tay, cạnh dày và ánh sáng thay đổi theo hướng.
- Cua có cuống mắt dạng ống và nhãn cầu có thể tích; hai mắt đổi lớp với mai theo chiều sâu khi xoay.
- Dương xỉ nền rừng có các tàu lá cong với hai hàng lá chét chiếu theo chiều sâu; hình nằm trong lớp nền tĩnh được lưu đệm.
- Cá riêng lẻ dùng cùng lưới 3D ở mọi góc; phần sau thân uốn theo nhịp, đuôi nối theo tiếp tuyến với hai mặt và sống nổi, hoa văn và vây bám theo thân. Vây lưng, vây bụng và vây ngực có hai mặt với sống nổi, quay và uốn cùng thân. Đàn cá mòi cũng uốn trong phối cảnh với số mặt phù hợp kích thước nhỏ.
- Cá đuối manta dùng cùng mô hình thân và vây cho toàn bộ góc quay; vây chia hai đoạn vỗ lệch nhịp và được sắp theo độ sâu.
- Gấu, lợn rừng, cáo và sói dùng thân, đầu, đuôi và bốn chân phối cảnh ở mọi hướng; gấu có tai tròn, lợn rừng có nanh.
- Sư tử và báo săn dùng mô hình phối cảnh ở mọi hướng; sư tử có bờm, báo có đốm bám mặt lưới và vệt mặt.
- Hươu cao cổ có cổ dạng ống thuôn, đầu và cặp sừng theo cùng góc chiếu ở mọi hướng; hoa văn gắn theo các mặt lưới.
- Voi dùng thân, bốn chân, hai tai, vòi dạng ống và ngà theo cùng góc chiếu ở mọi hướng.
- Thỏ và sóc có bốn chân dạng ống quay cùng thân; đuôi sóc cong, có thể tích và lắc theo chiều sâu.
- Cừu có thân, đầu, tai, chân và các cụm lông sáng tối theo góc chiếu ở mọi hướng.
- Thỏ và sóc dùng cùng mô hình thân, cổ, tai, bốn chân và đuôi phối cảnh ở mọi góc, với đuôi xù của sóc và mặt trong tai thỏ.
- Mây động gồm các cụm có vị trí theo chiều sâu, chiếu phối cảnh và tô sáng/tối riêng; hình vẫn mang nét minh họa.
- Cá hề, cá đuôi gai xanh/vàng và cá thiên thần hoàng đế có hoa văn là vật liệu trên lưới thân; mắt được chiếu theo góc quay. Cá và đàn cá mòi dùng lưới hai mặt, loại mặt khuất và giữ độ dày khi nhìn chính diện ở mọi hướng. Cánh cá đuối dùng phép chiếu phối cảnh. Các phần khác của cá và các loài khác vẫn đang trong quá trình chuyển đổi.
- Gốc cánh chim nằm trong ngực, gần gốc cổ; cổ là ống thuôn, đầu là lưới elipsoid, đuôi có các mặt lông quanh sống nổi. Mắt và mảng mặt bám đầu và bị che theo góc nhìn; mắt cú hướng ra phía trước. Hai cánh giữ các khớp và chuyển động riêng khi vỗ và liệng. Chim bay dùng cùng camera phối cảnh cho thân, cánh, cổ, đầu, đuôi và chân ở mọi hướng; giữ mỏ và hoa văn chính theo loài.
- Ngựa, ngựa vằn, hươu và linh dương dùng thân theo tiết diện riêng, bốn chân, đầu và cổ cùng camera ở mọi hướng; bờm ngựa và ngựa vằn có hai mặt theo cổ, bờm ngựa vằn có vạch, bờm ngựa lay theo dáng chạy; sọc, gạc hươu và sừng linh dương theo hướng đầu.
- Cáo và sói có tư thế quay với mõm, tai và bốn chân theo camera, đuôi xù bám cùng quỹ đạo với tư thế nhìn ngang; hai góc nhìn ngang vẫn dùng hình cũ.
- Mòng biển và chim dẽ đi trên cát dùng thân, hai cánh gập có sống nổi và đổi lớp, đầu, mỏ, hai chân dạng ống 3D và ngón có độ dày theo phối cảnh ở mọi hướng; giữ nhịp chạy và động tác mổ.
- Rùa biển dùng mai, đầu và mỏ dạng lưới, hai mắt và bốn vây trong cùng phép chiếu ở mọi hướng; vây có hai mặt với sống nổi và mặt khuất được loại theo camera. Miệng, lỗ mũi và các đường ráp mai bám theo mặt cong và bị khuất theo góc nhìn.
- **Vẽ cho giống thật** trong 40–50 px chiều cao: hình vector mượt (đường cong Bézier qua các điểm), tô dải màu kiểu đổ bóng ngược (lưng tối, bụng sáng), sáng từ trên, bóng đổ dưới chân, vật xa nhỏ hơn và nhạt theo màu sương (phối cảnh không khí). Chuyển động theo con vật: cá quẫy đuôi và nghiêng theo hướng bơi; chim có cánh ba chiều (xương cánh tay, cẳng cánh, bàn cánh), vỗ xuống duỗi thẳng, vỗ lên gập ở khuỷu và cổ tay, bàn cánh trễ nhịp, thấy mặt trên/dưới cánh tuỳ góc nhìn, chim sẻ gập cánh bay nhấp nhô, chim lớn liệng; thú bốn chân có khung xương: dáng đi theo chuỗi ảnh Muybridge (đi bốn nhịp, kiệu chéo, đi một bên, phi nhỏ, phi nước đại, phi xoay của báo, nhảy bật), thời điểm đặt từng chân, quỹ đạo móng khi nhấc, khớp vai/hông lắc, thân nhấp nhô chúi ngóc, cổ gật theo bước, lưng gập duỗi khi phi; dáng chọn theo tốc độ (tăng tốc thì đi → kiệu → phi), đổi dáng có tư thế trung gian, pha bước tỉ lệ quãng đi nên móng không trượt; thỏ/sóc nhảy từng cú rồi nghỉ, mọi con quay mình mượt khi đổi hướng.
- **Nhẹ máy**: nền tĩnh mỗi cảnh vẽ một lần vào ảnh đệm; mỗi tư thế con vật (pha chuyển động đã lượng tử hoá, bóng đổ vẽ sẵn bên trong) vẽ một lần rồi tái dùng (`SpriteCache`, LRU giới hạn 48 MB điểm ảnh; khi chuyển cảnh chỉ xoá ảnh của cảnh cũ, giữ ảnh của cảnh mới). Thú cùng loài, cùng bộ lông, cùng tầng xa (z làm tròn 0,1) dùng chung ảnh đệm; lúc đổi dáng chỉ thêm một tư thế trung gian. Con vật không xoay thì chép thẳng ảnh đệm vào điểm ảnh nguyên (đường nhanh của GDI+); lỗ khoét biểu tượng là một đường GDI+ dựng sẵn mỗi lần chụp. Chi phí phụ thuộc cảnh, kích thước và số tư thế chưa có trong đệm; giảm `natureFps` nếu cần nhẹ hơn. Tạm ẩn khi có ứng dụng toàn màn hình.
- Hải quỳ cùng màu và pha chia sẻ ảnh đệm trong cảnh. Cá cùng loài dùng chung khoá ảnh đệm nếu tư thế, kích thước và sương giống nhau; cá mòi trong đàn chia các mức kích thước và sáu pha để giảm số ảnh phải dựng khi bơi.
- Mặt ống san hô và lưới cong được vẽ theo độ sâu; mũ sứa vẽ từng mặt riêng theo thứ tự để lớp bán trong suốt chồng đúng. Chỉ lưới lồi không tự che mới gộp mặt cùng màu trên toàn bộ bề mặt.
- **Phủ cả taskbar, biểu tượng vẫn thật**: lớp phủ trong suốt từng điểm ảnh, bấm xuyên qua (`WS_EX_TRANSPARENT`), nằm trên taskbar và dưới widget. Mỗi 2 giây chụp riêng cửa sổ taskbar (`PrintWindow`, không dính lớp phủ hay widget), tìm các cụm biểu tượng (ứng dụng, khay, đồng hồ; khe hẹp gộp thành một cụm) rồi tách từng cụm (`cut_cluster`), **không có ô hay viền** nào quanh biểu tượng:
  - Mỗi cụm chia thành mảnh theo các cột liền nhau khác nền. Lớp trắng rất mờ (ô sáng khi rê chuột, viền ô ứng dụng đang mở) coi như nền.
  - Mảnh có màu (biểu tượng ứng dụng, chấm "đang chạy") được **khoét đúng hình**: phần lõi thành lỗ trong suốt để biểu tượng thật hiện qua và đổi trạng thái tức thì, mép chống răng cưa vẽ lại nửa trong suốt từ ảnh chụp.
  - Mảnh trắng/xám (chữ ENG, đồng hồ, ngày, wifi, loa, pin, mũi tên khay) không khoét mà **vẽ lại bằng màu xanh** (`ink_color`: chính màu nền taskbar nếu là xanh đậm, không thì xanh navy), độ phủ theo độ trắng, kèm quầng sáng mờ.
  - Cụm không đổi điểm ảnh thì dùng lại kết quả tách cũ, nên mỗi lần chụp chỉ tốn vài ms (lần đầu ~0,2 s).

  Con vật ở xa (z ≥ 0,25) lượn **sau** biểu tượng ứng dụng, con vật ở gần lướt **trước**; khay hệ thống và đồng hồ (các cụm bên phải widget) thì không con nào che. Không chụp được taskbar thì không phủ (không bao giờ che mất biểu tượng). Màu nền của ba ô số liệu lấy từ ảnh chụp này vì màu trên màn hình đã bị cảnh phủ.
- Chuột phải vào widget: **Đổi cảnh**, **Tắt/Bật cảnh thiên nhiên** (trong phiên chạy; tắt hẳn bằng `"nature": false`).
- Xem trước thiết kế không cần chạy widget (Windows): `python devqueue/widget_nature.py preview out.png --scene forest --width 1600 --height 200`.

## Dữ liệu và hành vi

- Mọi số liệu lấy ở luồng nền mỗi `intervalSeconds` giây (mặc định 1) để giao diện không bị giật; widget không gọi WSL.
- Chỉ một bản widget chạy mỗi phiên đăng nhập (khoá `Local\DevqWidget`); bản thứ hai tự thoát.
- Cấu hình tuỳ chọn `config.json` cạnh file widget: `intervalSeconds`, `size` (24–44), `offsetX`, `offsetY`, `nature` (bật cảnh thiên nhiên, mặc định `true`), `natureMinutes` (1–120, mặc định 5), `natureFps` (5–60, mặc định 20). Thiếu file thì dùng mặc định.

## Cài đặt

`python3 -m devqueue install [--start] [--reset-config]` (chạy từ WSL hoặc từ Python Windows) chép chính `widget.py` sang `%LOCALAPPDATA%\DevqWidget\taskbar_widget.py` (kèm `widget_nature.py` cạnh nó), tạo `config.json` mặc định nếu chưa có, và ghi khoá `HKCU\...\Run\DevqWidget` (chỉ tài khoản hiện tại, không cần admin). Chạy lại để cập nhật bản đã cài; `config.json` được giữ nguyên trừ khi có `--reset-config`. Nếu đang có widget chạy, lệnh đóng nó, chờ thoát hẳn rồi mở lại bản mới.
`status` xem trạng thái; `uninstall [--purge]` thoát widget, xoá khoá Run và (với `--purge`) cả thư mục cài.
Từ WSL, lệnh được chuyển cho `python.exe` của Windows (qua `wslpath -w` và interop) vì registry và taskbar nằm ở Windows; không có `python.exe` trong PATH thì lệnh báo lỗi rõ ràng.

## Kiểm thử

- `tests/test_widget.py`: màu, GHz, CPU/RAM, cấu hình và nạp module cảnh.
- `tests/test_widget_nature.py`: lịch đổi cảnh, đo chỗ trống taskbar, hình học (Bézier, dải, động học chân), mô phỏng 60 giây mọi cảnh vẽ vào `Recorder` (lưu/khôi phục cân bằng, màu hợp lệ, khoá ảnh đệm băm được), hành vi từng loài, mọi loài thú × mọi dáng đi, mọi loài chim, và tách biểu tượng trên ảnh chụp tổng hợp (khoét lõi, mép mờ, bỏ ô sáng, chữ trắng thành xanh có quầng).
- `tests/test_widget_install.py`: cài/gỡ, lối vào `python -m devqueue` và chuyển lệnh sang Windows.
- `tests/test_nature_windows.py`: trên Windows, dùng GDI+ kiểm lỗ khoét và màu biểu tượng vẽ lại qua cả sáu chuyển cảnh ở hai kích thước; kiểm thứ tự biểu tượng với con vật gần và xa bằng cảnh tổng hợp.
- Độ phủ nhánh 100% của gói `devqueue` vẫn giữ; phần cần Windows thật (cửa sổ GDI+, registry, `ctypes`) đánh dấu `# pragma: no cover` và chỉ kiểm bằng tay.

Chưa có: tooltip, sparkline.
