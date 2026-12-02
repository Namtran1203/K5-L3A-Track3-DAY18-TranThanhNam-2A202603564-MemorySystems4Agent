# Báo cáo Day18 Track3 — Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên theo tên repo · Tran Thanh Nam
- MSSV · 2A202603564
- Commit code đã chạy · `818aefcd8b5615351c51b316f41795d3e05f4a64`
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

Năm test cá nhân của core kiểm tra CRUD trên hai ID phân biệt hoa thường, nhiều lần compact vẫn giữ fact và recent, recall sau khi tạo instance mới, giảm prompt trên thread dài và correction khi hai user dùng cùng tên thread. Lần chạy đầu phát hiện các yêu cầu nhắc lại kết thúc bằng dấu chấm có thể ghi đè tên hoặc thú cưng trong hồ sơ. Bộ trích xuất được sửa để bỏ qua dạng yêu cầu này. Test bổ sung câu “Nhắc lại giúp mình tên và mình nuôi con gì.” để xác nhận hai trường vẫn giữ giá trị đã học. Toàn bộ suite đạt 56 test, gồm 27 autograder, 9 test cá nhân có cả bonus và 20 kiểm tra hạ tầng. Checker xác nhận 39/39 file khóa. [Log core](../../lab/results/pytest-core.txt), [Log test cá nhân](../../lab/results/pytest-student.txt)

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

Điểm tự đánh giá phần bắt buộc cần người học xác nhận sau khi tự chạy và giải thích bài.

### B1 · Ngưỡng tin cậy

Advanced chỉ ghi một fact khi điểm của câu đạt `PROFILE_CONFIDENCE_THRESHOLD` (mặc định 0,7). Câu khẳng định được bộ trích xuất nhận diện có điểm 1,0. Câu có dấu hiệu do dự như “có lẽ” hoặc “hình như” có điểm 0,4. Câu hỏi và câu đùa vẫn bị loại ngay khi trích xuất. Điểm này là quy tắc, phụ thuộc vào cách diễn đạt.

| Ngưỡng | Sau câu “Tôi sống tại Bến Tre.” | Sau câu “Có lẽ tôi sống tại Cà Mau.” |
|---:|---|---|
| 0,7 | Bến Tre | Bến Tre |
| 0,3 | Bến Tre | Cà Mau |

Hai ca kiểm tra hỏi lại sau khi tạo instance mới. Ngưỡng cao bảo vệ fact đã xác nhận trước câu nói do dự, đồng thời vẫn chấp nhận lời đính chính rõ ràng “Tôi sống tại Vĩnh Long.” Một ngưỡng cao cũng có thể bỏ sót thông tin đúng được diễn đạt dè dặt. [Test bonus](../../lab/tests/student/test_bonus.py)

### B2 · Quên fact theo thời gian

`PROFILE_DECAY_DAYS` bật thời hạn tính theo ngày UTC cho hai trường hay thay đổi là nơi ở và nghề. Mặc định là `0` để tắt. Với giá trị dương, Advanced ghi ngày xác nhận trong chú thích Markdown và loại fact khỏi hồ sơ ở lượt đầu tiên sau khi đủ số ngày. Câu khẳng định đạt ngưỡng làm mới ngày xác nhận. Câu hỏi recall chỉ đọc. Hồ sơ cũ chưa có ngày được hưởng trọn một thời hạn kể từ lần đầu mở khi bật decay.

Test dùng đồng hồ giả lập và thời hạn 7 ngày. Fact nơi ở học ngày 1 còn dùng được ngày 7, nhưng biến mất khỏi recall ở thread mới ngày 8. Nghề được xác nhận lại ngày 7 vẫn được nhớ ngày 8, tên cũng vẫn được nhớ. Đối chứng tắt decay vẫn trả về nơi ở ngày 8. Thời hạn ngắn giúp tránh mang thông tin đã cũ sang phiên mới, nhưng có thể quên địa chỉ đúng nếu lâu ngày người dùng chưa nhắc. Thread cũ vẫn có thể tham chiếu nội dung hội thoại của chính nó. [Test bonus](../../lab/tests/student/test_bonus.py)

### B3 · Chế độ live

Hai agent dùng `build_chat_model` từ provider đã cấu hình. Baseline gửi lịch sử của thread hiện tại. Advanced gửi thêm hồ sơ có nhãn tiếng Việt và summary, rồi cập nhật trạng thái sau khi model trả lời thành công. Test với provider giả kiểm tra `force_offline`, ngữ cảnh gửi đi, cách ly thread và trạng thái sau lỗi provider. [Log test bonus](../../lab/results/pytest-bonus.txt)

Đối chứng dùng một tên giả lập. Mỗi agent nhận một lượt dạy rồi một câu hỏi ở thread mới. Lần chạy live dùng Qwen2.5 1.5B GGUF qua llama.cpp build 12532 và `langchain-openai` 1.8.5 trong môi trường Python riêng. Core vẫn chạy offline bằng môi trường chuẩn. [Log live](../../lab/results/bonus-live.txt)

| Agent | Chế độ | Recall | Prompt token ước lượng | Input token do provider báo |
|---|---|---:|---:|---:|
| Baseline | Offline | 0,0 | 18 | — |
| Baseline | Live | 0,0 | 72 | 105 |
| Advanced | Offline | 1,0 | 30 | — |
| Advanced | Live | 1,0 | 130 | 183 |

Trong phép thử ban đầu, model nhỏ bỏ sót tên trong hồ sơ được đưa vào prompt dưới dạng Markdown lồng trong JSON. Sau khi rút gọn chỉ dẫn và chuyển hồ sơ sang nhãn dễ đọc, Advanced live nhớ đúng tên trong phép đối chứng. Số token trong bảng cộng cả lượt dạy và lượt hỏi. Prompt live thêm chỉ dẫn hệ thống, và số token do model báo về còn phụ thuộc tokenizer, nên hai cách đếm khác nhau. Kết quả từ một ca chỉ chứng minh luồng nhớ này có thể hoạt động. Model vẫn có thể suy đoán khi thiếu dữ kiện hoặc bỏ sót thông tin trong hồ sơ dài.

Chạy local không phát sinh phí API nhưng dùng CPU, RAM và dung lượng model. Nếu chuyển sang provider tính phí, chi phí phụ thuộc vào token đầu vào và đầu ra. Provider từ xa cũng nhận hồ sơ và ngữ cảnh trong prompt, nên phép thử chỉ dùng dữ liệu giả lập. [Tài liệu llama.cpp server](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md), [Tài liệu tích hợp LangChain](https://docs.langchain.com/oss/python/integrations/chat/openai)

Để tái hiện, chạy server trong một cửa sổ PowerShell với đường dẫn tới file GGUF.

```powershell
llama-server -m "C:\duong-dan\qwen2.5-1.5b.gguf" --host 127.0.0.1 --port 18081 -c 2048 -ngl 0 --alias qwen2.5-1.5b -n 96
```

Trong cửa sổ khác, chạy các lệnh sau từ thư mục gốc repo.

```powershell
python -m venv .venv/day18-live
.\.venv\day18-live\Scripts\python.exe -m pip install -r lab/config/requirements.txt langchain-openai==1.8.5
$env:LLM_PROVIDER = "custom"
$env:LLM_MODEL = "qwen2.5-1.5b"
$env:LLM_TEMPERATURE = "0"
$env:CUSTOM_BASE_URL = "http://127.0.0.1:18081/v1"
$env:CUSTOM_API_KEY = "not-needed"
$env:LAB_FORCE_OFFLINE = "0"
$env:PROFILE_CONFIDENCE_THRESHOLD = "0.7"
$env:PROFILE_DECAY_DAYS = "0"
$env:LANGSMITH_TRACING = "false"
$env:LANGCHAIN_TRACING_V2 = "false"
.\.venv\day18-live\Scripts\python.exe -X utf8 lab/src/benchmark.py --live-demo
```

Đối chiếu kỹ thuật phần bonus · **10/10** theo các minh chứng, gồm B1 3/3, B2 3/3 và B3 4/4. Điểm chính thức do người chấm xác nhận.

## AI và tài liệu tham khảo

Tôi sử dụng OpenAI Codex để hỗ trợ thực hiện bài lab. Codex viết bản triển khai offline, các phần bonus và các test cá nhân, chạy bộ kiểm tra và benchmark, rồi soạn bản nháp báo cáo từ log thực tế. Các số liệu trong báo cáo lấy từ những lần chạy đó.

Tài liệu tham khảo của bài gồm hợp đồng phép đo để xác định cách tính các chỉ số, hướng dẫn thực hành để đối chiếu từng checkpoint và mô-đun `vi_text.py` có sẵn trong repo để chuẩn hóa, tách câu tiếng Việt. [Hợp đồng phép đo](../../docs/contracts.md), [Hướng dẫn thực hành](../../docs/student_guide.md), [Mô-đun xử lý tiếng Việt](../../lab/src/vi_text.py)
