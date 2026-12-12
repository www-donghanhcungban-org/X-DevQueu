# X-DevQueu — widget taskbar Windows

[![Tests](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml/badge.svg)](https://github.com/www-donghanhcungban-org/X-DevQueu/actions/workflows/tests.yml)

Repo này chỉ còn widget taskbar Windows 11: hai ô **CPU** (%, GHz, W và °C khi máy hỗ trợ) và **RAM** của Windows, cùng cảnh thiên nhiên động phủ taskbar. Daemon, hàng đợi `devq`, shim, hook, dashboard và ô hàng đợi RUN | WAIT | OUT đã được gỡ; widget không còn gọi WSL.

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
