# Kiểm tra bản DevQueue WSL 0.1.0

- Số ca trong bộ kiểm tra: 67.
- Số ca đã chạy: 59; lỗi: 0; thất bại: 0.
- Một nhóm daemon/CLI qua Unix socket gồm 8 ca chưa chạy trong môi trường này: tạo socket AF_UNIX bị hệ điều hành từ chối.
- Kiểm tra cài đặt từ mã nguồn vào đường dẫn chứa khoảng trắng: đạt. Launcher trả phiên bản DevQueue 0.1.0; trợ giúp CLI chạy được.
- Các tệp Python của ứng dụng, trình cài và phép kiểm tra WSL đều phân tích cú pháp thành công.

## Những hành vi đã kiểm tra

Hàng đợi một lượt; công bằng giữa các phiên; lưu trạng thái trước khi cấp lượt; không lưu môi trường trong metadata; phục hồi và chặn cấp mới khi chưa xác nhận dọn tiến trình; truyền đối số nguyên vẹn; hủy cả tiến trình con; timeout; mã thoát; chặn tác vụ khi thiếu RAM; đo lại RAM sát lúc khởi chạy; không hạ RAM đã cấp; ngăn nhiều bộ điều phối cùng điều khiển chính sách; xác nhận cgroup khi dùng lại lượt lồng nhau; ghi nhận định danh tiến trình bền vững trước khi cho launcher thực thi.

Các kiểm tra worker sử dụng tiến trình con thật. Những kiểm tra cấu hình systemd dùng lớp điều khiển giả lập; số liệu RAM trong kiểm tra admission được dựng trong thư mục tạm để kiểm tra các điều kiện cụ thể.

## Phần cần xác nhận trên Ubuntu WSL của người dùng

Môi trường tạo gói không có systemd user manager/cgroups v2 dùng được và không cho phép Unix socket. Vì vậy chưa thể tuyên bố đã nghiệm thu daemon/CLI qua socket hoặc kernel WSL áp CPU/RAM đúng giới hạn.

Sau khi cài: chạy devq doctor, khởi động dịch vụ, rồi chạy python3 scripts/verify_wsl.py tại thư mục gói đã giải nén lúc hàng đợi trống. Phép kiểm tra này đọc giới hạn thật trong kernel, xác nhận CPU 70/30, MemoryMax của tác vụ và nhóm chung trở lại 100%.

## Giới hạn của cam kết RAM

70/30 là ngân sách admission và trần của tác vụ nặng mới. RAM được xét từ MemAvailable, giới hạn cgroup, lượng dùng của nhóm chung và phần dự phòng. Không thu hồi hoặc hạ giới hạn RAM của phiên đang chạy. Điều này không đồng nghĩa giữ cứng tỷ lệ RAM thực dùng từng thời điểm khi tiến trình chung hoặc chương trình ngoài phạm vi quản lý tăng bộ nhớ. Không cấp vượt số đo khả dụng tại thời điểm xét lượt cũng không phải một bảo đảm rằng toàn hệ thống sẽ không bao giờ thiếu RAM.
