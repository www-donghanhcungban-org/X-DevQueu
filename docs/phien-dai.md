# Chạy một tác vụ đến khi xong trong cùng phiên

Trong phiên tương tác của Codex hoặc Claude Code có hỗ trợ Goals, đặt một mục tiêu kiểm được. Có thể dùng lệnh sau cho một lỗi trong installer.

```text
/goal Sửa lỗi cài vào đường dẫn có khoảng trắng. Hoàn tất khi cài mới và cài lại đều qua ca tái hiện, giữ tệp người dùng và bash scripts/gate.sh trả 0.
```

## Thực thi hết kế hoạch

Khi người dùng đã giao thực hiện, xếp các bước theo phụ thuộc và nêu cách kiểm tra kết quả. Bắt đầu ngay bước đủ điều kiện. Quy trình này cũng dùng được khi CLI chưa hỗ trợ `/goal`. [Codex Goals](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex) · [Claude Code Goals](https://code.claude.com/docs/en/goal)

1. Làm bước trong phạm vi và quyền hiện có. Kiểm kết quả trước khi đánh dấu xong. Nếu lỗi có thể khắc phục, chẩn đoán, sửa và kiểm lại.
2. Nếu một bước cần quyền mới, dữ liệu hoặc quyết định từ người dùng, ghi rõ điều còn thiếu và bước phụ thuộc. Làm tiếp mọi việc độc lập, kể cả chuẩn bị bản thay đổi để người dùng duyệt. Trong lúc CI hoặc review tự động chạy, làm việc còn lại rồi quay lại lấy kết quả.
3. Cuối mỗi vòng, rà **từng mục chưa xong**. Nếu kết quả mới đã mở được bước nào, chạy bước đó trong cùng phiên. Khi mọi tiêu chí đã đạt, báo kết quả kiểm. Khi chỉ còn việc cần người, gom các yêu cầu thành một lần bàn giao, nêu mỗi câu trả lời hoặc quyền mới sẽ mở được bước nào.
4. Nếu phiên chạm giới hạn thực thi, lưu phần đã kiểm và phần còn mở trong `PROGRESS.md`. Khi tiếp tục, đối chiếu với trạng thái thực tế và làm tiếp từ bước đủ điều kiện đầu tiên.

Ví dụ, kế hoạch gồm cập nhật mẫu ruleset, áp dụng qua API, cài thử vào repo trống và kiểm CI. Nếu API trả 403 vì thiếu quyền quản trị, đánh dấu bước áp dụng và xác minh ruleset đang chạy là chờ quyền. Tiếp tục cài thử, chạy gate và theo dõi CI. Cuối vòng mới yêu cầu quyền cho bước còn vướng. Khi có quyền, áp dụng mẫu và đọc lại ruleset để xác nhận.

## Giữ phần đầu prompt ổn định

- Giữ model và bộ công cụ của phiên chính ổn định khi còn phù hợp. Chọn model riêng cho phần việc giao theo [hướng dẫn điều phối](dieu-phoi.md). Codex đọc hướng dẫn chung ở `AGENTS.md`. Claude Code đọc cùng nội dung qua `CLAUDE.md`. Đưa yêu cầu mới, SHA, giờ chạy và kết quả công cụ vào cuối hội thoại. Khi tự dựng request API, giữ cả nội dung lẫn thứ tự chỉ dẫn và định nghĩa tool nhất quán. Nhà cung cấp so khớp chính xác phần đầu đủ dài theo model. [OpenAI Prompt Caching](https://developers.openai.com/api/docs/guides/prompt-caching) · [Claude Code Prompt Caching](https://code.claude.com/docs/en/prompt-caching)
- Dùng lại kết quả đã kiểm khi đầu vào còn hiệu lực. Với lỗi CI, lấy tên job, đoạn lỗi đầu tiên và mã thoát. Chỉ mở thêm log hoặc tệp khi cần chẩn đoán. Việc này giảm cả dữ liệu mới đi vào context lẫn phần phải gửi lại ở lượt sau.
- Khi context gần đầy, cập nhật vài dòng trong `PROGRESS.md` tại một mốc công việc. Ghi tiêu chí còn thiếu, nhánh/SHA và thay đổi chưa commit, phép kiểm gần nhất, bước kế. Để runtime tự nén khi cần. Sau nén, đối chiếu ghi chú với `git status`, diff và trạng thái CI rồi tiếp tục. Nếu CLI bị ngắt, chọn đúng phiên bằng `codex resume <session-id>` hoặc `claude --resume <session-id>`. Cache có thể phải ghi lại sau khi nén hoặc sau một khoảng nghỉ. [Codex CLI](https://developers.openai.com/codex/cli/reference/) · [Claude Code sessions](https://code.claude.com/docs/en/sessions)

## Chọn thời hạn theo khoảng nghỉ

TTL là thời gian một mục cache có thể phục vụ lượt sau. Một phiên kéo dài cả ngày vẫn có thể dùng TTL ngắn nếu các lượt nối tiếp đủ gần. Khi tác vụ thường chờ CI hoặc review lâu, thử TTL dài trên cùng loại công việc và so cả phí ghi cache. Giữ cấu hình mặc định của dự án cho tới khi có số đo.

- **Claude Code** tự quản lý cache. Từ v2.1.242, với model và nhà cung cấp hỗ trợ, có thể thử riêng cho hội thoại chính bằng `CLAUDE_CODE_PROMPT_CACHE_TTL=1h claude`. Nếu tự gọi Messages API, dùng `cache_control` ở cấp request cho hội thoại nối tiếp, hoặc đặt breakpoint sau phần chung. [Claude Code TTL](https://code.claude.com/docs/en/prompt-caching#choose-the-ttl-yourself) · [Claude API](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- **OpenAI Responses API** tự tái sử dụng prefix đủ điều kiện. Khi ứng dụng tự tạo request, kiểm tra tùy chọn của model. Các model mới có thể hỗ trợ `prompt_cache_options.ttl`, một số model trước đó dùng `prompt_cache_retention`. Các trường này thuộc request API. Codex quản lý request của CLI. [OpenAI Prompt Caching](https://developers.openai.com/api/docs/guides/prompt-caching)

## Đo trên công việc đã hoàn tất

So các lần chạy có cùng model, công cụ, đầu vào và tiêu chí đạt. Tách lượt đầu, các lượt liên tiếp và lượt sau khi nghỉ hoặc nén. Cộng số token đọc từ cache rồi chia cho tổng input của các request để tính tỷ lệ đọc cache cho cả phiên.

| Nguồn | Token đọc từ cache | Tổng input |
|---|---|---|
| OpenAI Responses, trong `usage` | `input_tokens_details.cached_tokens` | `input_tokens` đã gồm phần cache |
| Claude Messages, trong `usage` | `cache_read_input_tokens` | `input_tokens + cache_creation_input_tokens + cache_read_input_tokens` |

Với Codex CLI, `codex exec --json` trả số đếm ở sự kiện `turn.completed`, gồm `usage.cached_input_tokens`. Với Claude Code, xem `/usage`. Từ v2.1.251, dòng **Prompt cache (main)** hiển thị tỷ lệ đọc cache của hội thoại chính. Ghi thêm token đầu ra, phí đọc/ghi, thời gian và kết quả kiểm. Token đọc từ cache vẫn chiếm chỗ trong cửa sổ ngữ cảnh. Tỷ lệ đọc cache cao tự nó chưa cho biết chi phí của cả tác vụ. [Codex JSONL](https://developers.openai.com/codex/noninteractive/) · [Claude Code usage](https://code.claude.com/docs/en/costs) · [OpenAI usage](https://developers.openai.com/api/docs/guides/prompt-caching)

### Ghi số liệu ở dự án đích

Chọn một tác vụ có lệnh kiểm kết quả và một model có phiên bản xác định. Chạy từ hai checkout có cùng trạng thái ban đầu của tác vụ. Đổi cấu hình muốn đo giữa hai lần. Đặt `TASK`, `MODEL` và thư mục kết quả tuyệt đối `SAMPLES` dùng chung ở ngoài working tree.

```bash
# Trong checkout trước thay đổi
printf '%s\n' "${TASK:?}" | python3 scripts/token_usage.py record codex "${MODEL:?}" "${SAMPLES:?}/before-1.json"
# Trong checkout sau thay đổi
printf '%s\n' "${TASK:?}" | python3 scripts/token_usage.py record codex "${MODEL:?}" "${SAMPLES:?}/after-1.json"
python3 scripts/token_usage.py compare "$SAMPLES/before-1.json" "$SAMPLES/after-1.json"
```

Mỗi lệnh `record` bắt đầu một phiên mới và để CLI chạy tác vụ đến khi kết thúc. Dùng `claude` ở cả hai lệnh để đo Claude Code. Nếu checkout cũ chưa có công cụ, gọi cùng bản script bằng đường dẫn tuyệt đối từ mỗi checkout. Công cụ hiển thị câu trả lời để đối chiếu với lệnh kiểm. Tệp JSON chỉ lưu tên CLI, model yêu cầu, thời gian và bộ đếm khi CLI thành công. Mỗi lần chạy cần một tên tệp mới.

Codex báo tổng lũy kế của thread ở `turn.completed` cuối. Claude Code báo tổng trong `result.usage`. `uncached_input_tokens` bằng tổng input trừ token đọc từ cache, gồm cả phần phải ghi cache mới. Số `*_saved` dương nghĩa là bản sau dùng ít hơn. Phí ghi cache, giá model và output ảnh hưởng đến số tiền thực trả. Chỉ so các lần cùng đạt tiêu chí. Khi lặp lại, đổi thứ tự trước/sau và giữ điều kiện nghỉ tương đương.

### Kết quả đã đo

Trong phép thử cục bộ bằng llama.cpp và SmolLM2-135M, hai cách đặt số thứ tự lượt đều dùng 15.672 token input và 48 token output cho 24 lượt. Đặt số thứ tự ở đầu prompt khiến model phải xử lý mới 15.559 token. Đặt ở cuối sau phần chung giảm xuống 1.158. Hai lần chạy mỗi cấu hình cho cùng kết quả. Ở lượt 13, sau khi thay lịch sử bằng cùng một bản tóm tắt, số token đọc lại từ cache lần lượt là 5 và 541 trên tổng 574.

Phép thử dùng phản hồi cố định `OK` để cô lập ảnh hưởng của vị trí prompt. Các lượt chạy liên tiếp trên một máy. Thời hạn cache, chất lượng sửa mã và hóa đơn Codex/Claude cần số liệu riêng. Dữ liệu từng lượt, phiên bản model và lệnh chạy lại nằm trong [bộ số đo của Base-AI-Coding](https://github.com/donghanhcungban/Base-AI-Coding/tree/main/benchmarks).
