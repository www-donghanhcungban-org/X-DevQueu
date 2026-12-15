# Widget taskbar: CPU và RAM

Module chính `devqueue/widget.py` chỉ dùng thư viện chuẩn (và `ctypes` trên Windows) và không import phần còn lại của gói `devqueue`. Vì vậy cùng một file chạy được bằng Python của Windows lẫn từ WSL. Lệnh người dùng: `python3 -m devqueue install|status|uninstall` (xem README). Repo này chỉ còn widget; ô hàng đợi RUN | WAIT | OUT đã bị gỡ cùng daemon `devq`, nên widget không còn gọi WSL.

## Giao diện

- Thanh bo góc nền chuyển sắc vẽ bằng GDI+ trên cửa sổ trong suốt, chiều cao mặc định 32 px trước khi nhân với tỉ lệ DPI. Chữ tự thu theo khoảng trống. Giao diện mặc định theo màu nền taskbar, dự phòng theo thiết lập hệ thống.
- Widget tìm khoảng trống gần khay hệ thống và tự thu phần số liệu từ 298 xuống 230 px khi cần. Nếu mọi khoảng đều quá hẹp hoặc không đo được, widget có thể che biểu tượng. Dùng `offsetX` để chỉnh vị trí.
- **Nhấp trái** để mở hoặc đóng bảng hiệu năng. Bảng tự đóng sau 30 giây. Mỗi hàng hiển thị lịch sử, hiện tại, trung bình và đỉnh của tối đa 60 mẫu trong bộ nhớ. Khoảng trống biểu thị dữ liệu thiếu, được bỏ qua khi tính trung bình và đỉnh. Dấu gạch ngang biểu thị giá trị chưa có.
- **Nhấp phải** để xem chi tiết, thu gọn, chọn giao diện theo Windows, đêm hoặc ban ngày, làm mới, đổi cảnh, bật/tắt cảnh hoặc thoát. Thay đổi giao diện và thu gọn chỉ ghi hai khóa tương ứng vào `config.json`. Nếu không ghi được, widget báo và vẫn áp dụng trong phiên hiện tại.
- **CPU** hiển thị tải toàn máy Windows từ `GetSystemTimes` và xung nhịp tổng hợp từ PDH `Actual Frequency`, đơn vị GHz. Nếu thiếu `_Total`, widget lấy trung bình các bộ xử lý có số liệu hợp lệ. Biểu đồ nhỏ dùng 30 mẫu tải gần nhất và đổi màu vàng trên 70%, cam trên 80%, đỏ trên 90%.
- **Công suất và nhiệt độ** nằm ở hai hàng giữa. Biểu tượng tia chớp chỉ công suất gói CPU từ PDH `Energy Meter`, bộ đếm `Power` của `RAPL_Package0_PKG` đổi mW sang W. Nhiệt kế dùng kênh PCI có đuôi `_0` trong `EsifDeviceInformation` trên máy Intel hỗ trợ. Số đo chuyển cam từ 80°C và đỏ từ 90°C theo số hiển thị. Cảm biến chỉ đọc số liệu. Nút nguồn giữ nguyên giới hạn công suất, xung và cài đặt quạt trong gói điện.
- **RAM** hiển thị dung lượng dùng/tổng của Windows từ `GlobalMemoryStatusEx`, làm tròn theo GiB. Thanh mức dùng chuyển cam trên 80%, đỏ trên 90%. Chế độ thu gọn giữ số liệu chính và ẩn biểu đồ nhỏ, phần trăm RAM và thanh mức dùng.

## Khay hệ thống

- `systemTray` mặc định bật, độc lập với cảnh nền. Khi nhận diện đúng mũi tên và bộ chọn bàn phím trên thanh tác vụ chính, widget đưa hai nút này sang đầu trái dải số liệu. Mã ngôn ngữ theo bàn phím của cửa sổ đang dùng. Hai nút gọi điều khiển tương ứng của Explorer qua UI Automation.
- Khi Windows hiện hoặc ẩn chuông thông báo, các cột số liệu co giãn để giữ mũi tên và mã bàn phím đứng yên. Nhấn và nhả phải trùng nút. Trong lúc Explorer đang xử lý hoặc trong 350 ms sau lần bấm đầu, widget bỏ qua lần bấm lặp lên hai nút này.
- Dải ghép dùng một ảnh nền, cao tối thiểu 40 px trước khi nhân DPI nếu đủ chỗ. Vùng Wi-Fi, loa, pin và đồng hồ cho chuột đi qua đến các nút gốc. Khi có thêm biểu tượng khay, thiếu chỗ hoặc dùng `offsetX` hay `offsetY` khác 0, hai phần có thể tách để tránh che nút khác. Không xác định được vị trí hoặc dữ liệu hết hạn thì widget để lộ các mục gốc. Lớp phủ tự biến mất khi thoát.
- [Mức sóng Wi-Fi](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/ns-wlanapi-wlan_realtime_connection_quality) biểu thị chất lượng liên kết. Widget không lấy tên mạng. Khi chỉ biết có kết nối, nhãn hiện Wi-Fi. [Âm lượng](https://learn.microsoft.com/en-us/windows/win32/api/endpointvolume/nn-endpointvolume-iaudioendpointvolume) lấy theo thiết bị phát mặc định. Mức 0% và tắt tiếng được phân biệt.
- [Trạng thái pin](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-system_power_status) phân biệt AC (đang cắm điện), Sạc, Đầy, Pin và Yếu (còn tối đa 20% khi dùng pin). Đồng hồ theo giờ máy, định dạng 24 giờ và ngày/tháng/năm.

## Điều khiển nguồn

- Trên taskbar, nút lá và tia sét chuyển giữa Tiết kiệm pin, Hiệu năng cao và Cân bằng. Nhấn lại nút đang chọn để về Cân bằng. Trên thẻ **Điều khiển**, nhấn thẻ chế độ sẽ chọn trực tiếp. Lỗi đọc hoặc ghi hiển thị ngay trên widget. Widget đọc lại nguồn trước và sau khi ghi để phát hiện việc cắm/rút sạc trong lúc nhấn.
- `autoPower` mặc định tắt ở bản cài mới. Khi bật, widget chọn Hiệu năng cao trên AC, Cân bằng trên DC khi bật công tắc, khởi động và đổi nguồn. Lựa chọn thủ công giữ nguyên giữa các lần đổi nguồn. Tắt tự động chỉ ngừng quy tắc của widget. Hai lựa chọn Windows theo từng nguồn được giữ nguyên.
- Dùng [API cho nguồn AC](https://learn.microsoft.com/en-us/windows/win32/api/powrprof/nf-powrprof-powersetuserconfiguredacpowermode) và [API cho pin](https://learn.microsoft.com/en-us/windows/win32/api/powrprof/nf-powrprof-powersetuserconfigureddcpowermode). Chế độ Tiết kiệm pin dùng Best Power Efficiency. Widget không sửa ngưỡng pin hoặc bật tắt trình Energy Saver riêng. Khi chọn Tiết kiệm pin hoặc hệ thống báo Energy Saver, hai lớp cảnh chạy tối đa 6 khung/giây. Tốc độ cấu hình vẫn được giữ.
- Windows có thể ưu tiên tín hiệu khác. Widget đọc lại lựa chọn và thử đọc chế độ có hiệu lực qua `PowerGetEffectiveOverlayScheme` nếu có. Chấm đỏ trên nút đã chọn báo khác biệt. Khi thiếu thông tin thực tế, widget chỉ thông báo lựa chọn đã lưu.

## Cảnh nền và Desktop

Nhấp phải rồi mở thẻ **Cảnh nền**. Bảng tự đóng sau 90 giây. Chọn ảnh để ghim hoặc chọn thời gian để luân phiên. Tên cảnh ghim, lịch, cài đặt từng lớp và ưu tiên biểu tượng được lưu khi thay đổi.

- `nature` và `natureDesktop` bật riêng từng lớp. `natureStill` và `desktopStill` giữ khung tĩnh. `natureOpacity` là độ phủ taskbar từ 35 đến 100%. `iconsFront` mặc định bật.
- `natureScene` nhận mã cảnh, `auto` (tất cả) hoặc `cinema` (chỉ ảnh 4K). `vistas/catalog.json` chứa 152 ảnh. Khi có `vistas/stills.json`, ứng dụng ưu tiên danh mục cá nhân này. Trình cài giữ tệp này khi cập nhật.
- `naturePlaylist` chứa mã ảnh cách nhau bằng dấu phẩy. Ứng dụng bỏ mã lặp và mã không tồn tại. Nếu danh sách trống, ứng dụng dùng toàn bộ ảnh trong danh mục đang hoạt động. `vistasFavorites` lưu riêng danh sách yêu thích.
- Khi phát tuần tự, chỉ số bằng số chu kỳ `natureMinutes` kể từ `natureEpoch` cộng `natureOffset`. Khi bật `natureShuffle` trong chế độ `cinema`, widget lưu thứ tự một vòng trong `natureOrder`, vị trí hiện tại trong `natureOffset` và thời điểm bắt đầu ảnh trong `natureEpoch`. Desktop và thư viện cùng đọc vị trí này.
- `Vistas.cs` là cửa sổ WPF. Trình cài biên dịch bằng .NET Framework, tạo lối tắt Start cho người dùng hiện tại, ghi đường dẫn Python và giữ cấu hình hiện hữu. `X-DevQueu.exe --verify` kiểm tra ảnh, tìm kiếm, yêu thích và lịch với cấu hình tạm. Ứng dụng lưu thay đổi bằng thay thế tệp, widget đọc lại các khóa phong cảnh. Đóng thư viện để dừng xem thử và giữ widget chạy.
- `widget_vistas.py` đọc JPEG 3840 × 2400 bằng GDI+, cắt theo tỉ lệ đích và dựng ở độ phân giải của lớp đích. Tệp `.small.jpg` 720 × 450 chỉ dành cho giao diện. `vistas.glsl` mô phỏng ánh sáng, tuyết, sao, gợn nước và chuyển cảnh 2,6 giây. `widget_fauna.py` tính quỹ đạo, `wildlife.glsl` dựng cánh, thân và vây có chiều sâu. Với 18 ảnh có động vật, chương trình còn dựng chuyển động cho chủ thể có sẵn trong ảnh. Thiếu OpenGL thì dùng ảnh nền tĩnh. Xem thử phát BGRA qua ống riêng ở 3840 × 2400.
- `widget_lake.py` và `lake.glsl` dựng địa hình, rừng, đổ bóng, mặt nước phản chiếu và ánh sáng qua WGL. Ba lựa chọn hồ dùng cùng địa hình. Cảnh hồ cần OpenGL 3.3 compatibility. Khi lỗi GPU, taskbar chuyển sang cảnh trời, bảng hiển thị lỗi và người dùng có thể chọn cảnh GDI+.
- `widget_desktop.py` chạy riêng, nhận tùy chọn qua stdin và kết thúc khi kênh đóng. Cửa sổ con được đặt dưới lớp biểu tượng của Explorer, không ghi đè tệp nền. Nếu thiếu lớp thích hợp, desktop chờ Explorer và thử lại. Tắt Desktop để gỡ lớp. Windows có thể thay đổi cách tổ chức Progman và WorkerW sau khi cập nhật.
- Desktop vẽ ở kích thước vùng nền Explorer. Khoảng mỗi giây, ứng dụng dò lớp cửa sổ tại lưới 9 × 6 để tạm dừng khi bị che. Một khe hở nhỏ có thể nằm giữa các điểm dò. Khi dùng pin, desktop giới hạn 6 khung/giây. Khi cắm sạc, ba mức cho hồ và ảnh 4K là 8, 16 và 24 khung/giây, các cảnh GDI+ giới hạn 8 khung/giây trên desktop. Đây là trần tốc độ, nhịp thực phụ thuộc GPU và độ phân giải.

## Chuyển động động vật trong ảnh 4K

- `widget_pose.py` đặt khớp theo bố cục 720 × 450. Đây là hệ tọa độ thiết kế. Mỗi khớp điều khiển một vùng có độ sâu và chuyển động theo thời gian. Mỗi con trong sáu con ngỗng có nhịp cánh riêng. Đàn cá dùng 50 tâm chuyển động trên cùng bề mặt và một lớp chuyển động xa.
- `relief.glsl` dựng lưới chiếu phối cảnh. Màu lông, da và vảy được lấy từ JPEG 3840 × 2400. Bộ dựng tách cảnh phía sau bằng mặt nạ, ước tính phần bị che từ các mức ảnh nền lân cận và giữ riêng vùng con vật để các mô hình cá nhỏ đi phía sau. Chế độ tĩnh bỏ qua chuyển động này.
- Đây là mô phỏng từ một ảnh duy nhất. Động vật giữ tư thế chính, có thể còn sai khác ở vùng lông mảnh, góc khuất hay chỗ hai cá thể che nhau. Thông tin mặt khuất được ước tính. Bản gốc không bị ghi lại.
- 17 tệp `.skin` chứa dấu `DQ01` và luồng zlib gồm trọng số 3840 × 2400 cùng trường độ lệch hai kênh 960 × 600. Không cần bản đồ riêng cho đàn cá dày đặc. Có thể tạo lại bằng công cụ C++ trong `scripts/vista-rig` với OpenCV, libjpeg và zlib theo hai lệnh đầu tệp `weights.cpp`. Windows đã cài chỉ cần dữ liệu có sẵn. Khi thiếu bản đồ hoặc dữ liệu hỏng, cảnh tiếp tục chạy với ảnh gốc.
- Kiểm thử WGL trong `tests/test_pose.py` đọc hai khung hình trực tiếp trên lớp con vật trước khi vẽ hiệu ứng thời tiết. Kiểm tra thêm ảnh tĩnh, chuyển sang cảnh thường rồi quay lại cảnh có động vật.

## Cảnh thiên nhiên GDI+

Cả taskbar thành một cảnh thiên nhiên tràn viền: cá bơi, chim bay, thú chạy nhảy luồn qua các biểu tượng ứng dụng. Module riêng `devqueue/widget_nature.py` (cũng chỉ thư viện chuẩn + GDI+), widget nạp nó từ cùng thư mục; thiếu file hay lỗi khi tạo thì widget vẫn chạy như cũ.

- **Sáu cảnh GDI+** dùng chuyển tiếp hoà tan 2,5 giây khi đổi giữa các cảnh động cùng bộ vẽ.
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
  - Cảnh hồ dùng chữ trắng với bóng tối. Với sáu cảnh GDI+, mảnh trắng/xám (chữ ENG, đồng hồ, ngày, wifi, loa, pin, mũi tên khay) không khoét mà **vẽ lại bằng màu xanh** (`ink_color`: chính màu nền taskbar nếu là xanh đậm, không thì xanh navy), độ phủ theo độ trắng, kèm quầng sáng mờ.
  - Cụm không đổi điểm ảnh thì dùng lại kết quả tách cũ, nên mỗi lần chụp chỉ tốn vài ms (lần đầu ~0,2 s).

  Khi tắt ưu tiên biểu tượng, con vật ở xa (z ≥ 0,25) lượn **sau** biểu tượng ứng dụng, con vật ở gần lướt **trước**; khay hệ thống và đồng hồ (các cụm bên phải widget) thì không con nào che. Không chụp được taskbar thì không phủ (không bao giờ che mất biểu tượng). Tông sáng hoặc tối của thanh số liệu lấy từ ảnh chụp này vì màu trên màn hình đã bị cảnh phủ.
- Chuột phải vào widget: **Đổi cảnh**, **Tắt/Bật cảnh thiên nhiên** (trong phiên chạy; tắt hẳn bằng `"nature": false`).
- Xem trước thiết kế không cần chạy widget (Windows): `python devqueue/widget_nature.py preview out.png --scene forest --width 1600 --height 200`.

## Dữ liệu và hành vi

- Mọi số liệu lấy ở luồng nền mỗi `intervalSeconds` giây (mặc định 1) để giao diện không bị giật; widget không gọi WSL.
- Chỉ một bản widget chạy mỗi phiên đăng nhập (khoá `Local\DevqWidget`); bản thứ hai tự thoát.
- Cấu hình tuỳ chọn `config.json` cạnh file widget: `intervalSeconds`, `size` (24–44), `theme` (`auto`, `dark` hoặc `light`), `compact` (mặc định `false`), `offsetX`, `offsetY`, `nature` (bật cảnh thiên nhiên, mặc định `true`), `natureMinutes` (1–120, mặc định 5), `natureFps` (5–60, mặc định 20). Thiếu file thì dùng mặc định.

## Cài đặt

`python3 -m devqueue install [--start] [--reset-config]` (chạy từ WSL hoặc từ Python Windows) chép chính `widget.py` sang `%LOCALAPPDATA%\DevqWidget\taskbar_widget.py` (kèm `widget_nature.py`, `widget_desktop.py`, `widget_lake.py`, `lake.glsl` và ảnh xem trước `scenes.png`), tạo `config.json` mặc định nếu chưa có, và ghi khoá `HKCU\...\Run\DevqWidget` (chỉ tài khoản hiện tại, không cần admin). Chạy lại để cập nhật bản đã cài; `config.json` được giữ nguyên trừ khi có `--reset-config`. Nếu đang có widget chạy, lệnh đóng nó, chờ thoát hẳn rồi mở lại bản mới.
`status` xem trạng thái; `uninstall [--purge]` thoát widget, xoá khoá Run và (với `--purge`) cả thư mục cài.
Từ WSL, lệnh được chuyển cho `python.exe` của Windows (qua `wslpath -w` và interop) vì registry và taskbar nằm ở Windows; không có `python.exe` trong PATH thì lệnh báo lỗi rõ ràng.

## Kiểm thử

- `tests/test_power.py` kiểm ánh xạ GUID, đổi nguồn, nhấn lại, ghi lỗi, đổi chế độ bên ngoài, giới hạn hoạt cảnh và đọc trên Windows.

- `tests/test_scenery.py` kiểm lịch, tùy chọn riêng, lưu cấu hình, cài đủ tài nguyên, quầng chữ và chuyển động thật của mặt nước khi chạy trên Windows.

- `tests/test_widget.py`: màu, GHz, W, °C, CPU/RAM, thống kê, đồ thị, vị trí, cấu hình và nạp module cảnh.
- `tests/test_widget_nature.py`: lịch đổi cảnh, đo chỗ trống taskbar, hình học (Bézier, dải, động học chân), mô phỏng 60 giây mọi cảnh vẽ vào `Recorder` (lưu/khôi phục cân bằng, màu hợp lệ, khoá ảnh đệm băm được), hành vi từng loài, mọi loài thú × mọi dáng đi, mọi loài chim, và tách biểu tượng trên ảnh chụp tổng hợp (khoét lõi, mép mờ, bỏ ô sáng, chữ trắng thành xanh có quầng).
- `tests/test_widget_install.py`: cài/gỡ, lối vào `python -m devqueue` và chuyển lệnh sang Windows.
- `tests/test_nature_windows.py`: trên Windows, dùng GDI+ kiểm lỗ khoét và màu biểu tượng vẽ lại qua cả sáu chuyển cảnh ở hai kích thước; kiểm thứ tự biểu tượng với con vật gần và xa bằng cảnh tổng hợp.
- Độ phủ nhánh 100% của gói `devqueue` vẫn giữ; phần cần Windows thật (cửa sổ GDI+, registry, `ctypes`) đánh dấu `# pragma: no cover` và chỉ kiểm bằng tay.
