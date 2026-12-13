# Ôn vấn đáp ngày 15/12 · Online Multiple-Choice Testing Application

Phân công dưới đây là đề xuất để ôn. Nhóm cần xác nhận theo đóng góp thực tế. Đọc phần chung trước. Sau đó mỗi người mở mã nguồn của phần mình, trả lời bằng tiếng Anh trong 15–30 giây rồi chỉ ra điều kiện trong code quyết định kết quả. Các đường dẫn tính từ thư mục `online-testing-app`. Dùng Ctrl+F tìm tên hàm hoặc tên lệnh trong tệp được dẫn.

- [Nền tảng cả nhóm](#chung)
- [Trần Hữu Đức · Socket, đồng thời, phòng và chấm bài](#duc)
- [Trần Anh Dũng · Mục tiêu, kiến trúc, giao thức và tích hợp](#dung)
- [Trần Cao Phong · Danh tính, quyền, lớp, bài tập và dữ liệu](#phong)
- [Lê Diễm Hằng · Tkinter, lịch sử, biểu đồ và nghiệm thu](#hang)

<a id="chung"></a>
## 1. Nền tảng cả nhóm

**Câu mở đầu gợi ý**

> Our application lets teachers run live quizzes and assign homework. Students can also practice individually. A C server checks permissions, saves answers and grades each attempt. The Windows desktop clients communicate directly with it over TCP.

### Vẽ kiến trúc trong 30 giây

```text
Máy Windows A · Tkinter ─── TCP ───┐
Máy Windows B · Tkinter ─── TCP ───┴─► IP LAN máy chủ, cổng 5051
                                      │ Docker chuyển cổng
                                      ▼
                                 Linux container
                                 C/POSIX server
                                      │ SQLite
                                      ▼
                                 testing-app.sqlite3
```

- Dùng IP LAN của **máy khác đang chạy Docker**, cổng được công bố cho LAN. Trên máy Windows chạy client, `127.0.0.1` trỏ về chính máy đó. `INADDR_ANY` là địa chỉ bind bên server. VPS cũ đã bị xóa. Đừng dùng tên miền trong tài liệu checkpoint cũ làm bằng chứng hệ thống đang hoạt động.
- Cổng 5051 nhận giao thức ứng dụng trực tiếp. Tkinter gọi socket Python, C đọc bằng `recv`. Không có tầng HTTP, trình duyệt hay máy chủ Python chuyển tiếp. SQLite là thư viện bên trong tiến trình C. Mỗi client giữ kết nối để vừa gửi yêu cầu vừa nhận thông báo.
- TCP chuyển dòng byte tin cậy, đúng thứ tự **trên từng kết nối**. Hai client khác nhau có thể đến server theo thứ tự bất kỳ. Dùng UDP sẽ cần tự xử lý thất lạc, trùng và thứ tự nếu muốn cùng mức đảm bảo. TCP vẫn có thể đứt sau khi SQLite đã ghi xong.
- Bản này dùng TCP thuần, chưa có TLS. Băm mật khẩu trong database không mã hóa đường truyền. Dùng tài khoản thử riêng trên LAN tin cậy. Khi mở rộng cần bảo vệ kênh truyền và xác minh danh tính server.

### Theo dấu một lần chọn B

Ví dụ minh họa cho Student đã đăng nhập, sở hữu lượt 82 và câu 19 thuộc đề đó. Mỗi dòng kết thúc bằng một byte LF. Hai dòng đầu là một cặp. Dòng cuối minh họa một thông báo độc lập khi bài hết giờ sau đó.

```jsonl
{"type":"ANSWER_SET","request_id":17,"data":{"attempt_id":82,"question_id":19,"choice":"B"}}
{"type":"RESPONSE","request_id":17,"ok":true,"data":{"attempt_id":82,"question_id":19,"choice":"B"}}
{"type":"EVENT","event":"ATTEMPT_FINALIZED","data":{"attempt_id":82,"assessment_id":7,"end_reason":"TIMEOUT"}}
```

1. [client/features/attempts.py](../../client/features/attempts.py) chạy `answer_changed → save_answer`, rồi gọi `send` trong [controller.py](../../client/shared/controller.py). GUI nhớ lựa chọn tạm và hàm xử lý phản hồi.
2. [client/shared/network.py](../../client/shared/network.py) chạy `request → _send`. JSON mã hóa UTF-8, thêm LF, xếp hàng và gọi `sendall`.
3. [server/main.c](../../server/main.c) chạy `serve → process`. Gom đủ dòng, kiểm tra cấu trúc, xử lý hạn, xác thực phiên và xét quyền gọi lệnh.
4. [exam](../../server/features/attempts/exam.c), [answers](../../server/features/attempts/answers.c) chạy `handle_exam → attempt_write → save_answer`. Kiểm tra chủ lượt, trạng thái, thời gian, câu hỏi và lựa chọn. Ghi vào `answers`.
5. `process` kết thúc giao dịch rồi `serve` gọi `send_json`. Client chạy `_receive → _drain_messages`, tra `pending[17]` để cập nhật câu đã lưu. Sự kiện đi vào `_event`.

**Phân biệt ba mức xác nhận.** Nút vừa bấm chỉ đổi lựa chọn cục bộ. `sendall` thành công cho biết hệ điều hành đã nhận các byte để gửi. Chỉ phản hồi thành công của ứng dụng mới xác nhận thao tác đã ghi. Nếu mất phản hồi, kết nối lại và đọc trạng thái trên server trước khi thử lại.

### Ma trận đề và cách rút ngẫu nhiên

- Teacher tạo Room hoặc Homework, Student tạo Practice hoặc phòng cá nhân. Điền thông tin chung → Next → chọn chủ đề theo tên → Preview → Confirm. Admin xem số lượng qua Topics → Question pool.
- **Random** gộp các chủ đề và độ khó được tích. Có thể không xuất hiện một số chủ đề. **Balanced** bắt buộc có ít nhất một câu mỗi chủ đề, tổng phần trăm bằng 100. **Custom** nhập chính xác số Easy, Medium, Hard cho từng hàng. Hàng toàn 0 không tham gia.
- Trong server/features/questions/blueprint.c, quotas dùng phần dư lớn nhất. Ví dụ 7 × (40%,40%,20%) ra 2,8 / 2,8 / 1,4, làm tròn thành 3 / 3 / 1. Khi hòa, ưu tiên Easy rồi Medium rồi Hard. assign_one phân bổ vào chủ đề ít câu nhất còn khả năng nhận, có thể chuyển câu đã phân bổ qua cạnh ngược. Nếu không thể phủ đủ chủ đề thì báo thiếu.
- **How are questions chosen?** *We sample without replacement from the approved pools. Reservoir sampling keeps a fixed number of IDs per cell. Fisher–Yates then shuffles all selected IDs.* Với pool cần k câu, giữ k ID đầu. Ở câu thứ n, sinh số đều từ 0 đến n−1, nếu nhỏ hơn k thì thay ID ở vị trí đó. Random dùng một pool chung.
- QUESTION_POOL_STATS chỉ trả số lượng. BLUEPRINT_PREVIEW nhận cấu hình trực tiếp. ROOM_CREATE, HOMEWORK_CREATE và PRACTICE_START nhận trường selection. Ví dụ dữ liệu preview dưới đây giả định hai ID lấy từ danh sách chủ đề.

```json
{"mode":"BALANCED","topic_ids":[1,2],"question_count":5,"difficulty_percent":{"EASY":40,"MEDIUM":40,"HARD":20}}
```

- Room và Homework lưu cấu hình đã xác nhận trong selection_rules. Start room rút một lần cho cả phòng. Bài tập rút từng lượt mới, Practice rút ngay. Khi quay lại đọc attempt_items, không rút lại. Nếu thiếu sau khi Admin ngừng dùng câu hỏi, phòng vẫn WAITING. Chủ phòng dùng Edit blueprint, xem lại rồi xác nhận. Không tự đổi ma trận hay tiêu quota khi thất bại.
- **Why keep both rules and snapshots?** *The rules specify what to draw. The snapshot preserves the exact paper each student received.* Xem server/features/questions/selection.c, server/features/questions/blueprint.c và tests/test_blueprint.py.

### Các khái niệm dễ nhầm

| Cặp cần phân biệt | Ví dụ để trả lời |
|---|---|
| Kết nối và phiên | Socket đứt thì phải kết nối lại. Phiên còn hiệu lực có thể dùng token để `AUTH_RESUME`. Đăng nhập mới hoặc đổi mật khẩu thành công làm phiên cũ mất hiệu lực. |
| Vai trò và phạm vi | Teacher được gọi `HOMEWORK_RESULTS` nhưng phải quản lý bài cùng các lớp đích. Admin quản trị, Teacher tổ chức, Student làm bài. |
| Assessment và attempt | Một phòng có một `assessment_id`. Hai người thi có hai `attempt_id`, cùng đề và hạn nhưng đáp án độc lập. |
| Hạn lượt và hạn bài tập | `deadline_at` chốt một lượt. `due_at` đóng cửa sổ bài tập cho cả nhóm. Một học sinh có thể hết giờ trước hạn chung. |
| Điểm và lời giải | `score_visible` cho biết có thể xem điểm. `feedback_visible` cho biết được xem đáp án đúng và giải thích. Hai cờ có thể khác nhau. |
| Dữ liệu và sự kiện | Sự kiện báo có thay đổi. Mở lại `HISTORY`, `ATTEMPT_GET`, `ATTEMPT_RESULT` hoặc `NOTIFICATIONS_LIST` để đọc dữ liệu theo quyền hiện tại. |

### Tra cứu lỗi khi demo

1. Student bấm **Show activity**. Tìm dòng ANSWER_SET và lấy số sau trace #. Khi muốn kiểm tra lỗi, thử tạo phòng nhiều câu hơn số câu đã duyệt trong một topic. Form phải báo INSUFFICIENT_QUESTIONS.
2. Admin mở **Activity log → Request traces**. Nhập số vào Trace # rồi Search. Reset để bỏ bộ lọc. Có thể lọc theo User ID, Command hoặc Result code. Bảng hiển thị tối đa 100 dòng mới nhất, số liệu tổng hợp tính trên tất cả dòng khớp còn lưu.
3. Nhật ký quyết định trả lời ai làm gì với tài nguyên nào. Trace ghi kết quả của một request, bao gồm lỗi. request_id là số do từng client chọn và có thể trùng giữa hai máy. trace_id do SQLite cấp. Không có mật khẩu, token hay nội dung đáp án trong bảng trace.
4. Mở server/main.c hàm record_trace, server/features/accounts/admin.c hàm traces_list, server/app-schema.sql trigger trim_request_traces. Mỗi request được đo bằng đồng hồ monotonic từ lúc xử lý frame tới sau commit hoặc rollback, gồm thời gian chờ khóa. Không bao gồm gửi reply, độ trễ mạng hay thời gian vẽ GUI. PING, HEALTH và TRACES_LIST không tự thêm dòng. Chỉ giữ 5.000 trace mới nhất. Nếu lưu trace lỗi, kết quả nghiệp vụ đã commit vẫn giữ nguyên.
5. **How do you investigate a failed save?** *I match the trace ID in the client activity log with the server record, check the result and processing time, then reload the saved answer. A missing reply alone cannot tell us whether the write committed.*

### Tự kiểm tra nhanh

**What happens if one TCP read returns half a message?**  
*We keep the bytes and wait for the newline. One read can also contain several complete messages.*  
Vẽ hai lần đọc `{"ty` và `pe":...}\n{...}\n`. Lần đầu xử lý 0 dòng, lần sau xử lý 2 dòng. Dấu xuống dòng trong nội dung chuỗi JSON được escape.

**Can the client decide who gets a score?**  
*The server checks who owns the attempt and whether the release policy allows disclosure.*  
Chỉ ra `reads_attempt` rồi `visibility`. Được phép đọc bản ghi chưa chắc đã được nhận điểm.

**What if a student disconnects during a timed test?**  
*The server keeps the deadline. It grades the answers stored by that deadline, even if the student is offline.*  
Lượt vẫn tồn tại trong SQLite. Nếu còn giờ, kết nối lại rồi mở đúng lượt. Nếu hết giờ, kiểm tra trạng thái chốt và quyền xem kết quả.

<a id="duc"></a>
## 2. Trần Hữu Đức · 20225963

> I handle server socket I/O and the room lifecycle, including admission, concurrent joins, starting the test and enforcing its deadline.

### Mở code theo thứ tự

| Tệp | Hàm cần tìm | Điểm phải chỉ ra |
|---|---|---|
| [server/main.c](../../server/main.c) | `main → serve → process → send_json` | Socket lắng nghe, socket từng client, bộ đệm dòng, vòng lặp gửi |
| [server/shared/app.h](../../server/shared/app.h) | `App`, `Client`, `MAX_FRAME` | Dữ liệu dùng chung, trạng thái theo kết nối và khóa |
| [server/main.c](../../server/main.c) | `timer_loop`, `event_loop` | Hai luồng nền riêng, lấy hạn và thông báo từ SQLite |
| [rooms](../../server/features/rooms/rooms.c), [selection](../../server/features/questions/selection.c), [start](../../server/features/attempts/start.c) | `room_join → room_start → stored_paper → select_paper → new_attempt → snapshot` | Chốt danh sách, rút đề một lần, tạo lượt cho từng người |
| [practice](../../server/features/practice/practice.c), [start](../../server/features/homework/start.c), [answers](../../server/features/attempts/answers.c), [scoring](../../server/features/attempts/scoring.c), [rooms](../../server/features/rooms/rooms.c) | `practice_start`, `homework_start`, `attempt_write`, `exam_tick`, `finalize`, `room_end` | Ai được ghi, khi nào dừng và cách tính điểm |

### Từ kết nối đến bài đã chấm

1. `socket(AF_INET, SOCK_STREAM, 0)` tạo socket IPv4. `SO_REUSEADDR` hỗ trợ bind lại địa chỉ. `htons` đổi cổng sang thứ tự byte mạng. `bind → listen → poll → accept` nhận kết nối. Socket lắng nghe tiếp tục chờ người khác, socket mới giao cho một pthread chạy `serve`.
2. `serve` đọc từng đợt tối đa 8192 byte, giữ phần dư tới LF, bỏ CR ngay trước LF. Giới hạn nội dung khung là 1 MiB. Nếu vượt, C cố gửi `FRAME_TOO_LARGE` với ID 0 rồi đóng kết nối. `recv` trả 0 nghĩa là phía kia đã đóng chiều gửi. Gặp `EINTR` thì thử lại.
3. Phòng đi từ `WAITING → ONGOING → FINISHED`. Khi có người mới vào, xét lớp, trạng thái, mã phòng riêng và sức chứa. Chủ phòng bắt đầu thì kiểm lại Student còn hoạt động và đủ điều kiện lớp. Phòng trống trả `EMPTY_ROOM`. Nếu ngân hàng thiếu câu đã duyệt, trả `INSUFFICIENT_QUESTIONS`. Chỉ khi đủ mới tạo lượt chung hạn cho danh sách đã chốt, kể cả người đang mất mạng.
4. Luyện tập có thể không giới hạn giờ. Chỉ luyện tập không giờ mới dùng `PRACTICE_ABANDON` để chuyển sang `ABANDONED`, không tính điểm. Bài tập đang làm dở trả lại lượt cũ. Lượt mới có hạn `min(now + duration_seconds, due_at)`.
5. `ANSWER_SET` ghi hoặc cập nhật theo cặp lượt–câu. `choice: null` xóa lựa chọn. Khi `ATTEMPT_SUBMIT` có trường `answers`, C kiểm tra toàn bộ rồi thay **toàn bộ** tập đáp án. Bỏ trường này thì chấm các câu đã lưu. Gửi `{}` trong trường này sẽ xóa hết lựa chọn.
6. `finalize` chỉ cập nhật lượt `ACTIVE`. Lý do có thể là `MANUAL`, `TIMEOUT` hay `OWNER_ENDED`. Điểm bằng `100.0 × số đúng / tổng số câu trong attempt_items`, kể cả câu bỏ trống trong mẫu số. Nếu mẫu số bằng 0, code trả 0. Một người nộp sớm không đóng phòng.

### Vấn đáp

1. **Does listen with a backlog of 64 limit us to 64 users?**  
   *No. The backlog concerns pending connections. We separately cap the active client list at 128.*  
   Chỉ `listen(fd,64)` và `count>=128`. Các kết nối chưa đăng nhập cũng chiếm chỗ.

2. **Why do you loop over send?**  
   *A successful send may write only part of the frame. We advance by the actual byte count and send the rest.*  
   Giữ `write_mutex` cho cả dòng kể cả LF, tránh luồng gửi event chen byte vào giữa response. Thứ tự hai dòng hoàn chỉnh vẫn có thể thay đổi.

3. **Which operations really run in parallel?**  
   *Clients can wait for network I/O independently. A shared mutex serializes database work on the common connection.*  
   `a->mutex` bảo vệ phần xử lý nghiệp vụ và DB, `clients_mutex` bảo vệ danh sách kết nối, `write_mutex` thuộc từng client. Cách này dễ kiểm soát nhưng một giao dịch lâu sẽ làm các yêu cầu khác chờ.

4. **Could two students take the last seat?**  
   *The server checks capacity and inserts the member inside the same serialized transaction.*  
   Người đến sau thấy số lượng đã tăng và nhận `ROOM_FULL`. Người đã có tên được trả trạng thái đã vào, không chiếm ghế thứ hai.

5. **The student clicked before the deadline. Why was the answer rejected?**  
   *We use server processing time. Network delay and time waiting for the lock can push the request past the deadline.*  
   `received_at` lấy trong `process` khi đã có khóa. `clock_now(c) >= deadline_at` chặn ghi kể cả đúng giây hết hạn.

6. **Why check deadlines in two places?**  
   *The timer closes idle attempts. The request path also checks deadlines before processing a command.*  
   Luồng nền nghỉ khoảng 150 ms sau mỗi vòng. `process` chốt hạn trong giao dịch riêng và `attempt_write` còn chặn ghi muộn. Không cam kết luồng thức đúng từng mili giây.

7. **What if timeout and submit happen together?**  
   *Only an active attempt can be finalized. A repeated submit returns the existing result.*  
   Xem điều kiện SQL và `sqlite3_changes`. Nếu lượt đã chốt, gửi lại submit không thay đáp án hay chấm lần hai. Ghi lẻ sau hạn bị từ chối.

8. **Why copy the questions into each attempt?**  
   *The snapshot preserves the exact paper and grading key even if the question bank changes later.*  
   `stored_paper` chạy một lần khi mở phòng. `snapshot` chép thứ tự, đề, lựa chọn, đáp án và giải thích cho từng lượt. Dữ liệu chấm nằm trên server.

### Bài tập tự chấm

- Phòng 4 câu, đã lưu 2 đúng, 1 sai, 1 trống. Mất mạng và hết hạn. **Đáp án** là 50 điểm, `FINALIZED/TIMEOUT`. Nếu chủ phòng kết thúc trước hạn thì lượt còn hoạt động kết thúc với `OWNER_ENDED`.
- Vẽ hai luồng cùng ghi một socket rồi khoanh đoạn khóa. Sau đó tìm `test_deadline_finalizes_saved_answers_and_blocks_late_writes` và `test_snapshot_survives_source_edit_and_restart` trong [test_exam.py](../../tests/test_exam.py). Giải thích mỗi test sẽ phát hiện lỗi nào nếu bỏ điều kiện tương ứng.

<a id="dung"></a>
## 3. Trần Anh Dũng · 20226031

> I coordinate integration and cover TCP framing, session management, authorization, activity logs, submission and scoring.

### Dẫn từ yêu cầu tới bằng chứng

| Câu cần bảo vệ | Mở code | Cách kiểm chứng |
|---|---|---|
| Ai được làm gì? | [access.c](../../server/shared/access.c) `policy → authorize_use_case`, [boundaries.py](../../client/shared/boundaries.py) `boundary_for` | Đối chiếu lệnh được hiện trên GUI với [test_access.py](../../tests/test_access.py) gọi trực tiếp |
| Một lệnh được xử lý ra sao? | [main.c](../../server/main.c) `shape_valid → process`, [db.c](../../server/shared/db.c) `ok`, [errors.c](../../server/shared/errors.c) `fail` | [test_auth_transport.py](../../tests/test_auth_transport.py) chia khung, ghép khung và JSON lỗi |
| Mất phản hồi hoặc DB lỗi thì sao? | `process`, `event_loop`, [network.py](../../client/shared/network.py) `_receive` | [test_transactions.py](../../tests/test_transactions.py) ép lỗi ghi điểm, [test_defense.py](../../tests/test_defense.py) kiểm tra gián đoạn qua hạn |
| Toàn hệ thống có phối hợp đúng? | [assessment](../../server/shared/assessment.c), [results](../../server/features/attempts/results.c) `reads_attempt → visibility → result` | [test_golden_path.py](../../tests/test_golden_path.py) đi từ duyệt câu hỏi đến kết quả của hai Student |

### Kể một câu chuyện xuyên suốt

**Mục tiêu** là tổ chức kiểm tra cho đúng người, dùng nội dung đã duyệt, giữ được bài khi gián đoạn và công bố kết quả đúng lúc. Áp dụng cho ba tình huống khác nhau.

| Hình thức | Điều kiện bắt đầu | Cách chốt | Student được xem khi nào? |
|---|---|---|---|
| Phòng trực tiếp | Có tên khi chủ phòng bắt đầu, cùng đề và hạn | Tự nộp, hết hạn hoặc chủ phòng kết thúc | Chờ phòng `FINISHED` theo chính sách phòng |
| Bài tập | Thuộc danh sách được giao, trong cửa sổ thời gian và còn lượt nếu bắt đầu mới | Tự nộp hoặc đến hạn lượt | `AFTER_CLOSE` tự mở khi đến hạn chung. `MANUAL` cần Teacher công bố. Công bố trước hạn chỉ mở tổng điểm, lời giải vẫn đợi hạn chung |
| Luyện tập | Student chọn bộ lọc, đủ câu đạt yêu cầu | Tự nộp hoặc hết giờ nếu có hạn | Sau khi chấm. Bỏ lượt không giờ thì không có điểm |

**Luồng tích hợp.** Teacher tạo câu, Admin duyệt, Teacher mở phòng cho lớp. Hai Student tham gia. Khi `ROOM_START` thành công, server tạo hai lượt cùng hạn và ghi thông báo riêng. Student 1 nộp sớm nên đã có điểm lưu trong DB nhưng chưa thấy điểm. Student 2 mất kết nối sau một lần lưu đã xác nhận. Server chấm khi hết giờ rồi đóng phòng. Cả hai truy vấn lại kết quả theo quyền. Teacher quản lý có thể xem lượt học sinh đã chốt sớm hơn thời điểm học sinh được xem.

**Kiểu lỗi trong C.** [errors.h](../../server/shared/errors.h) định nghĩa `AppError` gồm mã `ErrorCode` và thông báo. Ví dụ, `fail(ERR_LAST_ACTIVE_ADMIN)` trả về mã `LAST_ACTIVE_ADMIN`. Hàm `fail_with_details` thêm danh sách các ô thiếu câu để GUI hiển thị.

**Đọc mã lỗi theo tầng.** Với yêu cầu đúng cấu trúc, `process` kiểm tra phiên trước khi xét lệnh riêng tư. Chưa đăng nhập gọi `ROOM_START` sẽ gặp `UNAUTHENTICATED`. Admin đăng nhập hợp lệ gọi lệnh này bị `FORBIDDEN`. Chủ phòng hợp lệ mở phòng chưa có ai gặp `EMPTY_ROOM`. Chỉ sửa lớp gây lỗi, tránh quy mọi trường hợp về “mạng yếu”.

### Vấn đáp

1. **Why did you choose a persistent TCP connection?**  
   *Both sides can send messages on the same connection. A waiting student can receive a room event without opening a new connection.*  
   TCP song công. Một socket chở yêu cầu, phản hồi và sự kiện. GUI vẫn đọc lại dữ liệu để đồng bộ.

2. **Why use one JSON object per line?**  
   *JSON is readable in both languages. The newline gives us a simple frame boundary over a byte stream.*  
   Python dùng `json`, C dùng cJSON. Phải giới hạn kích thước, đợi đủ byte trước khi giải mã và tránh xuất JSON nhiều dòng.

3. **How does the client match a response when an event arrives first?**  
   *Responses carry a request ID. Events use a separate message type and event name.*  
   Client tra bảng `pending`. Server yêu cầu ID nguyên dương tối đa `2^53−1` để biểu diễn chính xác với số kiểu double của cJSON. Event không lấy mất callback của request.

4. **Does reusing a request ID prevent duplicate writes?**  
   *No. It only correlates replies. For an uncertain write we inspect server state before retrying.*  
   Server không có bảng chống trùng theo ID. Nộp lại lượt đã chốt trả kết quả cũ nhờ logic nghiệp vụ. Gửi lại lệnh tạo phòng có thể tạo phòng mới.

5. **Why are there two transactions in process?**  
   *The first commits expired attempts. The second runs the requested operation, which may fail independently.*  
   Ví dụ câu trả lời muộn bị từ chối. Rollback của lệnh đó không làm sống lại lượt đã chốt ở bước trước.

6. **What if scoring fails after the attempt status changes?**  
   *The server rolls back the entire submission and returns an error. The previous saved state survives.*  
   Test dùng trigger SQLite chặn ghi `score`. Sau lỗi, test kiểm tra lượt còn `ACTIVE`, điểm vẫn NULL rồi bỏ trigger và nộp lại trên DB thử.

7. **Will an offline client receive every event after reconnecting?**  
   *Live delivery can be missed. We reload the current state and can query recent notifications.*  
   `event_loop` bắt đầu từ ID lớn nhất hiện có, lấy các dòng mới theo thứ tự, lọc người nhận và kiểm tra phiên. `NOTIFICATIONS_LIST` trả tối đa 100 thông báo gần nhất của người gọi. Không có cam kết phát lại mọi sự kiện.

8. **What would limit this design in a larger school?**  
   *A thread per connection consumes resources, and database operations share one lock. I would measure waiting time and throughput before changing the design.*  
   Có thể đo thời gian chờ khóa, độ trễ xác nhận lưu và số client cùng lúc. Giới hạn 128 là điều kiện trong code, chưa chứng minh 128 người thi đạt một mức độ trễ cụ thể.

9. **How do you prove the permission rules survive a different client?**  
   *We send commands directly to the C server under different roles and check both the error and the stored state.*  
   Nêu một lệnh sai vai trò và một lệnh đúng vai trò nhưng sai chủ tài nguyên. Với dữ liệu ẩn, kiểm tra trường nhạy cảm có thực sự vắng mặt trong JSON.

### Bài tập tự chấm

- Vẽ trục thời gian **commit → mất mạng → reconnect**. Nếu thao tác là tạo phòng, đọc lại `ROOM_LIST` và chi tiết phòng trước khi tạo tiếp. Nếu thao tác là nộp, tra `HISTORY` và `ATTEMPT_RESULT` theo lượt. Nêu vì sao một ID request cũ chưa đủ để quyết định.
- Bài tập hạn 10 giờ, công bố thủ công lúc 9 giờ 30, học sinh đã nộp lúc 9 giờ 20. **Đáp án** lúc 9 giờ 25 cả hai cờ đều tắt, 9 giờ 35 chỉ thấy tổng điểm, đến 10 giờ được xem cả phản hồi. Nếu chưa từng công bố theo `MANUAL`, chỉ đến hạn vẫn chưa đủ.
- Mở `test_outage_over_deadline_and_hidden_score`. Chỉ ra test dừng tiến trình, điều chỉnh hạn đã qua trên **DB tạm** rồi khởi động lại. Phân biệt mô phỏng gián đoạn này với việc ngồi chờ mất mạng thật trên LAN.

<a id="phong"></a>
## 4. Trần Cao Phong · 20226061

> I cover account management, question classification, room discovery and answer updates. I also explain the data model behind class membership and homework.

### Bản đồ dữ liệu và hàm

| Tệp | Tìm theo tên | Trả lời được câu nào? |
|---|---|---|
| [auth.c](../../server/features/accounts/auth.c), [main.c](../../server/main.c) | `handle_auth`, `new_session`, `token_hash`, `session_valid` | Danh tính trên kết nối lấy từ đâu? |
| [admin.c](../../server/features/accounts/admin.c), [db.c](../../server/shared/db.c) | `account_change`, `audit_log`, `prepare`, `notify_user` | Đổi quyền ảnh hưởng phiên thế nào? Lưu dấu vết gì? |
| [questions](../../server/features/questions/questions.c), [classes](../../server/features/classes/classes.c) | `question_create`, `question_review`, `class_join`, `class_member_action`, `end_membership` | Ai duyệt nội dung, ai được vào và rời lớp? |
| [validation](../../server/shared/validation.c), [homework](../../server/features/homework/homework.c) | `owns_class`, `owned_homework`, `homework_create`, `homework_results`, `homework_release` | Giao nhiều lớp, chọn điểm và công bố ra sao? |
| [app-schema.sql](../../server/app-schema.sql) | `recipients`, `recipient_classes`, `one_active_attempt`, `answers` | Ràng buộc nào giữ dữ liệu nhất quán? Schema chạy thật có 18 bảng, gồm cả `selection_rules` và `request_traces`. |

### Ba luồng phải giải thích được

**Đăng nhập và đổi mật khẩu.** `REGISTER` ghi vai trò Student. `LOGIN` xác minh mật khẩu bằng libsodium và kiểm tra tài khoản hoạt động. `new_session` sinh 32 byte ngẫu nhiên, mã hóa thành 64 ký tự hex, trả token cho client và lưu bản băm trong SQLite. Phiên có thời hạn 8 giờ tại lúc tạo. Đăng nhập mới và `AUTH_RESUME` thành công đều kết thúc phiên cũ và cấp token mới. Lệnh riêng tư kiểm tra lại token hash, user, thời hạn, `ended_at` và trạng thái tài khoản.

`CHANGE_PASSWORD` dùng phiên hiện tại, nhận `current_password` và `new_password`. GUI kiểm tra ô nhập lại rồi bỏ trường `repeat` trước khi gửi. Mật khẩu mới phải khác mật khẩu hiện tại và dài 8–128 byte. Nếu sai mật khẩu hiện tại, phiên vẫn giữ nguyên. Khi thành công, server lưu băm mới, thu hồi các phiên và ghi nhật ký. Xem [test_password.py](../../tests/test_password.py). Người dùng đăng nhập lại bằng mật khẩu mới. Hạn làm bài vẫn chạy.

**Từ câu hỏi đến đề.** Admin tạo chủ đề. Câu hỏi mới cần chủ đề đã duyệt, độ khó hợp lệ, bốn lựa chọn A–D và một đáp án đúng. Câu vào `PENDING`. Admin quyết định `APPROVED`, `REJECTED` hoặc `REVISION_REQUIRED`. `select_paper` lọc cả trạng thái chủ đề và câu. `QUESTION_DEACTIVATE` chuyển câu đã duyệt sang `REJECTED`, loại khỏi lần rút đề sau. Đề đã cấp có bản sao riêng trong `attempt_items`.

**Từ lớp đến bài tập.** Khi Student tự vào lớp mới, lớp `PUBLIC` tạo yêu cầu `PENDING` chờ duyệt, `PRIVATE` cần đúng mã để vào `ACTIVE`, `RESTRICTED` yêu cầu Teacher thêm. `CLASS_REJECT` xử lý yêu cầu đang chờ, `CLASS_REMOVE` và `CLASS_LEAVE` xử lý thành viên đang hoạt động. Rời hoặc bị đưa ra khỏi lớp sẽ xóa tên trong phòng lớp còn chờ. Các bài đã giao và phòng đã bắt đầu giữ danh sách riêng.

Ví dụ lớp A có An và Bình, lớp B có Bình và Chi. Teacher phải quản lý cả hai lớp. Một bài giao chung tạo 2 dòng lớp đích trong `assessment_targets`, 3 người trong `recipients` và 4 quan hệ nguồn trong `recipient_classes`. Bình nhận bài một lần và có hai lớp nguồn. Người vào lớp sau không tự nhận bài đã phát.

### Vấn đáp

1. **Can a user register as an administrator?**  
   *Self-registration always creates a Student. The server sets the role in the insert statement.*  
   Mở `REGISTER` trong `handle_auth`. Trường vai trò tùy ý từ client không quyết định quyền.

2. **Why store a token hash if the password is already hashed?**  
   *A password proves identity at login. A random token represents a session that we can expire or revoke separately.*  
   Mật khẩu được kiểm bằng `crypto_pwhash_str_verify`. Token ngẫu nhiên dùng `crypto_generichash`. Mất kết nối không bắt buộc phải gửi lại mật khẩu nếu phiên hợp lệ.

3. **What happens to the first laptop after a second login?**  
   *The old session ends. Its next protected command fails even if the TCP connection is still open.*  
   Phân biệt đóng phiên logic với đóng socket. `ended_at` khiến `session_valid` thất bại. Sau đổi mật khẩu cũng không dùng token cũ để khôi phục được.

4. **Can an administrator disable the last active administrator?**  
   *The server counts active administrators and rejects the change if it would leave none.*  
   Tìm `LAST_ACTIVE_ADMIN`. Thay đổi thật được ghi lý do, giá trị cũ và mới, thu hồi phiên. Gửi lại đúng trạng thái hiện tại trả `changed=false`.

5. **Why check every class when a teacher owns the homework?**  
   *A single assignment can span several classes. We must verify the teacher still manages every target class.*  
   Xem `owned_homework` và `reads_attempt`. Quyền xem bài một lớp không tự mở dữ liệu của lớp khác.

6. **What keeps a student in two classes from getting two quotas?**  
   *We use one recipient per assignment and student. A separate table records each source class.*  
   `INSERT OR IGNORE` kết hợp khóa ghép chống trùng. Số lượt dựa trên bài và người dùng, không nhân theo số lớp.

7. **What stops two active attempts for the same homework?**  
   *We return the existing active attempt first. A partial unique index also enforces one active attempt per assessment and user.*  
   `one_active_attempt` chỉ áp dụng khi `status='ACTIVE'`. Khi lượt đã chốt, lượt tiếp theo dùng `ordinal` mới và phải còn quota.

8. **How do you handle user input in database queries?**  
   *We prepare SQL statements and bind typed values. We also validate business rules before writing.*  
   Chỉ `sqlite3_prepare_v2`, `sqlite3_bind_int64` và `sqlite3_bind_text`. Gắn tham số tách giá trị khỏi câu SQL. Điều kiện sở hữu, thời gian và kiểu dữ liệu vẫn phải kiểm tra riêng.

9. **Why keep audit records and notifications separately?**  
   *Audit records explain who changed a resource. Notifications tell an affected user what happened.*  
   Admin tra `AUDIT_LIST`. Người dùng tra `NOTIFICATIONS_LIST` theo chính mình. Ví dụ thay đổi vai trò cần giải trình lý do và báo cho tài khoản liên quan.

### Bài tập tự chấm

- Vẽ khóa của ba bảng giao bài từ ví dụ An, Bình, Chi. Thêm Dũng vào lớp B sau khi giao. **Đáp án** vẫn là 3 người nhận, Bình có 2 nguồn. Mở [test_manage.py](../../tests/test_manage.py), tìm `test_multi_class_assignment_deduplicates_and_freezes_recipients`.
- Đăng nhập hai lần bằng cùng tài khoản thử trên hai kết nối. Dự đoán `WHOAMI` trên kết nối đầu trả `UNAUTHENTICATED`. Đối chiếu [test_auth_transport.py](../../tests/test_auth_transport.py) với `test_new_session_revokes_old_editing_connection`. Sau đổi mật khẩu thành công, thử đăng nhập bằng mật khẩu cũ và khôi phục bằng token cũ. Cả hai phải thất bại.

<a id="hang"></a>
## 5. Lê Diễm Hằng · 20225970

> I cover the Tkinter GUI, individual practice, completed-room results, history and statistics. I check how the interface handles delayed replies.

### Tìm đúng màn hình và luồng xử lý

| Tệp | Hàm | Vai trò trong luồng |
|---|---|---|
| [boundaries.py](../../client/shared/boundaries.py) | `boundary_for → ActorBoundary.build`, `permits` | Chọn các tab và lệnh theo vai trò |
| [network.py](../../client/shared/network.py) | `connect → request → _send`, `_receive`, `_disconnect` | Xử lý socket và hàng đợi ở luồng nền |
| [controller.py](../../client/shared/controller.py) | `send → _drain_messages`, `_tick`, `_event` | Gắn callback, xử lý timeout và event trên luồng Tk |
| [rooms.py](../../client/features/rooms.py), [attempts.py](../../client/features/attempts.py) | `room_detail → open_attempt → answer_changed → save_answer → submit_attempt` | Mở đúng đề, lưu câu, nộp cả tập lựa chọn |
| [reports.py](../../client/features/reports.py), [attempts.py](../../client/features/attempts.py), [dialogs.py](../../client/shared/dialogs.py) | `resume_history`, `review_result`, `show_result_rows`, `refresh_statistics`, `draw_statistics` | Mở lại lượt, đọc kết quả, vẽ biểu đồ |
| [assessment](../../server/shared/assessment.c), [results](../../server/features/attempts/results.c) | `history`, `statistics`, `visibility` | Xác định phạm vi, điểm đại diện và dữ liệu được phép hiện |

**Đi từ người dùng đến tab.** Admin có tổng quan, tài khoản, chủ đề, câu hỏi, nhật ký và thông báo. Teacher có lớp, bài tập, phòng, câu hỏi, lịch sử, thống kê và thông báo. Student có luyện tập, phòng, lớp, bài tập, lịch sử, thống kê, bài đang làm và thông báo. Nút đổi mật khẩu dùng chung khi đã đăng nhập. Student có thể tổ chức phòng cá nhân. Teacher có thể quản lý phòng nhưng không vào làm bài.

**Đi từ phòng chờ đến lưu đáp án.** Khi cửa sổ chi tiết phòng đang mở và sự kiện phòng tới, GUI làm mới dữ liệu. `room_detail` đọc lượt của chính người dùng. Với Student, phòng đang diễn ra, lượt chưa tự mở và không có lượt khác đang làm cản trở, GUI mở đề một lần. `open_attempt` lấy câu hỏi và các lựa chọn đã lưu. Mỗi lần đổi đáp án tăng số phiên bản cục bộ của câu rồi gửi `ANSWER_SET`. Khi nộp, GUI tạo bản đồ tất cả câu, kể cả câu bỏ trống.

**Đi từ lịch sử đến biểu đồ.** Student mở lại bài đang làm qua History, xem bài đã chấm qua kết quả. Teacher xem lượt thuộc phạm vi quản lý. Server tính số liệu. Canvas vẽ đường điểm gần đây từ cũ đến mới và thanh tỷ lệ đúng từng chủ đề. Bảng có thể xếp mới nhất trước. Khi làm mới, xóa hình cũ rồi vẽ lại, cho cuộn khi có nhiều chủ đề.

### Tính tay để giải thích biểu đồ

Giả sử mọi điểm và lời giải đều đã mở. Cùng một bài tập có ba lượt 40, 90, 60 điểm, mỗi lượt 10 câu. Có thêm bài luyện tập đúng 1/2 câu, tức 50 điểm.

| Chính sách | Điểm bài tập đại diện | Điểm trung bình cùng bài luyện | Tỷ lệ đúng gộp |
|---|---:|---:|---:|
| FIRST | 40 | 45 | (4 + 1) / 12 ≈ 41,67% |
| BEST | 90 | 70 | (9 + 1) / 12 ≈ 83,33% |
| LATEST | 60 | 55 | (6 + 1) / 12 ≈ 58,33% |

Có 4 lượt đã chốt, 1 bài tập và 2 điểm đóng góp vào trung bình. `recent` có thể hiển thị cả ba lần làm lại vì đó là lịch sử điểm nhìn thấy, tối đa 20 lượt. `by_topic` dùng các lượt đại diện đã được xem phản hồi, gom số đúng và tổng câu theo chủ đề. Điểm tổng đã mở sớm vẫn có thể chưa đóng góp vào biểu đồ chủ đề.

### Vấn đáp

1. **Why does the GUI stay responsive during network I/O?**  
   *Worker threads handle connection, sending and receiving. The Tk event loop reads queued messages and updates widgets.*  
   `root.after` gọi `_drain_messages` khoảng mỗi 50 ms. Tránh để `recv` chặn luồng giao diện hoặc cập nhật widget trực tiếp từ luồng mạng.

2. **Why keep local and confirmed answers separately?**  
   *A student can make another choice while the previous save is still pending. We must show which choice the server confirmed.*  
   `local_answers` lưu điều đang chọn, `confirmed_answers` lưu xác nhận, `answer_revisions` giúp phát hiện xác nhận cũ. Kiểm tra cả ID lượt để không cập nhật nhầm bài.

3. **What if I select A, then B, and the reply for A arrives?**  
   *B stays selected. The reply confirms A only, and B remains pending until its own reply arrives.*  
   Callback của A giữ phiên bản lúc gửi. Nếu đã đổi sang B, GUI báo lựa chọn trước đã lưu. Không đánh dấu B thành công dựa trên phản hồi A.

4. **Does a one-second socket timeout mean the save failed?**  
   *The receiver continues after a read timeout. The GUI separately marks a request as unconfirmed after about twenty seconds.*  
   `_receive` bắt `socket.timeout` khi đọc rồi tiếp tục. `_tick` đo thời gian chờ bằng `time.monotonic()`. Hết thời gian chờ phản hồi vẫn có khả năng server đã ghi.

5. **Can a student keep editing offline?**  
   *The interface blocks offline edits. After reconnecting we resume a valid session and reload the attempt from the server.*  
   Khi nối lại, còn token thì thử `AUTH_RESUME`. Nếu thất bại, đăng nhập lại. Mở History và đọc dữ liệu đã lưu trước khi thử lại thao tác chưa xác nhận. Lượt có hạn vẫn bị chốt khi mất mạng.

6. **What happens if the laptop clock is wrong?**  
   *The countdown is an estimate. The server decides whether an answer is still on time.*  
   GUI trừ `time.time()` khỏi `deadline_at`. Khi đếm về 0, GUI hỏi lại trạng thái bằng `ATTEMPT_GET`. Trước khi bắt đầu bài tập muộn, GUI có thể dùng `PING` để cảnh báo thời gian còn lại.

7. **Why can History show a completed test without a score?**  
   *Completion and score release are separate. The server can hide the score until the room closes or the teacher releases it.*  
   GUI đọc `score_visible` và `feedback_visible`. Điểm bằng 0 là dữ liệu thật. Thiếu điểm hoặc giá trị null thì hiện chưa có dữ liệu, tránh vẽ thành 0.

8. **Why can the average score differ from overall accuracy?**  
   *The average gives each selected grade equal weight. Accuracy counts correct answers across all eligible questions.*  
   Dùng hàng BEST trong bảng. Điểm trung bình là 70 nhưng đúng 10 trên 12 câu nên độ chính xác khoảng 83,33%.

9. **How do you avoid showing the previous user’s answers?**  
   *We clear private windows, pending callbacks and attempt data when the session becomes invalid.*  
   Xem `_resume_failed → _clear_private_workspace → _reset_attempt`. Sau đổi mật khẩu thành công cũng yêu cầu đăng nhập lại. Với socket cũ, `_generation` giúp luồng nền nhận ra kết nối đã bị thay thế.

10. **How do you test a chart without depending on a live exam?**  
    *We feed known values to a real Tk canvas and inspect its labels. Separate integration tests exercise the server workflow.*  
    [test_final_stats.py](../../tests/test_final_stats.py) cấp dữ liệu mẫu, kiểm thứ tự, điểm 0, nhiều chủ đề và làm mới khi rỗng. Test có thể bị bỏ qua nếu máy thiếu Tk hoặc màn hình. Chỉ kết luận theo kết quả chạy thực tế.

### Bài tập tự chấm

- Đọc [test_client.py](../../tests/test_client.py), tìm `test_answer_autosave_waits_for_ack_and_preserves_later_choice`. Vẽ ba cột lựa chọn hiện tại, giá trị đã xác nhận, trạng thái GUI. Sau chọn A, chọn B, nhận xác nhận A thì ba cột lần lượt là **B, A, còn chờ**. Sau xác nhận B là **B, B, đã lưu**.
- Dùng cùng bộ số liệu phía trên, che phản hồi bài tập nhưng vẫn mở tổng điểm theo BEST. **Đáp án** là điểm trung bình 70, tỷ lệ đúng chỉ còn 1/2 = 50% từ bài luyện. Nếu che cả tổng điểm bài tập thì trung bình chỉ còn 50.
- Kiểm tra bảng kết quả có hai dòng, một dòng điểm 0 và một dòng thiếu trường điểm. **Đáp án** là hiện 0 ở dòng đầu, dấu gạch ở dòng sau. Mở `show_result_rows` rồi đối chiếu với `test_room_fields_and_withheld_scores`.

---

**Lượt ôn chéo cuối.** Mỗi người chọn một tình huống, trả lời bằng tiếng Anh, mở đúng hàm và chỉ ra dữ liệu trước và sau. Đức hỏi Hằng về xác nhận cũ, Hằng hỏi Phong về phiên bị thu hồi, Phong hỏi Dũng về điểm ẩn và Dũng hỏi Đức về cuộc đua giữa nộp bài và hết giờ. Nếu được hỏi đã kiểm thử chưa, phân biệt kịch bản có trong mã với kết quả của lần chạy thực tế.
