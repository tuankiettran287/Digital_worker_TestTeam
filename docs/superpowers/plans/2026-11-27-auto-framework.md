# Triển khai tự nhận diện framework

Spec: docs/superpowers/specs/2026-11-27-auto-framework-design.md.

- [x] Viết test RED cho nhận diện manifest/config, chọn suite, ambiguity và plan A01 không cần ghi chú.
- [x] Catalog có evidence, khảo sát checkout/Codex có cache và guard binding; nối runtime và bối cảnh DW.
- [x] Bỏ input khỏi form, giữ legacy notes khi sửa, hiển thị kết quả tự nhận diện; docs.
- [x] Regression phù hợp, smoke Codex/Git thật, browser QA riêng và review độc lập.
- [x] Khởi động lại demo, xác nhận mail-off và giữ dữ liệu người dùng.

Evidence: docs/verification/2026-11-27-auto-framework.md. Full regression 907 passed/1 Windows skip/56 subtests; final affected subset 94 passed/14 subtests. 24 framework and 12 frontend cases passed; real Codex/Git survey and A01 auto-plan→pytest→report smoke passed.

Review focus: thông tin scan cũ sau rebind; scope không tự mở rộng ngoài cấu hình; nhiều framework không chọn nhầm; script tùy ý từ AI không đi vào executor; phát sinh thêm lượt AI đồng thời.
