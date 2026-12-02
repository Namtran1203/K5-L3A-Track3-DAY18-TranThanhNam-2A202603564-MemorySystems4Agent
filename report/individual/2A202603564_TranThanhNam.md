# Báo cáo Day18 Track3 — Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên theo tên repo · Tran Thanh Nam
- MSSV · 2A202603564
- Commit code đã chạy · `1334af92e6f5850be55ed9a2b7ffe297e046a3a7`
- Môi trường · Windows, Python 3.12.10, pytest 8.4.2, python-dotenv 1.0.1 và tabulate 0.9.0. Cấu hình benchmark dùng ngưỡng 600 token ước lượng và giữ 4 tin gần nhất khi compact.
- Repo · [K5 Day18 Track3](https://github.com/Namtran1203/K5-L3A-Track3-DAY18-TranThanhNam-2A202603564-MemorySystems4Agent)

Chạy từ thư mục gốc trong PowerShell. Tham số `--basetemp` tránh lỗi truy cập thư mục tạm pytest mặc định trên máy dùng để kiểm tra.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r lab/config/requirements.txt
.\.venv\Scripts\python.exe -X utf8 lab/tools/check_frozen.py
.\.venv\Scripts\python.exe -X utf8 lab/tools/test_lab.py -q --basetemp=state/pytest-day18-full
.\.venv\Scripts\python.exe -X utf8 lab/src/benchmark.py
```

## Thiết kế CP1–CP3

Baseline giữ toàn bộ tin nhắn trong RAM theo cặp user và thread. Khi nhận lượt mới, agent dùng lịch sử của cặp đó để trả lời và tính prompt. Một thread mới bắt đầu với lịch sử trống. Advanced giữ các tin gần nhất và summary trong RAM theo cặp user và thread, đồng thời lưu fact dài hạn trong `User.md` riêng cho mỗi user. [Baseline](../../lab/src/agent_baseline.py), [Advanced](../../lab/src/agent_advanced.py)

`UserProfileStore` lưu UTF-8 và thay file sau khi ghi xong vào file tạm cùng thư mục. ID có dấu phân cách đường dẫn bị từ chối. Các ID cần chuẩn hóa được mã hóa từ byte UTF-8 với một tiền tố riêng, nên `minh` và `Minh` có thể lưu riêng trên Windows. Store cũng kiểm tra đường dẫn đã phân giải để phát hiện chuyển hướng sang hồ sơ khác. `edit_text` thay lần xuất hiện đầu tiên và trả về `False` khi không tìm thấy chuỗi. [CRUD và đường dẫn hồ sơ](../../lab/src/memory_store.py)

`extract_profile_updates` nhận diện fact từ lời khẳng định theo trường, như tên, nơi ở và nghề. Câu hỏi, yêu cầu nhắc lại, lời nói đùa và địa điểm được nhắc vì đi họp có thể bị loại qua các dấu hiệu trong câu. Khi có giá trị mới, hồ sơ giữ giá trị mới của trường tương ứng. Advanced ưu tiên hồ sơ khi nó mâu thuẫn với summary hoặc recent, nên một thread cũ cũng thấy được đính chính đã lưu từ thread khác. [Trích xuất và cập nhật fact](../../lab/src/memory_store.py)

`CompactMemoryManager` tính tổng token ước lượng của summary và các tin nhắn. Nếu vượt ngưỡng và còn tin cũ để nén, nó giữ nguyên recent và gộp tin cũ vào summary. Summary giữ các fact đã trích, cập nhật chúng theo nội dung cũ được nén thêm và giữ tối đa sáu trích đoạn ngắn. Bộ đếm tăng ở mỗi lần thực sự nén. Advanced giữ ít nhất một tin khi thiết lập số recent để tin người dùng hiện tại luôn có trong prompt. [Quản lý compact](../../lab/src/memory_store.py)

## Benchmark CP4

### Standard · 10 hội thoại, 101 lượt, 14 câu recall

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2335 | 10864 | 0.000 | 1.000 | 0 | 0 |
| Advanced | 2483 | 17701 | 1.000 | 5.000 | 292 | 0 |

### Long-context Stress · 1 hội thoại, 16 lượt, 3 câu recall

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 2544 | 21204 | 0.000 | 1.000 | 0 | 0 |
| Advanced | 2621 | 8743 | 1.000 | 5.000 | 257 | 10 |

Hai lần chạy từ state sạch cho output giống nhau. [Log benchmark](../../lab/results/benchmark.txt)

- **Token.** Hai agent dùng `(len(text.strip()) + 3) // 4`. Agent tokens cộng user và assistant một lần cho từng lượt. Prompt tokens cộng context tại từng lượt, gồm hồ sơ và summary nếu có, lịch sử đang giữ và tin user hiện tại một lần. Hai phép cộng đều tính cả các lượt recall.
- **Recall.** Chuẩn hóa câu trả lời và chuỗi kỳ vọng bằng Unicode NFC và `casefold()`. Mỗi câu được 1 điểm nếu khớp đủ, 0,5 nếu khớp một phần và 0 nếu không khớp hoặc danh sách kỳ vọng rỗng. Điểm suite là trung bình các câu.
- **Response quality.** Với mỗi câu recall, tính `4 × điểm recall + 1` nếu câu trả lời có 1–80 token ước lượng, hoặc `4 × điểm recall` nếu nằm ngoài khoảng đó. Lấy trung bình theo suite. Baseline nhận 1 điểm từ các câu trả lời ngắn báo thiếu thông tin.
- **State.** Mỗi suite dùng thư mục tạm với state riêng theo agent. Các câu recall chạy ngay sau hội thoại tương ứng và mỗi câu dùng thread mới. Benchmark cộng chênh lệch kích thước hồ sơ UTF-8 của tất cả user và số lần nén của tất cả thread, gồm cả recall. Chuỗi kỳ vọng chỉ dùng khi tính điểm. [Mã benchmark](../../lab/src/benchmark.py)

## Phân tích và kiểm tra CP5

Standard cho thấy giá của hồ sơ bền vững với các hội thoại ngắn. Advanced tăng từ 10.864 lên 17.701 prompt token, khoảng 62,9%, vì đọc thêm hồ sơ mỗi lượt và không có lần compact nào. Đổi lại, nó trả lời đủ 14 câu recall. Test tạo lại Advanced với cùng `state_dir` xác nhận khả năng nhớ này có thể tái hiện từ file khi lịch sử trong RAM đã trống.

Trong Stress, Advanced nén 10 lần và dùng ít hơn 12.461 prompt token, tương đương 58,8%. Agent tokens vẫn tăng từ 2.544 lên 2.621 vì Advanced đưa fact vào câu trả lời. Hồ sơ cuối suite tăng 292 byte ở Standard và 257 byte ở Stress. Việc ghi đè từng trường giới hạn tăng trưởng khi đính chính cùng một fact, còn độ dài giá trị và số trường đã ghi vẫn ảnh hưởng tới kích thước.

Mô phỏng dùng mẫu câu tiếng Việt nên có thể bỏ sót cách nói mới hoặc nhận nhầm một phát biểu là fact. Summary giới hạn số trích đoạn nên có thể mất chi tiết cũ. So khớp chuỗi cũng có thể cho đủ điểm khi câu trả lời chứa cả fact đúng và sai, vì vậy test correction kiểm tra cả việc loại giá trị cũ và địa danh nhiễu. Số token chỉ là ước lượng ký tự và điểm quality là heuristic của bài.

Năm test cá nhân kiểm tra CRUD trên hai ID phân biệt hoa thường, nhiều lần compact vẫn giữ fact và recent, recall sau khi tạo instance mới, giảm prompt trên thread dài và correction khi hai user dùng cùng tên thread. Lần chạy đầu phát hiện các yêu cầu nhắc lại kết thúc bằng dấu chấm có thể ghi đè tên hoặc thú cưng trong hồ sơ. Bộ trích xuất được sửa để bỏ qua dạng yêu cầu này. Test bổ sung câu “Nhắc lại giúp mình tên và mình nuôi con gì.” để xác nhận hai trường vẫn giữ giá trị đã học. Toàn bộ suite đạt 52 test, gồm 27 autograder, 5 test cá nhân và 20 kiểm tra hạ tầng. Checker xác nhận 39/39 file khóa. [Log core](../../lab/results/pytest-core.txt), [Log test cá nhân](../../lab/results/pytest-student.txt)

## Đối chiếu rubric và bonus

| Tiêu chí | Điểm tối đa | Bằng chứng kỹ thuật |
|---|---:|---|
| C1 | 5 | Estimator chung và các ca chuỗi trắng, tiếng Việt và văn bản dài |
| C2 | 10 | CRUD, cách ly ID và kiểm tra đường dẫn |
| C3 | 15 | Summary qua nhiều lần nén, bảo toàn recent và giảm prompt |
| C4 | 10 | Recall cùng thread, thread mới và bộ đếm Baseline |
| C5 | 15 | Recall từ hồ sơ khi khởi tạo instance mới |
| C6 | 10 | Kiểm tra correction, câu hỏi, chuyến đi họp và trùng tên thread |
| C7 | 10 | Công thức recall, quality và hai bảng với sáu cột |
| C8 | 10 | Spy test xác nhận giao thức và hai lần chạy từ state sạch |
| C9 | 5 | Bốn test bắt buộc và một test bổ sung |
| C10 | 10 | Báo cáo, log và commit cho lần chạy |

Điểm tự đánh giá phần bắt buộc cần người học xác nhận sau khi tự chạy và giải thích bài. Bonus dự kiến **0/10**, gồm B1 0/3, B2 0/3 và B3 0/4. Bản này tập trung vào offline.

## AI và tài liệu tham khảo

OpenAI Codex triển khai code, viết test, chạy kiểm tra và benchmark, đồng thời soạn báo cáo dựa trên output thật. Các lần kiểm chứng kể trên do Codex chạy trong workspace. Người học cần tự kiểm chứng, giải thích quyết định thiết kế và đối chiếu mức hỗ trợ AI với quy định của lab. Tài liệu sử dụng gồm hợp đồng phép đo, hướng dẫn thực hành và helper tiếng Việt có sẵn trong repo. [Hợp đồng](../../docs/contracts.md), [Hướng dẫn](../../docs/student_guide.md), [Quy định sử dụng AI](../../docs/RULES.md)
