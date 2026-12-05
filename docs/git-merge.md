# Git và merge

1. Giữ nhánh ngắn. Dùng Conventional Commits cho commit và tiêu đề PR, tối đa 100 ký tự.
2. Chạy `bash scripts/gate.sh`, rà diff rồi mở PR nháp. Trước khi merge, kiểm tra CI ở đúng commit đầu nhánh và xử lý mọi yêu cầu sửa đang mở.
3. Thay đổi liên quan hook, workflow, ruleset, quyền, bí mật hoặc migration cần reviewer độc lập ở đúng commit sẽ merge. Ghi việc nhỏ có thể làm sau vào issue hoặc PR để theo dõi.
4. Khi đủ điều kiện và có quyền merge, dùng squash với SHA đã kiểm để tránh merge nhầm commit mới.

```bash
gh pr merge <N> --squash --match-head-commit <SHA-đã-kiểm>
```

Sửa lỗi mất dữ liệu, lộ bí mật, sai kết quả hoặc sai quyền trước khi merge. Giữ nhánh mặc định được bảo vệ bằng ruleset và các check bắt buộc.
