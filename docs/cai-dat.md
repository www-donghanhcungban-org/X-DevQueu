# Cài đặt

Yêu cầu Bash, Git và Python 3.10 trở lên. Từ checkout Base-AI-Coding, chạy `bash scripts/install.sh <dự-án> --plan` để xem trước. Bỏ `--plan` để cài. Installer giữ các tệp đích đã có và báo khi gặp thư mục đích là liên kết tượng trưng.

1. Thay phần mẫu trong `project_checks` ở `scripts/gate.sh` bằng lệnh kiểm thật của dự án. Cài Ruff bằng `python3 -m pip install -r .github/lint/requirements.txt`, rồi chạy `bash scripts/gate.sh`.
2. Tích hợp hook theo hướng dẫn dưới đây. Nếu đã có `.gitignore`, thêm các mẫu cần cho bí mật và trạng thái cục bộ. Chỉ commit `.env.example` với giá trị mẫu.
3. Thiết lập các check bắt buộc theo phần GitHub bên dưới.

## GitHub Actions và ruleset

- Giữ `quality`, `pr-title` và `gitleaks` trên mọi PR. Nếu nhánh mặc định có tên khác `main`, đổi `push.branches` trong `.github/workflows/ci.yml` và `.github/workflows/secret-scan.yml` theo nhánh của dự án. Ruleset tự xác định nhánh mặc định.
- Cổng chất lượng ưu tiên lượt mới nhất của mỗi PR và mỗi nhánh sau khi push. Gitleaks quét các commit mới của từng lượt push, quét toàn bộ khi thiếu mốc so sánh, và chạy toàn bộ lịch sử vào lịch tuần hoặc qua nút **Run workflow**. Git vẫn tải đầy đủ lịch sử cho job Gitleaks để lấy đúng khoảng commit, kể cả với PR từ fork.
- Giữ check bắt buộc tự chạy kể cả khi PR chỉ sửa tài liệu. Với dự án cài nhiều phụ thuộc, đo thời gian cài trước khi bật cache của trình quản lý gói theo lockfile của dự án. Job Base-AI-Coding chỉ tải một wheel Ruff.

### Áp dụng qua API

Chạy từ checkout dự án đích với `gh` đã đăng nhập bằng tài khoản có quyền Administration trên repo. Xác nhận `nameWithOwner` và nhánh mặc định trước khi ghi.

```bash
gh repo view --json nameWithOwner,defaultBranchRef
repo="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
gh api --method PATCH "repos/$repo" \
  -F allow_squash_merge=true \
  -F allow_merge_commit=false \
  -F allow_rebase_merge=false \
  -F allow_auto_merge=false \
  -f squash_merge_commit_title=PR_TITLE
```

Khi các check `quality`, `pr-title` và `gitleaks` đã xanh trên một PR, xem ruleset hiện có bằng `gh api "repos/$repo/rulesets"`. Nếu nhánh mặc định chưa có ruleset tương đương, nhập qua Settings → Rules → Rulesets hoặc chạy:

```bash
gh api --method POST "repos/$repo/rulesets" --input .github/rulesets/main.json
```

Với repo đã có ruleset, gộp các check còn thiếu vào ruleset hiện có và giữ các yêu cầu review của dự án. Repo riêng cần gói GitHub hỗ trợ ruleset. Bản mẫu (`.github/rulesets/main.json`, đồng bộ với ruleset `protect-main` đang dùng) bắt buộc 10 check: `quality`, `gitleaks`, `pr-title`, `Coverage (100% branch)` và `Python 3.10` đến `Python 3.15`. Với dự án đích, giữ lại các check tương ứng với workflow của dự án. Bản mẫu cũng yêu cầu giải quyết các luồng review đang mở và không bắt buộc cập nhật nhánh PR sau mỗi lần `main` đổi. Ruleset không giới hạn kiểu merge (cho phép cả merge và rebase) và không gắn check vào `integration_id` nào; việc chỉ cho squash do cài đặt repo ở bước PATCH phía trên (`allow_merge_commit=false`, `allow_rebase_merge=false`). Muốn ruleset tự chặn, đặt `allowed_merge_methods` thành `["squash"]` trước khi nhập.

[GitHub Actions concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency) · [REST repositories](https://docs.github.com/en/rest/repos/repos#update-a-repository) · [REST rulesets](https://docs.github.com/en/rest/repos/rules#create-a-repository-ruleset) · [Gitleaks và khoảng commit](https://github.com/gitleaks/gitleaks#git)

## Tích hợp hook có sẵn

- **Claude Code.** Gộp các mục `PreToolUse` và `permissions.deny` từ `.claude/settings.json` vào cấu hình hiện tại. Quyền Bash và sửa tệp dùng cơ chế mặc định của Claude Code. Dùng `BASELINE_EDIT_GUARD_ASK=1` nếu muốn guard hỏi khi sửa tệp nhạy cảm như workflow hoặc migration.
- **Codex.** Gộp mục `PreToolUse` từ `.codex/hooks.json`. Chạy trong repo Git và dùng `/hooks` để tin cậy hook, kể cả sau khi nội dung hook thay đổi. Adapter dùng lại guard Claude Code. Guard kiểm theo mẫu và chỉ chạy với sự kiện mà công cụ phát ra. Dùng quyền và sandbox của công cụ để giới hạn truy cập.
- **Git.** Installer thêm `commit-msg` và `pre-push` tại gốc repo khi Git dùng thư mục hook mặc định. Khi đã có hook, dùng `git config --show-origin --get core.hooksPath` và `git rev-parse --git-path hooks` để tìm nơi tích hợp. Chuyển đường dẫn thông điệp cho `commit-msg`. Chuyển đối số và toàn bộ stdin cho `pre-push`. Nếu nhánh chính tên khác `main` hoặc `master`, đặt `BASELINE_MAIN_BRANCH` cho hook.

Sau khi gộp, chạy `bash scripts/gate.sh config` và xem các cảnh báo đăng ký hook.

## Nâng cấp từ bản cũ

Để dùng [quy trình phiên dài](phien-dai.md) với dự án đã cài, chạy lại installer để nhận tài liệu mới, rồi gộp quy tắc điều phối model và thực thi hết kế hoạch từ `AGENTS.md` nguồn vào luật hiện có và đối chiếu `docs/phien-dai.md` với bản nguồn.

Nếu dự án đã có `GEMINI.md`, gộp dòng `@./AGENTS.md` khi cần nạp luật chung cho Gemini CLI.

Installer giữ cấu hình và dữ liệu hiện có. Gộp hướng dẫn và gate mới, giữ lệnh dự án trong `project_checks`. Đối chiếu quyền Claude Code nếu cấu hình cũ có `permissions.allow` cho Bash hoặc sửa tệp. Gỡ đăng ký `SessionStart`, `PreCompact`, `PostCompact` và `SubagentStop` do Baseline cũ thêm trước khi dọn script tương ứng. Chuyển ghi chú cần giữ từ checkpoint hoặc sổ nợ cũ vào `PROGRESS.md` hoặc issue và giữ `.baseline-state/` ngoài Git.
