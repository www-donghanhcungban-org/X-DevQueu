# Triển khai X-DevQueu trên Ubuntu trong WSL 2

Helper `scripts/setup_wsl.py` cài mã nguồn cho tài khoản Linux hiện tại, khởi động dịch vụ systemd của người dùng, kiểm tra giới hạn CPU/RAM thật của kernel rồi bật tích hợp Bash tự động. Kết quả kernel chỉ được ghi là đã xác nhận khi `verify_wsl.py` chạy thành công ngay trên máy thực thi.

Kho mã nguồn: [www-donghanhcungban-org/X-DevQueu](https://github.com/www-donghanhcungban-org/X-DevQueu).

## Điều kiện trước khi chạy

- Ubuntu trong **WSL 2**, Python **3.10 trở lên** và Git.
- Chạy bằng tài khoản Linux thông thường, **không chạy helper bằng sudo hoặc root**.
- Systemd user manager hoạt động; các bộ điều khiển cgroups v2 cho CPU và memory được cấp cho người dùng.
- Hàng đợi DevQueue đang trống khi kiểm tra hoặc cập nhật.

Kiểm tra WSL trong **PowerShell của Windows**:

```powershell
wsl --list --verbose
wsl --version
```

Cột `VERSION` của Ubuntu cần là `2`. Trong **Ubuntu**:

```bash
id -un
python3 --version
git --version
systemctl --user status
```

Helper sẽ kiểm tra khả năng thực tế của systemd/cgroups bằng `doctor` trước khi thay mã ứng dụng. Nó không chỉnh `/etc/wsl.conf`, `.wslconfig`, cấu hình quyền của hệ thống hoặc tự khởi động lại WSL.

Nếu systemd chưa được bật, gộp thiết lập dưới đây vào `/etc/wsl.conf`, giữ nguyên các mục đang có:

```ini
[boot]
systemd=true
```

Sau khi hoàn tất các công việc đang chạy trong mọi distro WSL, chạy `wsl --shutdown` ở PowerShell rồi mở lại Ubuntu. Lệnh này dừng toàn bộ phiên WSL hiện tại. Hướng dẫn chính thức: [Microsoft — systemd trong WSL](https://learn.microsoft.com/en-us/windows/wsl/systemd).

## Cài lần đầu từ checkout

Trong Ubuntu:

```bash
mkdir -p ~/src
cd ~/src
git clone https://github.com/www-donghanhcungban-org/X-DevQueu.git
cd X-DevQueu
python3 scripts/setup_wsl.py
```

Helper lần lượt thực hiện:

1. Kiểm tra Python, tài khoản và `doctor` từ checkout.
2. Kiểm tra unit cùng tên, hàng đợi hiện có và khóa chính sách dùng chung theo tài khoản.
3. Chạy trình cài bằng đường dẫn tuyệt đối và kiểm tra lại `doctor` của bản vừa cài.
4. Cài/enable/start `devqueue.service` qua CLI đã cài.
5. Chờ có phản hồi từ hàng đợi và đối chiếu `daemon_pid` với `MainPID` của dịch vụ.
6. Chạy phép kiểm tra kernel khi hàng đợi rảnh.
7. Bật auto mode bằng một khối có dấu nhận diện trong `~/.bashrc`, có bản sao riêng trước khi thay đổi.

Sau khi thành công, **mở terminal Bash mới**. Terminal tự vào nhóm chung và nhận PATH có lệnh `devq`. Dùng lệnh như bình thường:

```bash
npm test
npm run build
devq status
```

Không cần `devq session` hoặc `devq run` cho các lệnh đã hỗ trợ. Các lệnh con trong Git hook hiện có cũng tự xin lượt khi dùng PATH tích hợp. Xem [auto mode](AUTO_MODE.md) để biết danh sách lệnh, cấu hình riêng và phạm vi quản lý.

### Vị trí cài đặt

| Thành phần | Mặc định |
| --- | --- |
| Lệnh CLI | `~/.local/bin/devq` |
| Mã ứng dụng đã cài | `~/.local/share/devqueue/app` |
| Dịch vụ người dùng | `~/.config/systemd/user/devqueue.service` |
| Trạng thái và log tác vụ | `~/.local/state/devqueue` |
| Cấu hình ứng dụng | `~/.config/devqueue/config.json` |
| Cấu hình tự động | `~/.config/devqueue/auto.json` |
| Bash integration, shims và backup | `~/.config/devqueue/auto/` |
| Khóa chính sách theo tài khoản | `~/.local/state/devqueue-policy/policy.lock` |

State và config tuân theo `XDG_STATE_HOME`/`XDG_CONFIG_HOME` nếu đã đặt. Khóa chính sách giữ vị trí cố định theo tài khoản để hai hàng đợi khác đường dẫn không cùng điều khiển các slice CPU.

Mỗi lần setup có một log riêng, đường dẫn được in ở cuối. Log được tạo với quyền riêng cho người dùng trong thư mục tạm. Khi cần hỗ trợ lỗi triển khai, giữ lại tệp đó trước khi dọn thư mục tạm hoặc khởi động lại hệ thống.

### Prefix hoặc state tùy chỉnh

```bash
python3 scripts/setup_wsl.py \
  --prefix "$HOME/tools/devqueue-install" \
  --state-dir "$HOME/.local/state/devqueue" \
  --wait-seconds 30
```

Lệnh CLI khi đó nằm ở `$HOME/tools/devqueue-install/bin/devq`. Dùng cùng prefix/state ở những lần cập nhật tiếp theo. `--wait-seconds` là giới hạn chờ dịch vụ sẵn sàng; nó không thay đổi timeout của tác vụ lập trình.

## Xác nhận triển khai

Phép kiểm tra tạo một tác vụ ngắn xin 64 MiB bộ nhớ, rồi đọc trực tiếp các tệp cgroup do kernel cung cấp. Nó xác nhận:

- Phiên chung được khởi chạy từ chính terminal gọi trình cài, đi vào đúng cgroup và nhận đúng tên phiên.
- Nhóm nặng có trần bằng số chỗ × (n/2−1) nhân; mỗi tác vụ có trần n/2−1 nhân (tối thiểu 1, không quá n/2).
- Tổng nhóm chung có trần phần còn lại của máy khi tác vụ nặng đang chạy.
- `MemoryMax` của tác vụ đúng ngân sách đã xin.
- Tác vụ hoàn tất thành công và nhóm chung trở lại trần CPU 100%.

Khi đạt, đầu ra có thông báo:

```text
ĐẠT: kernel đã áp CPU nặng n/2-1, khôi phục chung 100%, và MemoryMax đúng ngân sách.
```

Phép kiểm tra này xác nhận cấu hình và vòng đời tài nguyên của một tác vụ thật; nó không phải benchmark thông lượng hay chứng minh mọi workload nhanh hơn một tỷ lệ cố định.

Để kiểm tra lại độc lập:

```bash
devq doctor
devq status
python3 scripts/verify_wsl.py
```

Với state tùy chỉnh, truyền cùng `--state-dir`:

```bash
python3 scripts/verify_wsl.py --state-dir "$HOME/.local/state/devqueue"
```

`doctor` trả mã thoát `0` khi các điều kiện kiểm tra đều đạt, `2` khi môi trường thiếu điều kiện, và có thể trả `1` nếu gặp lỗi khi thực hiện. `doctor` không tự cấp tài nguyên; phép kiểm tra kernel là bước tiếp theo.

Nếu cần cài và khởi động dịch vụ trước nhưng chủ động hoãn phép kiểm tra:

```bash
python3 scripts/setup_wsl.py --skip-verify
```

Trong trường hợp đó helper ghi rõ **chưa xác nhận quota kernel**. Mã thoát thành công của lần chạy có `--skip-verify` chỉ chứng minh các bước cài/khởi động/readiness đã hoàn tất. Chạy `verify_wsl.py` sau để có kết quả xác nhận trên máy.

Để bỏ qua thay đổi cấu hình Bash, dùng `--no-auto`. Tùy chọn này không tắt cấu hình đã bật trước đó; dùng `devq auto disable` nếu cần tắt.

## Bắt đầu dùng các phiên lập trình

Mở các terminal Bash mới; mỗi terminal tự có một phiên riêng. Chạy test/build bình thường:

```bash
npm test
npm run build
python3 -m pytest
cargo test
```

Nếu cần đặt tên phiên riêng hoặc chạy công cụ không đi qua Bash auto:

```bash
devq session --name phien-a -- bash
```

Hoặc khai báo RAM và timeout của tác vụ:

```bash
devq run --memory 4G --timeout 900 -- npm test
```

Lệnh riêng chưa được nhận diện có thể dùng rule trong [auto mode](AUTO_MODE.md) hoặc [wrapper riêng](../examples/integration.md). Trình triển khai không thay đổi repository làm việc hoặc Git hooks của bạn.

Dashboard chỉ để xem trạng thái:

```bash
devq dashboard --port 8765
```

Mở `http://localhost:8765` trên trình duyệt Windows khi localhost forwarding của WSL hoạt động. CLI vẫn có thể dùng để xem trạng thái và log nếu trình duyệt chưa truy cập được.

## Chạy lại helper và cập nhật

Nếu mã ứng dụng, launcher, phiên bản daemon và unit đều khớp checkout, dịch vụ đang chạy đúng PID và hàng đợi rảnh, helper **dùng lại dịch vụ đang có** rồi chạy kiểm tra; nó không restart dịch vụ để làm lại một trạng thái đã đúng.

Nếu hàng đợi còn tác vụ `queued`, `running` hoặc `blocked`, helper dừng và báo rõ tác vụ cần xử lý. Nếu checkout đã thay đổi mà daemon đang chạy, helper cũng dừng trước khi thay mã dưới tiến trình đó. Cần tạo khoảng thời gian cập nhật bằng cách ngừng gửi tác vụ mới, đợi hàng đợi trống rồi dừng dịch vụ.

Quy trình cập nhật:

```bash
cd ~/src/X-DevQueu
git rev-parse HEAD
devq status
```

Ghi lại commit của bản đang dùng để có điểm quay lại. Ngừng các nguồn tự gửi tác vụ mới và đợi mọi tác vụ đang chờ/chạy kết thúc. Sau đó:

```bash
systemctl --user stop devqueue.service
git pull --ff-only
python3 scripts/setup_wsl.py
```

Nếu bạn dùng prefix/state riêng, truyền lại các tham số đó. Nếu có thay đổi mã nguồn cục bộ làm `git pull --ff-only` không thực hiện được, xử lý chúng trước; không cần dùng lệnh reset để triển khai.

Trình cài giữ lại config, lịch sử và log. Helper không xóa launcher record hoặc policy metadata để vượt qua bước phục hồi. Nếu có dấu vết tác vụ chưa được dọn, hãy chạy bản cũ với đúng state để xem và xử lý trước khi cập nhật.

## Quay về bản trước

Nếu quay về bản trước 0.3.0, chạy `devq auto disable` bằng bản mới trước. Phiên bản cũ chưa có lệnh auto; giữ lại khối startup mới sẽ khiến shell gọi một lệnh không có trong CLI cũ.

Trước hết ngừng gửi tác vụ mới, kiểm tra hàng đợi rảnh và dừng dịch vụ. Giữ nguyên checkout hiện tại bằng cách tạo một worktree cho commit đã ghi lại:

```bash
cd ~/src/X-DevQueu
git worktree add ../X-DevQueu-rollback COMMIT_CU
cd ../X-DevQueu-rollback
```

Thay `COMMIT_CU` bằng hash thực tế. Nếu bản đó có helper triển khai:

```bash
python3 scripts/setup_wsl.py
```

Nếu bản đó chỉ có trình cài cơ bản:

```bash
python3 install.py
"$HOME/.local/bin/devq" doctor
"$HOME/.local/bin/devq" service-install
python3 scripts/verify_wsl.py
```

Chỉ chạy bước verify nếu bản cũ có script tương ứng; thiếu script nghĩa là chưa có kết quả xác nhận kernel từ bước này. Dùng lại prefix/state đã chọn. Nếu một phiên bản tương lai đổi định dạng state, đọc ghi chú phiên bản và khôi phục bản sao state tương thích; không sửa thủ công metadata để buộc bản cũ đọc nó.

## Dừng hoặc gỡ cài đặt

Ngừng nguồn gửi tác vụ, đợi hàng đợi rảnh rồi gỡ dịch vụ:

```bash
devq service-uninstall
```

Lệnh này dừng/disable và xóa unit do DevQueue quản lý, tắt khối Bash auto; giữ lại lịch sử, log và cấu hình. Đóng các shell/agent đã mở trong phạm vi DevQueue trước khi xóa mã ứng dụng. Các shim của terminal cũ cần launcher để chuyển tiếp; mở terminal mới sau khi tắt auto rồi mới xóa chương trình.

Nếu muốn xóa cả mã chương trình của **bản cài mặc định**, sau khi kiểm tra đúng các vị trí:

```bash
rm -- "$HOME/.local/bin/devq"
rm -r -- "$HOME/.local/share/devqueue/app"
```

Với prefix tùy chỉnh, dùng đúng `bin/devq` và `share/devqueue/app` dưới prefix đó. Không xóa thư mục state/config nếu còn cần lịch sử hoặc dự định cài lại. Checkout Git là một bản nguồn riêng; gỡ ứng dụng không tự xóa checkout.

## Khi một bước chưa đạt

| Thông báo/hiện tượng | Hướng xử lý |
| --- | --- |
| Doctor mã 2, thiếu user manager | Kiểm tra systemd trong WSL, mở terminal bằng đúng tài khoản Linux. |
| Thiếu CPU/memory controller | Xem báo cáo doctor và cấu hình WSL/systemd; chưa chạy ứng dụng với backend thử nghiệm để thay cho chính sách thật. |
| Helper yêu cầu tài khoản thường | Chạy lại trong Ubuntu bằng tài khoản làm việc, không thêm sudo. |
| Hàng đợi còn tác vụ | Chờ hoàn tất hoặc hủy có chủ đích bằng `devq cancel JOB_ID`, rồi chạy lại khi rảnh. |
| Còn launcher/metadata chưa phục hồi | Khởi động đúng bản và state cũ để đọc trạng thái/log; giữ nguyên các record cho cơ chế phục hồi. |
| Dịch vụ không sẵn sàng trong thời gian chờ | Xem log helper, `systemctl --user status devqueue.service --no-pager` và journal bên dưới. |
| Verify chưa đủ điều kiện RAM | Kiểm tra ngân sách và `waiting_reason` qua `devq status`; đợi điều kiện RAM phù hợp rồi xác nhận lại. |
| Quota hoặc PID không khớp | Không coi lần đó là triển khai đã xác nhận; đọc log và xử lý tiến trình/dịch vụ đang sở hữu queue. |

Đọc journal của dịch vụ:

```bash
journalctl --user -u devqueue.service -n 80 --no-pager
```

Helper in cả những bước đã hoàn tất trước khi lỗi. Một lần verify thất bại có thể xảy ra sau khi dịch vụ đã được cài và khởi động; helper không tự hủy các tác vụ của bạn để rollback dịch vụ.

## Phạm vi kết quả

Các kiểm tra tự động trên Linux/CI và kết quả cài đặt trên một máy cụ thể là hai nguồn bằng chứng khác nhau. Cần phép kiểm tra thành công tại Ubuntu WSL của bạn để khẳng định quota đã được kernel tại máy đó áp dụng.

Chính sách áp dụng cho các nhóm DevQueue trong tài khoản/distro được quản lý. Nó không điều khiển toàn bộ tiến trình Windows, các distro khác hoặc tác vụ được thực thi qua Docker Desktop/máy chủ khác. Ngân sách WSL tổng vẫn do Windows/WSL Settings quyết định. RAM 70/30 được xét khi cấp lượt, kèm trần cho tác vụ nặng mới; giữ nguyên RAM của tiến trình chung đang chạy đồng nghĩa không thể cam kết tỷ lệ RAM thực dùng luôn đúng 70/30 ở mọi thời điểm.

Nguồn nền tảng: [Microsoft — WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config), [systemd — resource control](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html), [Linux — cgroups v2](https://docs.kernel.org/admin-guide/cgroup-v2.html).
