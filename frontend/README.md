# Frontend

Dashboard Fluent + liquid glass dùng HTML/CSS/JavaScript thuần, không có bước build hoặc dependency frontend cần cài.

- `public/`: toàn bộ asset được FastAPI phục vụ tại `/static`; `index.html` được phục vụ tại `/`.
- `tests/`: kiểm thử trạng thái và quyền của phòng họp; không được phục vụ qua HTTP.

Từ thư mục gốc, chạy `./start-demo.ps1` rồi mở http://127.0.0.1:8765.

```powershell
node --check frontend/public/app.js
node --test frontend/tests/test_meetings_ui.cjs
```

API dùng đường dẫn tương đối `/api/...` để giữ cùng origin và cookie xác thực.
