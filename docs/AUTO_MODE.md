# Chế độ tự động: cài một lần, dùng lệnh bình thường

Từ phiên bản 0.3.0, `python3 scripts/setup_wsl.py` mặc định bật auto mode sau khi cài và xác nhận dịch vụ. Mở **terminal Bash mới trong Ubuntu WSL** rồi làm việc như trước:

```bash
cd ~/code/project
npm test
npm run build
git commit
```

Mỗi terminal tự vào nhóm chung và nhận tên phiên riêng. Các lệnh nặng được nhận diện tự gửi vào hàng đợi, giữ nguyên thư mục chạy, các đối số và môi trường công cụ. Nhiều terminal gửi cùng lúc sẽ luân phiên lượt nặng theo chính sách của bộ điều phối. Thời gian chạy mặc định của một lượt là 1.800 giây (đổi bằng `default_timeout_seconds` trong `config.json`), không tính thời gian chờ.

## Điều gì tự động, điều gì vẫn là cấu hình một lần?

| Việc | Cách thực hiện |
| --- | --- |
| Cài ứng dụng, dịch vụ và tích hợp Bash | Chạy setup một lần trong Ubuntu |
| Đưa terminal mới vào nhóm chung | Tự động khi Bash đọc rc đã cấu hình |
| Đăng ký lệnh test/build được hỗ trợ | Tự động trước khi lệnh bắt đầu |
| Test/lint trong Git hook đang có | Tự động nếu lệnh được hỗ trợ được tìm qua PATH của terminal đã bật auto |
| Khởi động lại dịch vụ đã cài khi cần | Tự động, nếu dịch vụ chưa chạy và không có lỗi phục hồi |
| Bật systemd của WSL khi chưa có | Theo hướng dẫn cài đặt; không tự sửa cấu hình Windows/WSL |
| Chương trình đang chạy từ trước, shell khác, IDE server có sẵn | Khởi chạy lại trong phạm vi quản lý hoặc tích hợp riêng |
| Lệnh riêng của project chưa có trong danh sách | Đăng ký literal rule hoặc dùng `devq run` |

Không cần sửa `package.json` hay Git hook cho các lệnh được hỗ trợ. DevQueue chỉ thêm một khối có dấu nhận diện vào đầu rc của Bash, tạo các lệnh chuyển tiếp riêng cho tài khoản và giữ bản sao cấu hình trước khi thay đổi.

## Lệnh được nhận diện mặc định

| Công cụ | Các dạng chính |
| --- | --- |
| npm | `test`, `t`; `run`/`run-script` với `test`, `build`, `lint`, `check`, `typecheck`, `ci` và biến thể `test:unit`… |
| pnpm, Yarn | Các task cùng nhóm; hỗ trợ một số tùy chọn workspace/directory thông dụng và `yarn workspace NAME …` |
| pytest | `pytest`, `py.test`, `python -m pytest`, `python3 -m pytest` |
| Cargo | `build`, `test`, `check`, `clippy`, `bench` và các alias ngắn thông dụng |
| Go | `test`, `build`, `vet` |
| Make | Target mặc định hoặc nhóm target `all`, `build`, `test`, `check`, `lint`, `typecheck`, `ci`; có thể kèm `clean`/`distclean` |
| CMake/CTest | `cmake --build …`, `ctest …` |
| JavaScript/TypeScript | `jest`, `vitest run`/`vitest --run`, `tsc`, `eslint`, `lint-staged` |
| Python kiểm tra mã | `ruff check`, `mypy`, `pre-commit run` |
| Git | Giữ Git ở phiên thường và truyền PATH tích hợp cho những bước nặng bên trong hook |

Các dạng watch/dev/server, debugger tương tác, lệnh đọc stdin được khai báo rõ, `--help`, `--version`, và tùy chọn đầu lệnh không xác định được giữ ở nhóm chung. Bộ nhận diện không phân tích nội dung script của project: một script tên `test` vẫn có thể tự mở watch mode. Hãy dùng chế độ chạy một lần của test runner cho tác vụ cần xếp hàng.

Auto mode dùng PATH hiện tại để tìm bản công cụ thật, nên tiếp tục chọn đúng bản đang kích hoạt qua nvm hoặc virtualenv. Các hàm Bash giữ đường chuyển tiếp sau khi công cụ quản lý môi trường thay PATH; các hook/tiến trình con dùng shim trong PATH. Alias/function do bạn định nghĩa có thể ưu tiên hơn tích hợp và không bị DevQueue cố ghi đè.

## Git commit và tác vụ lồng nhau

Bạn vẫn gõ `git commit` bình thường, nhập thông điệp hoặc dùng editor. Toàn bộ Git không bị chuyển vào executor không tương tác. Nếu hook hiện có chạy `npm test`, `pytest` hoặc lệnh hỗ trợ khác, bước đó xin lượt và chờ; mã thoát thất bại tiếp tục được trả cho Git. DevQueue không tạo test hoặc hook nếu project chưa có chúng.

Nếu một test gọi tiếp lệnh test/build bên trong, lệnh con dùng **cùng lượt, cùng MemoryMax và cùng thời hạn** của tác vụ cha. Nó không tạo yêu cầu mới rồi chờ chính mình. Tất cả worker con trong lượt cùng chịu ngân sách đã cấp.

## Kiểm tra, bật và tắt

```bash
devq auto status
devq auto status --json
devq status --watch
```

Nếu đã cài ứng dụng/dịch vụ theo cách riêng:

```bash
devq auto enable
```

Sau đó mở terminal Bash mới. Terminal đang chạy không bị di chuyển đột ngột. `auto enable` chạy lại an toàn khi cấu hình đang có đúng dấu nhận diện; nó giữ các rule tùy chỉnh.

Để tắt:

```bash
devq auto disable
```

Lệnh tắt bỏ đúng khối Bash do DevQueue tạo và đặt cấu hình thành disabled. Nó giữ nội dung rc khác, Git hooks và tệp project. Các shim còn nằm trong PATH của terminal cũ chuyển thành gọi thẳng công cụ thật; shell cũ vẫn ở cgroup hiện có cho đến khi đóng. Mở terminal mới để làm việc ngoài phiên auto. `devq run` vẫn dùng được khi chủ động gọi.

Muốn cài dịch vụ nhưng không bật tích hợp shell, dùng `python3 scripts/setup_wsl.py --no-auto`. Tùy chọn này bỏ qua việc thay đổi auto config đang có, không tự tắt cấu hình đã bật ở lần trước; dùng `devq auto disable` nếu cần tắt.

## Đăng ký lệnh riêng

Dùng lệnh thay vì sửa JSON bằng tay; lệnh khóa file, kiểm tra hợp lệ, và tạo shim cho công cụ mới ngay:

```bash
devq auto rule list
devq auto rule add gradle build            # từ giờ `gradle build ...` tự xếp hàng
devq auto rule add -- rollup -c            # đối số bắt đầu bằng - cần dấu --
devq auto rule remove gradle build
devq auto rule add --entrypoint dev-task.sh gate gate-fast   # script gate cho hook agent
devq auto rule import examples/auto-rules.json               # gộp bộ rule dựng sẵn
devq status --outside                                        # thêm CPU của tiến trình ngoài hàng đợi
```

## Tắt tạm điều phối

`devq off` tạo cờ `bypass` trong state-dir: `devq run`, shim auto và hook agent chạy lệnh thẳng, không xếp hàng. `devq on` xóa cờ. Widget Windows có mục menu tương ứng.

- Khi tắt, không còn giới hạn CPU/RAM và giới hạn hai tác vụ nặng song song. Hook agent cũng ngừng chặn, và agent có thể tự chạy `devq off`.
- Cờ không tự hết hạn. Quên `devq on` thì điều phối tắt mãi; `devq status` hiện dòng `COORDINATION OFF` và widget hiện "Bật điều phối (đang tắt)", kể cả khi daemon đã dừng.
- `devq off` ghi vào state-dir mặc định hoặc `DEVQUEUE_STATE_DIR`. Nếu auto dùng `--state-dir` khác, chạy `devq --state-dir <thư mục> off`.

Thêm/xóa lặp lại là no-op. Cách thủ công dưới đây vẫn dùng được.

Cấu hình mặc định là `~/.config/devqueue/auto.json` hoặc `devqueue/auto.json` dưới `XDG_CONFIG_HOME`. Giữ các khóa ứng dụng đang có và thêm vào danh sách `rules`, ví dụ:

```json
"rules": [
  {"tool": "npm", "args": ["run", "verify:all"]},
  {"tool": "just", "args": ["test"]}
]
```

Mỗi rule khớp phần đầu danh sách đối số theo đúng chuỗi literal. Không có wildcard, shell expansion hoặc `eval`. Rule `just` ở trên khớp `just test` và `just test unit`; không khớp `just --verbose test`. `args: []` chủ động đăng ký mọi lần gọi công cụ đó. Rule riêng được ưu tiên hơn bộ lọc mặc định, vì vậy chỉ đăng ký lệnh hữu hạn, không cần nhập liệu.

Chạy lại `devq auto enable`, rồi mở terminal mới để tạo hàm/shim cho công cụ vừa thêm. Nếu đang dùng `--state-dir` hoặc rc riêng, truyền lại đúng cấu hình. Đường dẫn config, state và rc hiện tại được hiển thị bằng `devq auto status --json`.

Để đặt RAM hoặc timeout cho một lần chạy cụ thể:

```bash
devq run --memory 4G --timeout 900 -- npm test
```

## Bộ rule cho lệnh nặng khi lập trình

[`examples/auto-rules.json`](../examples/auto-rules.json) là một bộ rule literal đã dùng thực tế, bổ sung cho danh sách mặc định. Gộp mảng `rules` của nó vào `auto.json`, chạy `devq auto enable` **từ ngoài thư mục repo** để tạo shim cho công cụ mới, rồi mở terminal mới.

| Nhóm | Rule |
| --- | --- |
| Python | `python[3] -m unittest`, `-m coverage`, `-m mypy`, `-m ruff` |
| npm | `run type-check`, `run format:check`, `run e2e`, `run audit:deps`, `run test:coverage` |
| Gọi trực tiếp | `next build`, `prettier --check`, `playwright test` |
| Container, bảo mật | `docker build`, `docker compose build`, `trivy fs|image`, `gitleaks detect|dir|git` |
| Vitest | `node node_modules/vitest/vitest.mjs run` |

Cố ý không đăng ký lệnh chạy lâu hoặc tương tác (`dev`, `start`), lệnh ghi file (`prettier --write`) và lệnh thao tác dữ liệu (`drizzle-kit migrate`). `docker build` chỉ xếp hàng ở bước gọi; phần build chạy trong daemon Docker nên CPU của nó không nằm trong cgroup của devq.

Tiến trình khởi chạy không qua terminal đã bật auto (cron, IDE, daemon chạy từ trước, shell không tương tác) không đi qua shim. Để biết số đo của một job có bị lẫn tải ngoài hàng đợi hay không, chạy song song:

```bash
python3 scripts/outside_monitor.py SESSION 30
```

Script in một dòng mỗi khi có nhóm tiến trình ngoài devq vượt ngưỡng CPU, và dòng tổng kết (số giây lẫn tải, đỉnh CPU ngoài devq) khi job kết thúc. Log đầy đủ ở `<state-dir>/outside-monitor.log`.

## Không để lệnh nặng nào lọt hàng đợi

Shim theo `PATH` chỉ bắt được lệnh gọi qua `PATH` trong shell đã thừa hưởng nó. Ba đường vẫn lọt, đều đã gặp thật:

1. **Đường dẫn đầy đủ** (`.venv/bin/python3 -m unittest`, `./node_modules/.bin/vitest run`) hoặc virtualenv đứng trước shim trong `PATH`.
2. **Script gate gọi bằng `bash script`** (`bash scripts/dev-task.sh gate-fast`), vì `bash` không thể có shim; script rồi tự bung hàng chục tiến trình (`xargs -P 20`).
3. **Shell không tương tác của agent** (Claude Code, Codex), không nạp hàm Bash của auto mode.

Tiến trình đã chạy trong `/init.scope` không thể chuyển sang cgroup của devq sau đó (cgroup v2 cần quyền ghi ở tổ tiên chung), nên chỗ chặn được là **trước khi lệnh chạy**. DevQueue có ba lớp bổ sung cho shim:

| Lớp | Lệnh | Việc làm |
| --- | --- | --- |
| Hook cho agent | `devq auto agents enable` | Đăng ký hook `PreToolUse` ở mức người dùng cho Claude Code (`~/.claude/settings.json`) và mọi thư mục Codex (`~/.codex*/hooks.json`). Lệnh nặng chưa qua hàng đợi bị từ chối kèm đúng lệnh `devq run -- …` để chạy lại |
| Phát hiện | `devq outside` | Đo CPU thật của tiến trình ngoài cgroup của devq trong vài giây, gộp theo tên, in nguồn và RAM; mã thoát 3 khi có nhóm vượt ngưỡng |
| Script tự xếp hàng | xem dưới | Script gate mở đầu bằng `devq run` khi chưa ở trong lượt |

**Hook chỉ từ chối, không viết lại lệnh.** `updatedInput` chỉ đi kèm `allow`, mà `allow` bỏ qua hộp xác nhận quyền của người dùng cho lệnh đó. Hook thoát mã 0 trong mọi trường hợp lỗi: cả hai agent coi mã 2 là *chặn*, nên lệnh đăng ký có dạng `… agent-hook 2>/dev/null || exit 0` để launcher cũ, thiếu hoặc hỏng không bao giờ chặn nhầm. Đầu ra chỉ gồm ba trường `hookEventName`, `permissionDecision`, `permissionDecisionReason`, vì Codex coi trường lạ là hook lỗi rồi vẫn chạy công cụ. Codex yêu cầu duyệt hook bằng `/hooks` (băm nội dung), và hiện chưa chặn được mọi lời gọi shell; Claude Code cần khởi động lại phiên để nạp hook. Gỡ bằng `devq auto agents disable`; bản gốc cấu hình nằm cạnh file dưới dạng `*.devq-backup`.

Hook nhận diện: đoạn lệnh nối bằng `&&`, `;`, `|`; `bash -c`/`-lc`; `xargs … cmd`; tiền tố `VAR=…`, `env`, `time`, `timeout N`; từ khóa `then`/`else`/`do`; đường dẫn đầy đủ; và **entrypoint** (script gate). Khai thêm entrypoint trong `auto.json`:

```json
"entrypoints": [{"script": "dev-task.sh", "args": ["gate", "gate-fast"]}, {"script": "vitest-ci.sh", "args": []}]
```

`args: []` nghĩa là mọi lần gọi script đó. Tắt hook mà không gỡ đăng ký bằng `"agent_hook": false`. Giới hạn: hook chỉ đọc chuỗi lệnh, không mở rộng `$(…)`, biến hay heredoc, nên lệnh tạo ra động có thể không bị bắt; `devq outside` là lưới an toàn cho phần đó.

Danh mục `examples/auto-rules.json` mở rộng thêm các công cụ build/test/quét nặng ngoài hệ sinh thái Node/Python (Gradle, Maven, sbt, Bazel, Ninja/Meson, .NET, Swift, Flutter/Dart, Bundler/Composer, Turborepo/Nx, Cypress, tox/nox, pyright/pylint, Terraform/OpenTofu plan, Semgrep, Snyk, OSV, Syft/Grype, Sonar). Cố ý không đăng ký chế độ chạy mãi: `webpack serve`, `vite dev`, `turbo run dev`, `mocha --watch`, `flutter run`. Giới hạn của devq là 128 rule.

Nguồn tham khảo: [Claude Code hooks](https://code.claude.com/docs/en/hooks) (đầu vào/đầu ra `PreToolUse`, mã thoát 2, `updatedInput` đi kèm `allow`, quyền ưu tiên `deny`), [Codex hooks](https://learn.chatgpt.com/docs/hooks) (cùng định dạng, `~/.codex/hooks.json`, duyệt hook, trường lạ làm hook lỗi), [Gradle](https://blog.gradle.org/gradle-vs-bazel-jvm) và [Bazel](https://bazel.build/configure/build-performance-breakdown) về mức dùng CPU/RAM của build JVM, [systemd.resource-control](https://man7.org/linux/man-pages/man5/systemd.resource-control.5.html) về `MemoryMax`/`CPUWeight`.

## Khi dịch vụ không sẵn sàng

Nếu dịch vụ đã cài nhưng chưa chạy, auto mode yêu cầu systemd khởi động lại rồi chờ một khoảng thời gian hữu hạn. Nếu không vào được nhóm chung, terminal hiển thị cảnh báo và mở một shell dự phòng để bạn có thể chẩn đoán. **Shell dự phòng chưa được quản lý**; tác vụ nặng được nhận diện vẫn báo lỗi nếu chưa có hàng đợi, không tự chạy ngoài chính sách.

```bash
devq doctor
devq auto status
systemctl --user status devqueue.service --no-pager
```

Không coi một terminal có biến môi trường `DEVQUEUE_SESSION` là bằng chứng đã được quản lý: chương trình kiểm tra cgroup thật. Quota CPU/RAM do cùng backend đã có đảm nhận; auto mode bổ sung đường đăng ký và tạo phiên.

## Phạm vi và giới hạn

Auto mode hiện hỗ trợ Bash tương tác nạp rc đã cấu hình. Login Bash cần cấu hình profile của bạn nạp `.bashrc` như Ubuntu mặc định; `bash --norc`, shell khác hoặc startup riêng cần tích hợp phù hợp. Các lệnh gọi bằng đường dẫn tuyệt đối, alias/function thay thế, công cụ tự bỏ PATH, và IDE/agent server đã chạy trước khi bật auto có thể không đi qua wrapper. Terminal tích hợp của IDE được quản lý nếu nó mở Bash mới và đọc rc này; điều đó không tự chuyển toàn bộ IDE server đang chạy vào nhóm chung.

Chính sách vẫn là tối đa hai lượt nặng song song, mỗi lượt n/2−1 CPU khi hoạt động, chung 100% khi rảnh. RAM được xét đồng thời khi cấp lượt với dự phòng và trần cho tác vụ nặng mới. RAM của phiên đang chạy không bị hạ để cưỡng ép tỷ lệ thực dùng. Windows, distro khác, Docker Desktop hoặc máy chủ từ xa nằm ngoài phạm vi các cgroup này.

Kiểm chứng tự động có hai lớp: unit test cho phân loại/lookup/tích hợp và `scripts/verify_auto.py` trên systemd thật trong CI. Lớp CI mở hai Bash tương tác, chạy lệnh test thông thường, xác nhận tuần tự/cgroup/lượt lồng, chạy Git hook thành công rồi thất bại, và xác nhận tắt auto hoàn nguyên rc. CI trên Ubuntu không thay thế bước xác nhận kernel trên máy WSL của người dùng.

Nguồn nền tảng: [Bash startup files](https://www.gnu.org/software/bash/manual/html_node/Bash-Startup-Files.html), [Git hooks](https://git-scm.com/docs/githooks), [systemd-run](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html).

## Giám sát thường trực lệnh lọt ngoài hàng đợi

Hook và shim chỉ chặn trước khi chạy; lệnh do một hook khác khởi chạy (ví dụ hook commit chạy `dev-task.sh gate-fast`), phiên chưa nạp hook hay lệnh gõ tay vẫn có thể lọt. Bộ theo dõi ghi lại để tìm cách xử lý:

- `devq watch-service-install` cài dịch vụ systemd người dùng `devqueue-watch.service` (luôn chạy, khởi động cùng phiên). Gỡ: `devq watch-service-uninstall`.
- Mỗi đợt tải ngoài hàng đợi vượt ngưỡng (mặc định 150% CPU, lấy mẫu 10 giây) được ghi một dòng vào `<state-dir>/outside.log` (JSON, `0600`, xoay vòng 1 MiB): chương trình, % CPU, số tiến trình, RAM, thư mục làm việc, **chuỗi tiến trình cha** và "nguồn gốc" (script/hook ngoài cùng đã bung ra). Chỉ ghi bốn từ đầu của mỗi dòng lệnh để tránh lộ bí mật.
- `devq outside --summary [--lines N]` gom theo (chương trình, nguồn gốc), xếp theo số đợt, để xử lý nguồn lọt lớn nhất trước.
- Chạy tay ở nền trước: `devq outside --watch [--interval S] [--threshold P]`.
