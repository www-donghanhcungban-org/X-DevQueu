# X-DevQueu — widget taskbar Windows

[![Tests](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml/badge.svg)](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml)

Repo này chỉ còn widget taskbar Windows 11: ba ô **CPU** (kèm GHz), **RAM** của Windows và một ô hàng đợi **RUN | WAIT | OUT**, cùng cảnh thiên nhiên động phủ taskbar. Daemon, hàng đợi `devq`, shim, hook và dashboard đã được gỡ.

Ô hàng đợi gọi `devq status --json` và `devq outside --json` trong WSL. Khi không có `devq`, các cột này hiện `!` / `--`; CPU và RAM vẫn hoạt động.

## Dùng

Cần Python cho Windows trong `PATH` (thường là `python.exe`). Từ WSL hoặc PowerShell, ở thư mục repo:

```bash
python3 -m devqueue install --start     # chép sang %LOCALAPPDATA%\DevqWidget, tự chạy khi đăng nhập, chạy ngay
python3 -m devqueue status
python3 -m devqueue uninstall [--purge] # thoát widget, tắt tự khởi động; --purge xoá luôn thư mục cài
```

Chạy lại `install` để cập nhật; `config.json` đã chỉnh được giữ nguyên (trừ khi có `--reset-config`). Chuột phải vào widget để làm mới, đổi cảnh hoặc thoát. Chi tiết và giới hạn: [docs/specs/taskbar-widget.md](docs/specs/taskbar-widget.md).

## Phát triển

```bash
python3 -m unittest discover -s tests
bash scripts/gate.sh
```

Quy tắc dự án: [AGENTS.md](AGENTS.md), quy trình merge: [docs/git-merge.md](docs/git-merge.md).
