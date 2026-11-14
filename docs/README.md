# Tài liệu của EdNet Copilot

Đây là luận văn thạc sĩ *An AI-Enabled Framework for Multilingual Communication, Analytics, and Ethical Governance in Education and Training Networks* (Cao Nguyễn Minh Hiếu, ĐH Bách khoa TP.HCM; hướng dẫn: PGS.TS Trần Minh Quang). Repo chứa cả mã nguồn và tài liệu.

## Nên đọc theo thứ tự

| Tài liệu | Nội dung | Ghi chú |
|---|---|---|
| [design/DESIGN.md](design/DESIGN.md) | Thiết kế hệ thống: vấn đề, kiến trúc, agent và tool, bộ nhớ, PII, verifier, quản trị, mô hình đe dọa, domain pack, kế hoạch thí nghiệm, quyết định và phản biện nội bộ | Tài liệu sống. Sơ đồ mermaid hiển thị trực tiếp trên GitHub. Phần cuối (§17, §18) ghi các quyết định và điểm yếu đã tự phát hiện |
| [evidence/EVIDENCE.md](evidence/EVIDENCE.md) | Sổ bằng chứng cho vấn đề thực tế: từng nguồn, điều nguồn hỗ trợ, giới hạn, và mức đã đọc (✅ đã đọc nguồn gốc, ◐ mới qua tóm tắt, ✗ không dùng) | Chỉ nguồn ✅ mới được trích trong luận văn |
| [evidence/AGENTIC_REFERENCES.md](evidence/AGENTIC_REFERENCES.md) | Nguồn kỹ thuật cho từng thành phần agentic (agent, tool/MCP, bộ nhớ, RAG, verifier, đa agent, bảo mật, quản trị): 47 mục, kèm mức xác minh | Mới kiểm thư mục (◐), chưa đọc kỹ; chọn từ danh sách đọc của môn Agentic AI |
| [../README.md](../README.md) | Phần đã cài đặt (lõi quản trị), cách chạy test | 74 test, chạy offline |

## Mã nguồn

`src/ednet/`: cổng gọi LLM, che PII, máy trạng thái duyệt, nhật ký kiểm toán, ngân sách, vai trò model và nhà cung cấp, NER tiếng Việt. Đã cài đặt và kiểm thử. Agent, tool/MCP, verifier, giao diện chưa cài (xem DESIGN.md §18.1).

## Sẽ bổ sung

- `report/`: luận văn LaTeX.
- `slide/`: slide LaTeX.
