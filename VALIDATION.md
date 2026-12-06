# Kiểm chứng X-DevQueu

Kết quả kiểm thử được gắn với **commit cụ thể** trong [GitHub Actions](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml). Tag phát hành trỏ tới commit đã vượt các bước bắt buộc; `release-manifest.json` ghi cùng commit và checksum của gói tải xuống.

## Các bước bắt buộc trước khi phát hành từ 0.2.0

| Bước | Kiểm tra | Môi trường |
| --- | --- | --- |
| `unittest` | Hàng đợi, ngân sách RAM, tiến trình con thật, daemon/CLI qua socket, phục hồi, bộ thiết lập và đóng gói | Ubuntu 24.04, Python 3.10 và 3.12 |
| `kernel-enforcement` | Cài qua helper thật, cài lặp lại không restart, CPU mỗi tác vụ n/2−1 (nhóm nặng 2 × n/2−1) rồi chung 100, MemoryMax, common scope lồng nhau, heavy job lồng nhau, hai lượt chạy song song và lượt thứ ba phải chờ | Ubuntu 24.04 với systemd user manager và cgroups v2 thật |
| `release` | Tạo ZIP/TAR.GZ từ đúng Git commit; kiểm checksum, đủ tệp và cài vào đường dẫn có khoảng trắng | Ubuntu 24.04, prefix tạm |

Job kiểm chứng kernel không dùng backend `plain-test`, không thay controller bằng mock và không bỏ qua bước enforcement nếu thiếu quyền. Nếu một gate thất bại, gói mới không được phát hành. Kết quả và diagnostics nằm trong workflow run tương ứng.

## Bằng chứng nền đã có

Commit ban đầu `0516b92836562f4ac9c8b2f4114480d6eb7c097e` đã chạy **67/67 ca, không skip**, trên cả Python 3.10 và 3.12 tại [run 47511986411](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/runs/47511986411). Kết quả này bao gồm daemon/CLI dùng Unix socket và tiến trình con thật, nhưng chưa kiểm tra kernel enforcement. Pipeline 0.2.0 thêm gate systemd/cgroup thật để khép phần còn thiếu này.

Bản 0.2.0, commit `1c6a736d4d6eed704475d0878af16f9944578ca1`, đã đạt **95/95 ca trên cả hai phiên bản Python** và toàn bộ gate kernel/phát hành tại [run 47513138301](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/runs/47513138301). Kernel đo được 2,8 CPU cho nhóm nặng và 1,2 CPU cho nhóm chung trên năng lực 4 CPU; sau lượt, nhóm chung trở lại 4 CPU. MemoryMax mỗi job là 64 MiB; các trần RAM của nhóm chung không đổi; hai lần setup giữ nguyên PID daemon. Từ 0.2.1, phép nghiệm thu còn thử khởi chạy phiên chung trực tiếp từ terminal gọi setup.

Môi trường biên soạn mã riêng không cho tạo socket AF_UNIX và không có systemd user manager/cgroup v2 dùng được. Khi chạy bộ kiểm thử trong môi trường đó, nhóm socket bị skip có lý do rõ ràng. Không dùng số ca pass ở môi trường này để suy ra ứng dụng đã chạy trên WSL.

## Các hành vi được bao phủ

- Một tác vụ nặng mỗi lượt; công bằng giữa các phiên và FIFO trong phiên.
- Chỉ cấp sau khi trạng thái đã được lưu; môi trường thực thi không nằm trong metadata bền vững.
- Cả CPU lẫn RAM đều đủ điều kiện mới chạy; đo lại RAM sát lúc tạo tiến trình.
- Thiếu RAM hoặc nhóm chung vượt phần admission thì chờ; không hạ RAM đã cấp cho phiên đang chạy.
- Truyền đối số nguyên vẹn; giữ mã thoát và log; timeout/hủy phải dọn cả tiến trình con trước lượt sau.
- Phục hồi từ định danh launcher đã ghi bền vững; chặn cấp mới nếu chưa xác nhận dọn scope.
- Một policy daemon cho mỗi tài khoản, kể cả dùng nhiều đường dẫn state.
- Lệnh nặng gọi lồng dùng cùng grant/cgroup; common session mới không đưa trần CPU chung về 100% khi một lượt nặng đang chạy.
- Hiển thị giá trị quota đo từ kernel; không suy đoán 100% khi phục hồi còn chặn.
- Helper không cập nhật mã bên dưới daemon đang chạy hoặc tự hủy tác vụ để cài.
- Archive lấy dữ liệu từ Git commit, loại thay đổi chưa commit, tệp ngoài Git và metadata `.git`.

## Nghiệm thu bắt buộc trên WSL đích

Ubuntu trên GitHub runner không phải kernel WSL của người dùng. Trên **Ubuntu WSL 2 của máy Windows cần dùng**, chạy:

```bash
python3 scripts/setup_wsl.py
```

Hoặc với bản đã cài, khi hàng đợi trống:

```bash
devq doctor
python3 scripts/verify_wsl.py
```

Verifier trước hết khởi chạy một phiên chung từ chính terminal đang dùng và xác nhận tiến trình vào đúng cgroup. Sau đó nó tạo một tác vụ nhỏ, đọc `cpu.max` của hai nhóm và `memory.max` của scope tác vụ, rồi xác nhận nhóm chung về 100% sau khi hoàn tất. Đây là xác nhận hạn mức kernel, không phải benchmark xung nhịp, độ trễ hay hiệu năng ổ đĩa. Chỉ đầu ra thành công trên máy đích mới là bằng chứng triển khai WSL của máy đó đạt.

## Giới hạn của cam kết RAM

RAM 70/30 là ngân sách khi xét cấp lượt và trần của tác vụ nặng mới. RAM được xét từ `MemAvailable`, giới hạn/headroom cgroup, lượng dùng nhóm chung và phần dự phòng. DevQueue không thu hồi hoặc hạ hạn mức RAM của phiên đang chạy. Điều đó không đồng nghĩa giữ cứng tỷ lệ RAM thực dùng từng thời điểm khi nhóm chung hoặc chương trình ngoài phạm vi quản lý tăng bộ nhớ. Không cấp vượt số đo khả dụng tại thời điểm xét lượt cũng không bảo đảm toàn hệ thống sẽ không bao giờ thiếu RAM.
