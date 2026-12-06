# X-DevQueu — hàng đợi test/build cho Ubuntu WSL: tối đa 2 tác vụ nặng, mỗi tác vụ n/2−1 CPU

[![Tests](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml/badge.svg)](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml)

Ứng dụng dùng lệnh `devq`, chạy nền bằng systemd của tài khoản Linux và có dashboard cục bộ. Mã nguồn công khai tại [X-DevQueu](https://github.com/www-donghanhcungban-org/X-DevQueu); gói cài và checksum nằm ở [Releases](https://github.com/www-donghanhcungban-org/X-DevQueu/releases).

## Cài và kiểm tra trong Ubuntu WSL

Sau khi Ubuntu WSL 2 đã bật systemd, chạy trong terminal **Ubuntu**, bằng tài khoản lập trình thường dùng:

```bash
git clone https://github.com/www-donghanhcungban-org/X-DevQueu.git
cd X-DevQueu
python3 scripts/setup_wsl.py
```

Trình thiết lập kiểm tra môi trường, cài ứng dụng, bật dịch vụ người dùng, kiểm tra hạn mức CPU/RAM thật trong kernel và **bật chế độ tự động cho Bash**. Chỉ thông báo hoàn tất khi các bước được yêu cầu đều thành công. Xem [hướng dẫn triển khai, cập nhật và gỡ cài](docs/WSL_DEPLOYMENT.md).

**Mở terminal Bash mới**, vào project rồi dùng lệnh như thường lệ:

```bash
npm test
npm run build
pytest
cargo test
git commit
```

Terminal tự vào nhóm chung; các lệnh test/build được nhận diện tự chờ lượt nặng. `git commit` vẫn nhận bàn phím và mở editor như bình thường; những lệnh test/lint được hỗ trợ trong hook hiện có tự xin lượt. Mỗi terminal mới có tên phiên riêng. Không cần gõ `devq session` hoặc bọc `devq run` cho từng lệnh đã hỗ trợ.

Xem [chế độ tự động, danh sách lệnh và giới hạn tích hợp](docs/AUTO_MODE.md). Dùng `devq auto status` để xem cấu hình, `devq status --watch` để xem hàng đợi, hoặc `devq dashboard` rồi mở địa chỉ (kèm token sau dấu `#`) mà lệnh in ra.

DevQueue dành cho các phiên lập trình chạy trong **cùng một tài khoản Ubuntu trên WSL 2**. Các tác vụ nặng đăng ký trước khi chạy, đợi đến lượt, rồi chạy trong một nhóm tiến trình riêng. Editor, terminal và agent của những phiên khác vẫn hoạt động trong nhóm chung.

## Chính sách tài nguyên: mỗi tác vụ n/2−1 CPU, tối đa 2 tác vụ nặng, RAM 70/30

| Trạng thái | CPU của tác vụ nặng | CPU của tổng nhóm chung | Xét cấp RAM |
| --- | --- | --- | --- |
| Có tác vụ nặng đang chạy | **Mỗi tác vụ** tối đa **n/2 − 1** nhân (n là số CPU logic); cả nhóm nặng tối đa 2 × (n/2 − 1) | Phần còn lại của máy | Ngân sách **70% nặng / 30% chung** sau dự phòng |
| Không có tác vụ nặng đang chạy | Không chiếm lượt | Tối đa **100%** | Nhóm chung dùng ngân sách khả dụng **100%** |

Mỗi thời điểm có **tối đa 2 tác vụ nặng chạy song song** (cấu hình `max_heavy_jobs` trong `config.json`, mặc định 2; đặt 1 để chạy tuần tự). Mọi tác vụ nặng vào hàng đợi đều lần lượt được cấp phát; khi cả hai chỗ đang bận, tác vụ sau chờ đến khi một chỗ trống. Nếu tác vụ ở đầu hàng chưa đủ RAM, tác vụ nhỏ hơn phía sau được **lấp chỗ** chạy trước thay vì đứng chờ. Để tác vụ lớn không bị bỏ đói, một tác vụ đã bị vượt quá `backfill_patience_seconds` giây (mặc định 300, trong `config.json`) sẽ không bị vượt nữa; lúc đó hàng đợi chờ RAM trống cho nó. Đặt `backfill_patience_seconds` là 0 để tắt lấp chỗ. Lấp chỗ có thể cho tác vụ sau của **cùng một phiên** chạy trước tác vụ trước đang bị chặn vì RAM, nên lệnh phụ thuộc nhau cần gửi lần lượt hoặc tắt lấp chỗ. Tác vụ có `--memory` vượt ngân sách RAM nặng (không bao giờ vừa) bị đánh dấu `failed` (mã thoát 125) thay vì chờ mãi và chặn hàng đợi. Lượt tiếp theo được chọn công bằng giữa các phiên; trong một phiên, tác vụ **bắt đầu** theo thứ tự gửi (trừ khi lấp chỗ như trên), nhưng hai tác vụ cùng phiên có thể chạy chồng nhau khi còn chỗ trống. Lệnh phụ thuộc nhau (ví dụ cài rồi test) cần gửi lần lượt, đợi lệnh trước xong, hoặc đặt `max_heavy_jobs` là 1 và `backfill_patience_seconds` là 0. Tác vụ đang chạy tiếp tục đến khi xong, lỗi, bị hủy hoặc hết thời gian cho phép. DevQueue không chia nhỏ một lượt thành các khoảng dừng/chạy liên tục.

Quy tắc được xét theo **cả hai tài nguyên**: chỉ cấp lượt khi có lượt CPU và đủ ngân sách RAM. Điều kiện nào chặn trước thì tác vụ chờ điều kiện đó. RAM của các phiên đang chạy không bị cắt để ép nhường cho một yêu cầu mới.

Với CPU, đây là **trần thời gian CPU**, tính trên năng lực CPU mà tiến trình điều phối thấy trong WSL. Mỗi tác vụ nặng có trần `n/2 − 1` nhân (tối thiểu 1, không quá `n/2`), đặt thẳng trên nhóm tiến trình của tác vụ. Nhóm nặng có trần bằng số chỗ nhân trần mỗi tác vụ, nhưng luôn chừa CPU cho nhóm chung. Ví dụ, với 20 CPU logic, mỗi tác vụ 9 CPU, nhóm nặng 18 CPU và nhóm chung 2 CPU; với 8 CPU, mỗi tác vụ 3 CPU, nhóm nặng 6 và nhóm chung 2. Mỗi tác vụ nhận `DEVQUEUE_WORKERS` bằng phần nguyên của trần của nó (tối thiểu 1). Một chương trình chỉ dùng được một luồng vẫn chỉ có thể sử dụng năng lực mà chương trình đó khai thác được.

Trong lúc có tác vụ nặng, trần CPU của nhóm nặng vẫn được giữ ngay cả khi nhóm chung đang rảnh. Khi lượt nặng kết thúc và nhóm tiến trình của nó đã được dọn, nhóm chung trở lại 100%.

Với RAM, tỷ lệ 70/30 là **ngân sách khi xét cấp lượt**, kèm trần bộ nhớ cho tác vụ nặng mới. Phần RAM đã cấp cho tác vụ nặng đang chạy được trừ khỏi ngân sách 70%, và tác vụ không đặt `--memory` luôn nhận một phần cố định của ngân sách nặng (ngân sách nặng chia cho số chỗ, tức một nửa khi `max_heavy_jobs` là 2), dù có tác vụ nào khác hay không, để tác vụ thứ hai luôn có RAM chạy song song. Tác vụ cần nhiều hơn thì đặt `--memory` (tối đa bằng ngân sách nặng), hoặc đặt `max_heavy_jobs` là 1 để tác vụ đơn lẻ dùng cả ngân sách. Nhóm chung đang dùng quá phần 30% thì tác vụ nặng phải chờ. DevQueue không hạ trần RAM của các tiến trình chung đang chạy. Vì các tiến trình đó vẫn có thể tăng bộ nhớ sau khi cấp lượt, bản đầu không cam kết tỷ lệ sử dụng RAM thực tế luôn giữ đúng 70/30 từng thời điểm; phần này được theo dõi và hiển thị để quyết định lượt kế tiếp. Chi tiết nằm ở mục bộ nhớ bên dưới.

**Phạm vi áp dụng:** các phiên mở bằng `devq session` và tác vụ gửi bằng `devq run`. Tiến trình Windows, dịch vụ WSL ngoài các nhóm này, tài khoản Linux khác và distro WSL khác không tự nằm trong hạn mức. Chúng vẫn có thể tranh chấp tài nguyên vật lý với DevQueue. Hai tỷ lệ trên là giới hạn trong phạm vi quản lý, không phải cam kết độc quyền CPU của cả máy Windows.

## 1. Kiểm tra WSL và Ubuntu

Trong **PowerShell của Windows**:

```powershell
wsl --list --verbose
wsl --version
```

Distro Ubuntu cần chạy với `VERSION 2`. DevQueue dùng systemd và cgroups v2 trong Linux; WSL 1 không phải môi trường đích.

Trong **Ubuntu**:

```bash
python3 --version
systemctl --user status
```

Cần Python **3.10 trở lên** (CI kiểm tra 3.10–3.15 và theo dõi 3.16 alpha), systemd user manager hoạt động và các bộ điều khiển cgroups được phép sử dụng. `devq doctor` sẽ kiểm tra môi trường thực tế sau khi cài.

Nếu systemd chưa bật, mở `/etc/wsl.conf` trong Ubuntu và **gộp** thiết lập sau vào cấu hình đang có:

```ini
[boot]
systemd=true
```

Giữ nguyên các mục cấu hình khác; nếu đã có `[boot]`, thêm hoặc sửa khóa `systemd` trong mục đó. Sau khi hoàn tất công việc đang chạy ở các distro, thực hiện trong PowerShell:

```powershell
wsl --shutdown
```

Lệnh này dừng toàn bộ phiên WSL đang chạy. Mở lại Ubuntu rồi kiểm tra systemd. Microsoft hướng dẫn thiết lập tại [Use systemd to manage Linux services with WSL](https://learn.microsoft.com/en-us/windows/wsl/systemd).

Ngân sách CPU/RAM tổng mà Windows cấp cho WSL được cấu hình ở WSL Settings hoặc `.wslconfig`. DevQueue chia CPU và RAM bên trong ngân sách đó; DevQueue không tự thay đổi cấu hình WSL của Windows. Xem [Advanced settings configuration in WSL](https://learn.microsoft.com/en-us/windows/wsl/wsl-config).

## 2. Cài từng bước khi cần tùy chỉnh

Quy trình khuyến nghị ở đầu trang là `python3 scripts/setup_wsl.py`; nó đã bao gồm cài, dịch vụ, xác nhận kernel và bật tự động. Các lệnh chi tiết dưới đây dành cho việc cấu hình riêng hoặc chẩn đoán.

Giải nén gói mã nguồn vào một thư mục trong Ubuntu, ví dụ `~/tools/devqueue-wsl`, rồi mở terminal tại thư mục đó:

```bash
python3 install.py
export PATH="$HOME/.local/bin:$PATH"
devq doctor
```

Trình cài không cần `sudo`, không tải thư viện từ mạng và không sửa project. Mã ứng dụng nằm trong `~/.local/share/devqueue/app`; lệnh chạy nằm trong `~/.local/bin/devq`. Nếu cần, thêm thư mục `~/.local/bin` vào `PATH` trong cấu hình shell của bạn.

Để cài ở vị trí khác:

```bash
python3 install.py --prefix "$HOME/tools/devqueue-install"
```

Đường dẫn `bin` của prefix đó cần có trong `PATH`. Trình cài chỉ thay thế bản cài DevQueue có dấu nhận diện của chính nó, và từ chối ghi đè một chương trình khác mang tên `devq`.

## 3. Khởi động bộ điều phối

Chạy nền bằng dịch vụ systemd của người dùng:

```bash
devq service-install
```

Hoặc để chạy trực tiếp trong một terminal riêng:

```bash
devq serve
```

Chọn một cách chạy. Với backend systemd, mỗi tài khoản trong distro chỉ có **một bộ điều phối chính sách CPU đang hoạt động**, kể cả khi thử dùng các giá trị `--state-dir` khác nhau. Điều này tránh hai bộ điều phối cùng sửa nhóm CPU 70/30. Nếu dịch vụ đã chạy, không cần mở thêm một bản `serve`.

Nếu kiểm tra cgroups hoặc quyền điều khiển CPU không đạt, bản chạy chính thức sẽ báo lỗi. Chế độ thử nghiệm hàng đợi không được tự chọn thay thế cho việc áp hạn mức.

## 4. Phiên lập trình tự động hoặc đặt tên thủ công

Sau setup mặc định, terminal Bash mở mới tự vào nhóm chung. Nếu đã cài bằng các bước riêng ở trên, bật một lần bằng `devq auto enable` rồi mở terminal mới.

Để đặt tên phiên cụ thể hoặc chạy một agent bằng lệnh khởi động riêng, dùng cách thủ công sau.

Trong terminal thứ nhất:

```bash
devq session --name A -- bash
```

Trong terminal thứ hai:

```bash
devq session --name B -- bash
```

Chạy công cụ lập trình, agent hoặc lệnh nhẹ bên trong các shell này. Tên phiên được truyền qua biến môi trường nên những lệnh gửi sau đó có thể tự biết thuộc phiên nào.

Các terminal hoặc chương trình mở trước đó không tự chuyển vào nhóm chung. Nếu IDE có backend chạy sẵn, cần khởi chạy backend tương ứng trong phạm vi quản lý; chỉ mở một shell mới không di chuyển các tiến trình IDE đã có.

## 5. Tác vụ nặng và tùy chỉnh từng lượt

Khi auto mode bật, `npm test`, `npm run build`, `pytest`, `cargo test` và các lệnh trong [danh sách hỗ trợ](docs/AUTO_MODE.md) tự đăng ký. Dùng `devq run` khi muốn chỉ rõ RAM/timeout hoặc gửi một lệnh riêng chưa đăng ký.

Trong phiên A:

```bash
devq run -- npm test
```

Trong phiên B:

```bash
devq run -- npm run build
```

Ví dụ giới hạn một tác vụ ở 4 GiB bộ nhớ và 15 phút chạy:

```bash
devq run --session A --memory 4G --timeout 900 -- npm test
```

Phần sau `--` được truyền thành danh sách đối số, không được nối thành một câu lệnh shell. Nếu cần toán tử shell, yêu cầu shell một cách rõ ràng:

```bash
devq run -- bash -lc 'npm run lint && npm test'
```

`devq run` hiển thị trạng thái chờ, truyền log ra terminal và trả mã thoát của tác vụ. Những tác vụ nặng này cần chạy **không tương tác**: chúng không nhận bàn phím từ terminal. Với commit, tích hợp các bước kiểm tra nặng trong Git hook theo phần dưới; trình soạn thông điệp commit vẫn có thể chạy ở phiên thông thường.

Để gửi yêu cầu rồi trả terminal ngay, dùng `--detach`:

```bash
devq run --detach --session A --memory 4G -- npm test
```

Lệnh in mã tác vụ để xem bằng `devq status`, `devq logs JOB_ID --follow` hoặc hủy bằng `devq cancel JOB_ID`. Bộ điều phối giữ vòng đời tác vụ sau khi lệnh gửi đã thoát.

Một tác vụ có thể gọi tiếp `devq run` từ bên trong, chẳng hạn test gọi một script kiểm tra khác. Lời gọi đó dùng chung lượt và nhóm tài nguyên đang có. Nó không xin lượt mới rồi tự chờ chính mình.

### Bộ nhớ và thời gian chạy

CPU và RAM cùng tham gia quyết định cấp lượt. Với RAM, nguyên tắc là **không cắt RAM của những phiên đang chạy; chỉ cấp ngân sách mới trong phần bộ nhớ còn khả dụng lúc xét lượt**.

- Ngân sách bộ nhớ được tính trên tổng bộ nhớ có thể dùng trong phạm vi WSL/cgroup sau phần dự phòng. Phần nặng là **70%**, phần chung là **30%**.
- Nếu nhóm chung hiện dùng quá phần 30%, tác vụ nặng tiếp tục đợi, kể cả khi CPU đang rảnh. DevQueue không hạ trần RAM hoặc buộc các phiên đang chạy nhả bộ nhớ để đáp ứng yêu cầu mới.
- Trước mỗi lượt, bộ điều phối đọc lại `MemAvailable` của Linux, mức dùng RAM của nhóm chung và dung lượng còn lại theo giới hạn cgroup áp dụng. Ngân sách mới phải nằm trong phần còn có thể cấp sau dự phòng và phần 30% còn cần để lại cho nhóm chung.
- Khi đặt `--memory`, giá trị đó vừa là ngân sách cần có trước lúc bắt đầu, vừa là trần bộ nhớ cho nhóm tiến trình của tác vụ. Yêu cầu vượt phần 70% được từ chối kèm lý do; thiếu bộ nhớ tạm thời thì tiếp tục chờ.
- Nếu không đặt `--memory`, bộ điều phối tính ngân sách lúc cấp lượt theo phần khả dụng ở trên và không vượt phần 70% của nhóm nặng.
- Phần dự phòng mặc định là giá trị lớn hơn giữa 512 MiB và 10% tổng bộ nhớ hiệu lực. Cần ít nhất 256 MiB có thể cấp cho một tác vụ mặc định.
- Trần bộ nhớ chỉ đặt cho **nhóm tác vụ nặng mới** bằng `MemoryMax`. Ngân sách đã cấp cho tác vụ được giữ ổn định trong lượt đó; DevQueue không đặt `MemoryHigh` để điều tiết hoặc hạ hạn mức RAM của nhóm chung. Tiến trình vượt trần của chính tác vụ có thể bị Linux kết thúc; xem log và gửi lại với ngân sách phù hợp.
- Timeout mặc định là 1.800 giây, tính từ khi bắt đầu thực thi; đặt `default_timeout_seconds` trong `~/.config/devqueue/config.json` để đổi mặc định, hoặc `--timeout` cho từng tác vụ.

Một tác vụ ở đầu hàng đợi cần nhiều RAM có thể tiếp tục chờ dù có các tác vụ nhỏ hơn đằng sau. Có thể hủy yêu cầu đó và gửi lại với ngân sách phù hợp; DevQueue không tự thay đổi yêu cầu đã gửi.

Ví dụ: nếu ngân sách sau dự phòng là 10 GiB, phần nặng tối đa 7 GiB và phần chung 3 GiB. Nếu nhóm chung đang dùng 4 GiB, tác vụ nặng chờ cho đến khi mức dùng chung giảm phù hợp. Nếu đã đạt điều kiện nhưng chỉ còn đủ ngân sách cấp thêm 5 GiB sau khi để lại phần chung, tác vụ yêu cầu 6 GiB vẫn chờ.

`MemAvailable` là ước lượng của hệ điều hành tại thời điểm đọc, và trần cgroup không có nghĩa khóa sẵn các trang RAM vật lý. DevQueue kiểm tra trước khi cấp, dành phần dự phòng và không cấp trùng ngân sách cho nhiều tác vụ nặng cùng lúc. RAM của tiến trình chung cũng như những chương trình Windows/WSL ngoài phạm vi quản lý có thể tăng sau đó. Để giữ nguyên RAM của tiến trình đang chạy, bản đầu không cưỡng ép mức dùng RAM thực tế về 30% trong lúc tác vụ nặng đang chạy; nó theo dõi áp lực và ngăn cấp thêm công việc khi thiếu bộ nhớ.

## 6. Tự đăng ký test/build và hook commit

Auto mode cài các lệnh chuyển tiếp riêng cho tài khoản, đưa chúng vào `PATH` của Bash và các tiến trình con. Khi bạn chạy Git từ terminal đã bật auto, wrapper của Git giữ nguyên tính tương tác và đưa `PATH` chuyển tiếp vào hook. Một hook đang gọi `npm test`, `pytest`, `pre-commit run` hoặc lệnh được nhận diện sẽ tự chờ lượt; lỗi của lệnh vẫn được truyền về Git.

Không cần sửa `package.json`, hook hoặc `core.hooksPath` để dùng các lệnh hỗ trợ mặc định. Cách này không bắt được một hook gọi thẳng `/usr/bin/tool`, tự thay toàn bộ `PATH`, hoặc chạy kiểm tra ở dịch vụ ngoài WSL. Những trường hợp đó có thể dùng wrapper rõ ràng hoặc đăng ký thêm lệnh. Xem [auto mode](docs/AUTO_MODE.md), [ví dụ tích hợp riêng](examples/integration.md) và [tài liệu Git hooks](https://git-scm.com/docs/githooks).

## 7. Theo dõi và điều khiển

```bash
devq status
devq status --watch
devq status --json
devq logs JOB_ID
devq logs JOB_ID --follow
devq cancel JOB_ID
```

Dashboard cục bộ chỉ để xem trạng thái:

```bash
devq dashboard --port 8765
```

Mở đúng địa chỉ `http://localhost:8765/#<token>` mà lệnh in ra; token ngẫu nhiên theo từng lần chạy và bắt buộc để đọc `/api/status`, nên người dùng cục bộ khác không xem được lệnh của bạn. Dashboard chỉ bind vào địa chỉ loopback, không mở ra mạng LAN. Đóng terminal dashboard không làm dừng bộ điều phối.

### Widget trên taskbar Windows

Ba ô nhỏ cạnh khay hệ thống: **CPU** (kèm GHz) và **RAM** của Windows, và ô hàng đợi chia ba cột **RUN | WAIT | OUT**: việc đang chạy, việc đang chờ, và tiến trình đang chạy *ngoài* hàng đợi (việc lọt khỏi devq, lấy từ `devq outside`). Chạy lệnh từ Ubuntu, widget tự cài sang Windows (cần Python cho Windows trong `PATH`, thường là `python.exe`):

```bash
devq widget install --start     # chép sang %LOCALAPPDATA%\DevqWidget, tự chạy khi đăng nhập Windows, chạy ngay
devq widget status
devq widget uninstall [--purge] # thoát widget, tắt tự khởi động; --purge xoá luôn thư mục cài
```

Cả taskbar thành một **cảnh thiên nhiên động**: cá bơi, chim bay, thú chạy nhảy luồn qua các biểu tượng ứng dụng (biểu tượng vẫn bấm được như thường), tự đổi cảnh mỗi 5 phút (dưới nước, bờ biển, rừng, bầu trời, đồng cỏ, thảo nguyên). Biểu tượng ứng dụng được khoét đúng hình, chữ và biểu tượng trắng của khay, đồng hồ đổi sang xanh; ba ô số liệu trong suốt, nhãn xanh đậm. Chuột phải vào widget để đổi cảnh hoặc tắt; tắt hẳn bằng `"nature": false` trong `config.json`.

Chạy lại `install` sau khi cập nhật devq để cập nhật widget; `config.json` đã chỉnh được giữ nguyên (trừ khi có `--reset-config`). Widget không đánh thức WSL khi WSL đang tắt. Chuột phải vào widget để làm mới hoặc thoát. Chi tiết và giới hạn: [docs/specs/taskbar-widget.md](docs/specs/taskbar-widget.md).

Hủy tác vụ đang chạy sẽ dừng nhóm tiến trình của tác vụ đó. Chỉ khi việc dọn nhóm hoàn tất, bộ điều phối mới trả lượt và khôi phục ngân sách CPU của nhóm chung. Nếu không xác nhận được việc dọn nhóm, hàng đợi dừng cấp lượt mới và báo trạng thái cần xử lý.

### Truy lỗi

Log của từng tác vụ nằm ở `devq logs ID`. Những lỗi không thuộc tác vụ nào (shim/`dispatch`, vào phiên Bash chung, lỗi lập lịch của daemon) được ghi vào `<state-dir>/devq.log` (quyền `0600`, tự xoay vòng ở 1 MiB, giữ một bản cũ). Xem các mục mới nhất:

```bash
devq diag            # 50 mục gần nhất
devq diag --lines 200
```

Mỗi dòng là JSON gồm thời gian, PID, sự kiện (`dispatch_error`, `enter_fallback`, `needs_session_error`, `daemon_error`) và nội dung lỗi. Log không ghi đối số lệnh hay biến môi trường, vì chúng có thể chứa bí mật. Thêm `journalctl --user -u devqueue.service` để xem đầu ra của daemon.

## 8. Dừng, khởi động lại và cập nhật

Dừng bộ điều phối theo cách có kiểm soát:

```bash
devq stop
```

Lệnh này hủy yêu cầu đang chờ, dừng tác vụ đang chạy và đưa nhóm chung về trần 100% khi đã dọn xong. Để gỡ dịch vụ tự chạy:

```bash
devq service-uninstall
```

Auto mode có thể khởi động lại dịch vụ đã cài khi terminal hoặc tác vụ nặng cần dùng. Muốn tạm dừng cả tự động đăng ký, chạy `devq auto disable` rồi mở terminal mới trước khi dừng dịch vụ. Gỡ dịch vụ cũng tắt tích hợp Bash do DevQueue quản lý.

Khi tiến trình điều phối khởi động lại sau lỗi, các yêu cầu đang chờ trước đó được đánh dấu gián đoạn và **không tự chạy lại**. Các nhóm tác vụ cũ được kiểm tra và dọn trước khi cấp lượt mới. Cách này tránh vô tình chạy lại thao tác có tác dụng phụ hoặc cấp trùng lượt. Xem trạng thái/log rồi chủ động gửi lại tác vụ cần thiết.

Khi cập nhật mã ứng dụng, dừng hoặc gỡ dịch vụ trước, chạy lại trình cài từ gói mới, sau đó khởi động dịch vụ lại. Trình cài giữ lại trạng thái và cấu hình của người dùng.

Trạng thái và log mặc định nằm trong `~/.local/state/devqueue` (hoặc thư mục tương ứng dưới `XDG_STATE_HOME`). Cấu hình nằm tại `~/.config/devqueue/config.json` (hoặc dưới `XDG_CONFIG_HOME`). Mã ứng dụng được cập nhật tách biệt với hai vị trí này.

## Phạm vi quản lý

- Một tài khoản Linux, một distro WSL, tối đa hai tác vụ nặng đồng thời.
- Bash mở mới và các lệnh đã hỗ trợ tự đăng ký trước lúc chạy. Shell khác, lệnh gọi bằng đường dẫn tuyệt đối, alias/function riêng ghi đè, hoặc tiến trình IDE/agent đã chạy trước đó cần tích hợp riêng.
- Tác vụ chạy trong Docker, Docker Desktop, distro khác hoặc máy chủ từ xa cần tích hợp thêm ở nơi thực thi. Giới hạn một lệnh CLI gọi chúng không tự giới hạn các tác vụ ở phía dịch vụ đó.
- Các chương trình Windows được gọi từ WSL không chịu hạn mức Linux này.
- Nhóm chung chỉ bao gồm các phiên đã được khởi chạy qua DevQueue. Muốn quản lý cả dịch vụ hệ thống hoặc nhiều tài khoản cần mở rộng phần quản trị.
- Hàng đợi tài nguyên không thay thế việc tách working tree giữa các phiên cùng sửa một repository. Cần giữ đúng bản mã cần test trong thời gian chờ và thực thi.
- Quota CPU không thay đổi chế độ nguồn hoặc xung nhịp CPU của Windows.

Khi làm việc bằng công cụ Linux, để project trong hệ thống file Linux như `~/code` thường phù hợp hơn việc đặt ở `/mnt/c`; Microsoft khuyến nghị giữ file cùng phía hệ điều hành với công cụ đang dùng. Xem [Comparing WSL Versions](https://learn.microsoft.com/en-us/windows/wsl/compare-versions).

## Kiểm tra mã nguồn

Tại thư mục gói đã giải nén:

```bash
python3 -m unittest discover -s tests -v
```

Backend `plain-test` phục vụ kiểm tra logic hàng đợi trong môi trường Linux không có systemd. Nó **không áp giới hạn CPU hoặc RAM** và không phải chế độ dùng cho chính sách 70/30. Kiểm tra logic trên một môi trường thử nghiệm không thay thế việc xác nhận cgroups trên máy WSL bằng `devq doctor` và quan sát một tác vụ thật.

Các kiểm tra tích hợp worker chạy tiến trình con thật và dùng dữ liệu bộ nhớ trong thư mục tạm để kết quả không phụ thuộc tải của máy chạy kiểm tra. Nhóm kiểm tra daemon/CLI dùng Unix socket thật; nếu môi trường cấm tạo socket, nhóm đó được ghi rõ là `skipped`. Các kiểm tra còn lại không được coi là đã xác nhận phần truyền tải qua socket hoặc áp quota CPU thực tế trên WSL.

Môi trường dùng để chuẩn bị gói này không cho tạo Unix socket (`AF_UNIX` trả `Operation not permitted`) và không có systemd/cgroup v2 hoạt động để kiểm tra quota. Vì vậy phần daemon/CLI qua socket và tỷ lệ CPU do kernel thực thi **chưa được xác nhận trực tiếp trên WSL ở đây**. Sau khi cài trên Ubuntu WSL, chạy `devq doctor`, chạy bộ kiểm tra đi kèm, rồi quan sát một tác vụ thật trong nhóm quản lý.

### Xác nhận hạn mức thật trên WSL

Sau khi dịch vụ đã khởi động, tại thư mục gói giải nén, khi không có tác vụ đang chờ/chạy:

```bash
python3 scripts/verify_wsl.py
```

Phép kiểm tra gửi một tác vụ chờ ngắn, kiểm tra trực tiếp `cpu.max` của hai nhóm và `memory.max` của tác vụ, rồi xác nhận nhóm chung trở lại 100%. Nó không cố tạo tải lớn để đo tốc độ. Nếu chưa đủ RAM hoặc việc áp hạn mức chưa đạt, nó báo lý do và hủy riêng tác vụ kiểm tra của mình.

Sau khi phép kiểm tra đạt, dùng một bộ test/build thật của project để đánh giá thời gian hoàn thành. Với tác vụ chạy nhiều worker, dùng ngân sách CPU được cấp để đặt số worker phù hợp; việc tăng quota không tự làm chương trình một luồng chạy song song.

## Nguồn kỹ thuật

- [Microsoft — systemd trong WSL](https://learn.microsoft.com/en-us/windows/wsl/systemd)
- [Microsoft — cấu hình tài nguyên WSL](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)
- [systemd — resource control và CPUQuota](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html)
- [systemd — systemd-run và scope](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html)
- [Linux kernel — cgroups v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)
- [Git — hooks](https://git-scm.com/docs/githooks)
