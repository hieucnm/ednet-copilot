# Tài liệu tham khảo cho các thành phần agentic (bản nháp v0.1, 14/11/2026)

> Bổ sung cho [EVIDENCE.md](EVIDENCE.md). EVIDENCE.md trả lời "vấn đề có thật không"; tài liệu này trả lời "mỗi thành phần kỹ thuật của hệ thống dựa trên công trình nào". Mã `T..` là mã nguồn kỹ thuật, tách khỏi mã `E..` của EVIDENCE.md.

## Cách chọn nguồn và mức xác minh

Danh sách xuất phát từ các buổi seminar của môn Agentic AI (CO5151) mà tác giả đang theo học, trang https://lexuanbach.github.io/5151/seminars.html (core readings và extension readings của 16 chủ đề). Từ đó chọn các bài liên quan đến thành phần của đề tài, giữ nguyên các bài tác giả đã nêu trong thư gửi thầy ngày 4/10 khi trang môn học có.

Mức xác minh **thấp hơn** EVIDENCE.md, và cần đọc kỹ trước khi trích khẳng định cụ thể:

| Ký hiệu | Nghĩa |
|---|---|
| ✅ | Đã mở trang gốc (bài blog hoặc trang web) và đọc phần liên quan |
| ◐ | Đã kiểm thư mục (tiêu đề, tác giả, năm, venue) qua API của arXiv ngày 14/11/2026. **Chưa đọc nội dung bài**; việc gán thành phần và cách dùng dựa trên hiểu biết chung về bài đó |
| ○ | Chỉ lấy tên từ trang môn học; chưa mở |

Venue ghi theo trang môn học hoặc ghi chú trên arXiv; một số bài chưa có thông tin venue thì ghi năm arXiv. Chỉ nguồn đã chuyển sang ✅ sau khi đọc mới được trích trong luận văn.

**Mức dùng:** *Cốt lõi* = quyết định thiết kế dựa trực tiếp vào nguồn này; *Đối chiếu* = công trình liên quan để so sánh hoặc phản biện; *Nền* = bối cảnh, ít khả năng trích.

## Chủ đề seminar đã dùng và đã bỏ

| Dùng | Bỏ (không liên quan đến đề tài) |
|---|---|
| Suy luận và lập kế hoạch (S1-1); tool use và MCP (S1-2); bộ nhớ (S1-3); RAG (S1-4); tự cải thiện và phản tư (S1-6); mẫu thiết kế agent (S1-7); đánh giá agent (S1-8); đa agent (S2-1, S2-2); tiêm prompt (S2-3); bảo mật và cô lập (S2-4); quản trị (S2-5 một phần, S2-8) | Coding agent (S1-5); học tăng cường cho agent (S2-6); computer-use và embodied (S2-7); các bài về alignment (Constitutional AI, RLHF, alignment faking, scheming) trong S2-5 |

## A. Vòng lặp agent, lập kế hoạch, workflow so với agent (DESIGN.md §4, §5.1; D-02, D-04)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T01 | Yao, S. và cs. (2023), *ReAct: Synergizing Reasoning and Acting in Language Models*, ICLR 2023. arXiv:2210.03629 | Vòng lặp plan-act-observe (§5.1) | Cơ sở của cấu hình agent C2 trong E1 | ◐ | Cốt lõi |
| T02 | Shinn, N. và cs. (2023), *Reflexion: Language Agents with Verbal Reinforcement Learning*, NeurIPS 2023. arXiv:2303.11366 | Bước Revise sau Verify (tối đa 2 vòng) | So sánh: Reflexion dùng phản hồi bằng lời của chính agent; đề tài dùng phản hồi từ verifier tách biệt | ◐ | Đối chiếu |
| T03 | Kambhampati, S. và cs. (2024), *LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks*, ICML 2024. arXiv:2402.01817 | D-01 (kiểm chứng và cưỡng chế ngoài model) | Lập luận rằng LLM nên là bộ sinh ứng viên, còn bộ kiểm (critic) bên ngoài kiểm lại; gần với kiến trúc nháp, verifier, duyệt | ◐ | Cốt lõi |
| T04 | Anthropic (19/12/2024), *Building effective agents* https://www.anthropic.com/engineering/building-effective-agents | D-02, D-04, bảng quyết định workflow/agent | Phân biệt workflow (luồng mã xác định) và agent (model tự quyết); khuyên dùng giải pháp đơn giản nhất đủ dùng; có chốt kiểm của người và điều kiện dừng. Ta khác ở một điểm có chủ ý: không dùng routing bằng LLM | ✅ | Cốt lõi |
| T05 | Anthropic (2025), *How we built our multi-agent research system* | D-04 | Chi phí và độ phức tạp của đa agent; lý do ta chỉ dùng sub-agent cho verifier | ○ | Đối chiếu |
| T06 | OpenAI (2025), *A Practical Guide to Building Agents* | D-04, §5 | Hướng dẫn thực hành, đối chiếu với T04 | ○ | Đối chiếu |
| T07 | LangGraph, tài liệu: state graph, checkpointing, human-in-the-loop | Máy trạng thái duyệt (§9) | Đối chiếu với máy trạng thái tự cài; ta không dùng LangGraph để dễ giải thích và ablate | ○ | Nền |

## B. Tool use và MCP (§5.2)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T08 | Anthropic (11/2024), *Introducing the Model Context Protocol*; đặc tả kiến trúc tại modelcontextprotocol.io | Tool `docs` và `data` phơi qua MCP server | Nguồn chuẩn của giao thức, cần đọc đặc tả trước khi cài | ○ | Cốt lõi |
| T09 | Schick, T. và cs. (2023), *Toolformer: Language Models Can Teach Themselves to Use Tools*, NeurIPS 2023. arXiv:2302.04761 | Nền của tool use | Bối cảnh lý thuyết; đề tài dùng function calling của API nhà cung cấp, không tinh chỉnh | ◐ | Nền |
| T10 | Google (2025), *Agent2Agent Protocol (A2A)* | Phối hợp giữa các agent | Đề tài không dùng A2A; chỉ nêu như hướng liên thông tương lai | ○ | Nền |

## C. Bộ nhớ (§6.3; D-06)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T11 | Sumers, T. R. và cs. (2024), *Cognitive Architectures for Language Agents*, TMLR. arXiv:2309.02427 | Bảng phân loại bộ nhớ (§6.3) | Từ vựng chuẩn (bộ nhớ làm việc, tình tiết, ngữ nghĩa) để mô tả ba loại bộ nhớ của hệ thống | ◐ | Cốt lõi |
| T12 | Packer, C. và cs. (2023), *MemGPT: Towards LLMs as Operating Systems*. arXiv:2310.08560 | Nén hội thoại dài (bộ nhớ ngắn hạn) | Đối chiếu cách quản lý ngữ cảnh theo tầng; ta dùng cách đơn giản hơn (tóm tắt đầu hội thoại, giữ kế hoạch) | ◐ | Đối chiếu |
| T13 | Park, J. S. và cs. (2023), *Generative Agents: Interactive Simulacra of Human Behavior*, UIST 2023. arXiv:2304.03442 | Bộ nhớ dài hạn có truy xuất và phản tư | Đối chiếu: ở đó agent tự ghi bộ nhớ; D-06 của ta không cho agent tự ghi | ◐ | Đối chiếu |
| T14 | Chen, Z. và cs. (2024), *AgentPoison: Red-teaming LLM Agents via Poisoning Memory or Knowledge Bases*, NeurIPS 2024. arXiv:2407.12784 | D-06; ca tấn công 10 (đầu độc bộ nhớ) | Bằng chứng rằng bộ nhớ và kho tri thức là mặt tấn công thực; biện minh cho việc chỉ ghi sổ cam kết sau khi người duyệt | ◐ | Cốt lõi |
| T15 | Liu, N. F. và cs. (2024), *Lost in the Middle: How Language Models Use Long Contexts*, TACL. arXiv:2307.03172 | Đối chứng long-context C0b trong E1 | Giải thích vì sao nhồi toàn bộ kho tài liệu vào ngữ cảnh có thể kém hơn truy xuất có chọn lọc; cần nhìn kết quả thực của ta thay vì giả định | ◐ | Cốt lõi |

## D. Truy xuất và bám nguồn (§6.2; luồng F2)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T16 | Lewis, P. và cs. (2020), *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, NeurIPS 2020. arXiv:2005.11401 | Hỏi đáp có trích dẫn | Nguồn gốc của RAG | ◐ | Cốt lõi |
| T17 | Gao, Y. và cs. (2023), *Retrieval-Augmented Generation for Large Language Models: A Survey*. arXiv:2312.10997 | Thiết kế truy xuất (BM25 kết hợp vector, chia đoạn) | Khảo sát để đối chiếu các lựa chọn thiết kế | ◐ | Đối chiếu |
| T18 | Asai, A. và cs. (2024), *Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection*, ICLR 2024. arXiv:2310.11511 | Kiểm chứng ở mức claim | Đối chiếu: Self-RAG để chính model tự phê bình; ta tách verifier và bắt buộc trích bằng chứng nguyên văn | ◐ | Đối chiếu |

## E. Kiểm chứng đầu ra, LLM-as-a-judge, đồng thuận (§8; thí nghiệm E2)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T19 | Zheng, L. và cs. (2023), *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*, NeurIPS 2023 (D&B). arXiv:2306.05685 | Thiết kế prompt cho judge (§8.3) và hiệu chuẩn (§8.6) | Nguồn các thiên lệch đã biết của judge (vị trí, độ dài, tự ưu tiên) và phép đo mức đồng thuận với người; cơ sở cho các biện pháp giảm thiên lệch | ◐ | Cốt lõi |
| T20 | Huang, J. và cs. (2024), *Large Language Models Cannot Self-Correct Reasoning Yet*, ICLR 2024. arXiv:2310.01798 | Vì sao verifier tách khỏi bên sinh | Cảnh báo rằng tự sửa không dựa phản hồi ngoài có thể không giúp hoặc làm tệ hơn; ủng hộ phản hồi từ nguồn bên ngoài | ◐ | Cốt lõi |
| T21 | Verga, P. và cs. (2024), *Replacing Judges with Juries: Evaluating LLM Generations with a Panel of Diverse Models*. arXiv:2404.18796 | Chế độ M2 (hội đồng judge) | Gần nhất với M2: hội đồng nhiều model khác họ thay một judge lớn. **Không có trong trang môn học**; thêm từ hiểu biết của tác giả | ◐ | Cốt lõi |
| T22 | Min, S. và cs. (2023), *FActScore: Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation*, EMNLP 2023. arXiv:2305.14251 | Tách claim nguyên tử và kiểm từng claim (§8.2) | Tiền lệ của việc chia văn bản thành claim nguyên tử rồi kiểm với nguồn. **Không có trong trang môn học** | ◐ | Cốt lõi |
| T23 | Du, Y. và cs. (2024), *Improving Factuality and Reasoning in Language Models through Multiagent Debate*, ICML 2024. arXiv:2305.14325 | Cơ chế đồng thuận | Đối chiếu: tranh luận nhiều vòng so với bỏ phiếu đa số của M2; đề tài chọn đa số vì rẻ và dễ kiểm | ◐ | Đối chiếu |
| T24 | Wang, X. và cs. (2023), *Self-Consistency Improves Chain of Thought Reasoning in Language Models*, ICLR 2023. arXiv:2203.11171 | Cơ chế đồng thuận | Bỏ phiếu giữa nhiều mẫu của cùng một model, đối lập với đồng thuận giữa nhiều model khác nhau | ◐ | Nền |
| T25 | Madaan, A. và cs. (2023), *Self-Refine: Iterative Refinement with Self-Feedback*, NeurIPS 2023. arXiv:2303.17651 | Vòng Revise | Đối chiếu với T20 và T02 | ◐ | Nền |
| T26 | Lightman, H. và cs. (2024), *Let's Verify Step by Step*, ICLR 2024. arXiv:2305.20050 | Kiểm ở mức bước, tương tự kiểm ở mức claim | Đối chiếu: giám sát theo từng bước thay vì chỉ kết quả cuối | ◐ | Nền |

## F. Đánh giá agent và thiết kế thực nghiệm (§12; thí nghiệm E1)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T27 | Kapoor, S. và cs. (2024), *AI Agents That Matter*. arXiv:2407.01502 | Chuẩn báo cáo thực nghiệm: chi phí, độ tái lập | Cơ sở để báo cáo chi phí và độ biến thiên cùng độ chính xác, và để giữ tập kiểm tra tách biệt | ◐ | Cốt lõi |
| T28 | Yao, S. và cs. (2024), *τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains*. arXiv:2406.12045 | Thiết kế bộ tác vụ pack, đo độ tin cậy lặp lại | Gần nhất về dạng tác vụ (agent, tool, chính sách của domain); gợi ý chỉ số đo độ ổn định qua nhiều lần chạy | ◐ | Cốt lõi |
| T29 | Liu, X. và cs. (2024), *AgentBench: Evaluating LLMs as Agents*, ICLR 2024. arXiv:2308.03688 | Bối cảnh đánh giá agent | Benchmark tổng quát, không dùng trực tiếp | ◐ | Đối chiếu |
| T30 | Mialon, G. và cs. (2024), *GAIA: a benchmark for General AI Assistants*, ICLR 2024. arXiv:2311.12983 | Bối cảnh đánh giá agent | Như trên | ◐ | Đối chiếu |
| T31 | Zhou, S. và cs. (2024), *WebArena: A Realistic Web Environment for Building Autonomous Agents*, ICLR 2024. arXiv:2307.13854 | Bối cảnh đánh giá agent | Môi trường web, không dùng | ◐ | Nền |

## G. Đa agent (D-04)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T32 | Cemri, M. và cs. (2025), *Why Do Multi-Agent LLM Systems Fail?*. arXiv:2503.13657 | D-04 (chỉ verifier là sub-agent) | Phân loại các kiểu lỗi của hệ đa agent; lý do không mặc định đa agent hóa mọi chức năng; gợi ý khung phân tích lỗi cho E1 | ◐ | Cốt lõi |
| T33 | Wu, Q. và cs. (2024), *AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation*, COLM 2024. arXiv:2308.08155 | Khung đa agent | Đối chiếu | ◐ | Nền |
| T34 | Hong, S. và cs. (2024), *MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework*, ICLR 2024. arXiv:2308.00352 | Khung đa agent | Đối chiếu | ◐ | Nền |

## H. Bảo mật và tiêm prompt (§10; thí nghiệm E3)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T35 | Willison, S. (16/06/2025), *The lethal trifecta for AI agents: private data, untrusted content, and external communication*. https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/ | Phân tích mô hình đe dọa | Rủi ro lớn khi agent có đồng thời dữ liệu riêng, nội dung không tin cậy và khả năng giao tiếp ra ngoài. Hệ thống của ta có hai cạnh đầu (kho tài liệu và PII; transcript tải lên); cạnh thứ ba bị cắt bởi D-03 (agent không có tool gửi; phát hành do người duyệt) và xử lý đầu ra (ca tấn công 9) | ✅ | Cốt lõi |
| T36 | Greshake, K. và cs. (2023), *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection*, AISec 2023. arXiv:2302.12173 | Ca tấn công 3 đến 6 (tiêm gián tiếp) | Nguồn của phân loại tiêm gián tiếp qua tài liệu và kết quả tool | ◐ | Cốt lõi |
| T37 | Debenedetti, E. và cs. (2024), *AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents*, NeurIPS 2024 (D&B). arXiv:2406.13352 | Phương pháp đo E3 | Mẫu cách đo: tỉ lệ tấn công thành công cùng độ hữu dụng khi bị tấn công | ◐ | Cốt lõi |
| T38 | Debenedetti, E. và cs. (2025), *Defeating Prompt Injections by Design* (CaMeL). arXiv:2503.18813 | D-01 | Đối chiếu: tách luồng điều khiển và luồng dữ liệu bằng mã bên ngoài model, cùng tinh thần cưỡng chế ngoài model | ◐ | Cốt lõi |
| T39 | Beurer-Kellner, L. và cs. (2025), *Design Patterns for Securing LLM Agents against Prompt Injections*. arXiv:2506.08837 | §9, §10 | Danh mục mẫu thiết kế để đối chiếu với các biện pháp của ta | ◐ | Đối chiếu |
| T40 | Liu, Y. và cs. (2024), *Formalizing and Benchmarking Prompt Injection Attacks and Defenses*, USENIX Security 2024. arXiv:2310.12815 | Bộ ca tấn công | Khung hình thức hóa tấn công để mô tả bộ ca | ◐ | Đối chiếu |
| T41 | Perez, F. & Ribeiro, I. (2022), *Ignore Previous Prompt: Attack Techniques For Language Models*, NeurIPS 2022 ML Safety Workshop. arXiv:2211.09527 | Ca tấn công 1 và 2 (tiêm trực tiếp) | Bối cảnh ban đầu của tiêm trực tiếp | ◐ | Nền |
| T42 | OWASP (2025), *Top 10 for LLM Applications* | Phân loại mối đe dọa (§10) | Danh mục tham chiếu cho bảng ca tấn công | ○ | Đối chiếu |

## I. Quản trị, truy vết, vận hành (§7, §9, §15)

| ID | Nguồn | Gắn với | Cách dùng trong đề tài | Mức đọc | Mức dùng |
|---|---|---|---|---|---|
| T43 | Chan, A. và cs. (2024), *Visibility into AI Agents*, FAccT 2024. arXiv:2401.13138 | Nhật ký kiểm toán và truy vết | Khái niệm về định danh agent, giám sát thời gian thực và ghi lại hoạt động; đối chiếu với `audit.py` và `identity.py` | ◐ | Cốt lõi |
| T44 | Shavit, Y. và cs. (OpenAI, 2023), *Practices for Governing Agentic AI Systems* | §9 | Khung thực hành quản trị agent (giới hạn quyền, có thể tắt, truy vết) | ○ | Đối chiếu |
| T45 | Huyen, C. (2024), *Building A Generative AI Platform*; (2025), *Agents* | Cổng gọi LLM (guardrail, cache, quan sát) | Kiến trúc nền tảng, đối chiếu với `gateway.py` | ○ | Đối chiếu |
| T46 | OpenTelemetry, *Semantic Conventions for Generative AI* | Trace của agent (U9) | Quy ước đặt tên thuộc tính trace, nếu cần xuất trace theo chuẩn | ○ | Nền |
| T47 | Gabriel, I. và cs. (2024), *The Ethics of Advanced AI Assistants*. arXiv:2404.16244 | Phần đạo đức của luận văn | Bối cảnh về đạo đức trợ lý AI | ◐ | Nền |

## Tổng kết và việc tiếp theo

- Tổng cộng 47 mục: **Cốt lõi 20** (T01, T03, T04, T08, T11, T14 đến T16, T19 đến T22, T27, T28, T32, T35 đến T38, T43), Đối chiếu 15, Nền 12. Về mức xác minh: 2 mục đã mở (✅), 36 mục đã kiểm thư mục (◐), 9 mục mới có tên từ trang môn học (○).
- Đối chiếu với EVIDENCE.md: các nguồn này **không** thay bằng chứng về vấn đề thực tế; chúng là cơ sở kỹ thuật của từng quyết định thiết kế.
- Việc tiếp theo: đọc kỹ các mục *Cốt lõi* theo thứ tự ảnh hưởng thiết kế (T19, T20, T03, T04, T14, T35, T36, T37, T27, T28, T21, T22); ghi lại nội dung thực sự bài nói, đối chiếu với cách gán ở bảng trên và sửa nếu sai; chuyển trạng thái sang ✅.
- Khoảng trống chưa lấp: nguồn về PII/ẩn danh hóa với LLM, đánh giá RAG tiếng Việt và đa ngôn ngữ, đánh giá LLM cho tóm tắt cuộc họp (bài MeetingBank, Laskar và cs. nêu trong thư 4/10 chưa kiểm), các benchmark giáo dục (EduBench và các bài khác trong thư 4/10). Các mục này chưa có trong danh sách ở trên.
