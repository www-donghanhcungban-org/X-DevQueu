# Tích hợp tự đăng ký vào hàng đợi

Từ 0.3.0, setup mặc định bật [auto mode cho Bash](../docs/AUTO_MODE.md). Mở terminal mới và chạy `npm test`, `pytest`, `cargo test` hoặc `git commit` như thường lệ; lệnh nặng hỗ trợ sẽ tự xin lượt. Không cần sửa scripts/hooks cho trường hợp này.

Các đoạn dưới là ví dụ tích hợp rõ ràng khi không dùng Bash auto, khi cần đặt RAM/timeout hoặc môi trường không giữ PATH tích hợp. DevQueue không tự ghi đè scripts hay Git hooks của project.

## npm: bọc test và build

Trước hết, chuyển lệnh test/build thực tế của bạn sang tên script riêng. Ví dụ này dùng `node --test`; giữ nguyên công cụ đang có trong project nếu khác:

```json
{
  "scripts": {
    "test:raw": "node --test",
    "test": "devq run -- npm run test:raw",
    "build:raw": "tsc -p tsconfig.json",
    "build": "devq run -- npm run build:raw"
  }
}
```

Sau đó, `npm test` và `npm run build` tự chờ lượt. Lệnh `tsc` chỉ phù hợp với project đã dùng TypeScript; thay nó bằng lệnh build hiện tại của bạn.

Đừng đặt `test` thành `devq run -- npm test`, vì script sẽ tự gọi lại mình.

## Các công cụ khác

```bash
devq run -- python3 -m pytest
devq run -- cargo test
devq run -- go test ./...
devq run -- make test
```

Đây là ví dụ cách bọc lệnh, không phải yêu cầu cài thêm tất cả công cụ. Nếu một project có sẵn script kiểm tra, bọc script đó là đủ.

## Git hook hiện có

Nếu project đang có bước kiểm tra trước commit, thay riêng lệnh nặng bằng lệnh bọc tương ứng. Ví dụ:

```sh
devq run -- npm run checks:raw || exit "$?"
```

Nếu hook đang chạy nhiều bước nhẹ và nặng, có thể xếp toàn bộ chuỗi kiểm tra nặng vào một lượt:

```sh
devq run -- sh -c 'npm run lint:raw && npm run test:raw' || exit "$?"
```

Giữ nguyên mã thoát thất bại: Git dùng kết quả của pre-commit hook để quyết định có tiếp tục commit hay không. Không thêm `|| true` để bỏ qua kết quả. Hook cần tìm thấy `devq` trong `PATH`; với môi trường GUI không nạp PATH của shell, dùng đường dẫn đầy đủ đến `~/.local/bin/devq` đã mở rộng phù hợp với tài khoản.

Không tự thay đổi `core.hooksPath` nếu project đang dùng Husky, pre-commit hoặc một bộ quản lý hooks khác. Gộp lệnh vào cấu hình của hệ thống đang có.

## Terminal hoặc agent của mỗi phiên

Mở shell cho từng phiên:

```bash
devq session --name phien-a -- bash
```

Trong shell đó, chạy agent hoặc công cụ của bạn. Các tác vụ nhẹ sinh ra trong nhóm sẽ dùng chung ngân sách CPU với những phiên khác. Khi một script gọi `devq run`, tác vụ nặng được bộ điều phối khởi chạy trong nhóm nặng riêng (mỗi tác vụ tối đa n/2−1 CPU) và gắn với đúng tên phiên.

Các lệnh cấp lượt lồng nhau trong một tác vụ đang chạy dùng chung lượt hiện tại. Chúng không có thêm một ngân sách CPU hay bộ nhớ riêng. Nếu các nhánh con chạy song song, tổng của chúng vẫn chịu giới hạn của lượt đang chạy.

## Tránh thay đổi bản mã khi tác vụ đang chờ

Hàng đợi giữ lệnh và thư mục chạy, không tự chụp một bản sao mã nguồn. Nếu sửa file trong khi test đang chờ, tác vụ sẽ đọc nội dung có trên đĩa lúc nó thực thi. Với các phiên độc lập cùng repository, dùng working tree riêng hoặc quy tắc khóa công việc tương ứng để kết quả test phản ánh đúng bản mã cần kiểm tra.

## Kiểm tra nhanh bằng hai phiên

Trong hai terminal đã vào nhóm chung, gửi hai lệnh tính toán thử trong thời gian ngắn:

```bash
devq run -- python3 -c 'import time; end=time.monotonic()+5; x=0; exec("while time.monotonic()<end: x += 1")'
```

Quan sát `devq status --watch`: tối đa hai tác vụ chạy song song, tác vụ thứ ba (nếu gửi thêm) chờ đến khi có chỗ trống. Đây là phép thử thứ tự cấp lượt; chương trình một luồng này không tạo đủ tải để xác nhận trần n/2−1 CPU trên máy có nhiều CPU logic. Dùng workload đa luồng thực tế của project để đánh giá hiệu năng sau đó.

## Nguồn

- [Git hooks](https://git-scm.com/docs/githooks)
- [systemd resource control](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html)
