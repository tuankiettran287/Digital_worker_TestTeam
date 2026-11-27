# Backend

Python/FastAPI và SQLite; Codex CLI xử lý các lượt AI. Các worker nền, adapter và API nằm trong `app/`.

- `tests/`: regression Python, fixture offline và MCP stdio.
- `scripts/`: smoke test và công cụ kiểm chứng.
- `configs/`: mẫu cấu hình dự án do PM gán.
- `requirements.txt`: dependency Python.

Từ thư mục gốc:

```powershell
.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\start-demo.ps1
.\dw.ps1 -m app.worker_cli --help
.venv\Scripts\python.exe -m pytest backend/tests -q
```

`dw.ps1` chạy qua `backend/run.py`, giữ working directory tại gốc và không thay đổi `PYTHONPATH` của tiến trình con. Launcher nền chạy với working directory `backend`; `start.ps1` dùng `--app-dir backend`. `app.paths` vẫn tìm data/.env/.agents/frontend tại gốc. Gmail MCP con chạy trong `backend` với các đường dẫn cấu hình đã chuẩn hóa.

Từ chính thư mục `backend`, có thể chạy `..\.venv\Scripts\python.exe -m app.service --check` hoặc `..\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8765`. Chỉ một runtime dùng một thư mục dữ liệu. Profile `start-demo.ps1` dùng `data/ui-demo` và tắt mail.
