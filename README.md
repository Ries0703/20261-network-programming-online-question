# Online Multiple-Choice Testing Application

Ứng dụng trắc nghiệm cho lớp học. **Giáo viên** tổ chức thi và giao bài tập. **Sinh viên** làm bài, tự luyện theo chủ đề và xem lại những câu đã sai. **Quản trị viên** quản lý tài khoản, duyệt câu hỏi và tra cứu nhật ký.

## Vào thi

1. Kết nối Internet. Giải nén gói client và mở **OnlineTestingClient.exe**.
2. Giữ **anhdung0401.id.vn** và cổng **5051**. Client tự kết nối. Bấm **Connect / reconnect** nếu cần. Khi thấy dòng xanh, đăng nhập bằng tài khoản được cấp.
3. Vào **Rooms → Refresh rooms**, chọn phòng đang **WAITING** và bấm **Join selected**. Giữ cửa sổ phòng mở để nhận đề khi giáo viên bắt đầu.
4. Chọn đáp án và đợi chữ **Saved**. Bạn có thể đổi đáp án trước khi nộp. Nếu nộp sớm, đợi phòng kết thúc rồi xem điểm trong **History**.

Muốn tự luyện, mở **Practice → Start practice**. Để trống thời lượng nếu muốn làm bài không giới hạn giờ. Muốn làm bài được giao, mở **Homework → Start / resume selected**.

## Chạy demo trên nhiều máy

Mỗi máy mở một client và đăng nhập bằng tài khoản riêng. Máy chủ DigitalOcean chạy liên tục. DNS trả IP 188.166.231.157 cho client, sau đó client mở TCP trực tiếp đến cổng 5051. Chỉ dùng thông tin đăng nhập dành cho demo vì kết nối chưa có TLS.

![Kiến trúc triển khai](presentation/deployment.svg)

[Mở sơ đồ trong draw.io](presentation/deployment.drawio) · [Hướng dẫn demo](docs/final/DEMO.md) · [Slide final](presentation/Group-1-Final.pdf)

Nếu chạy từ source, dùng Python 3 có Tk và chạy `.\scripts\run-client.ps1`. Kiểm tra mạng bằng `Test-NetConnection anhdung0401.id.vn -Port 5051`.

### Dự phòng khi dùng LAN



**Máy chủ** cần Docker Desktop ở chế độ Linux. Mở PowerShell tại thư mục gốc của repo và chạy trước khi mọi người đăng nhập.

```powershell
.\scripts\start-lan.ps1
```

PowerShell sẽ hiện IP của máy chủ. Khi database trống, script tạo tài khoản mẫu và lưu mật khẩu ban đầu ở `build/lan/password.txt`. Chạy lại sẽ giữ dữ liệu nhưng ngắt kết nối đang mở. Chỉ dùng tài khoản demo trên LAN tin cậy vì đường truyền TCP chưa có TLS.

**Máy người dùng** chỉ cần EXE. Nếu vừa clone repo và chưa có EXE, cài Python 3 có Tk rồi chạy lệnh dưới đây với IP thực tế của máy chủ. Địa chỉ `127.0.0.1` chỉ dùng được ngay trên máy chủ.

```powershell
.\scripts\run-client.ps1 -ServerHost 192.168.1.13
```

Khi tập với server LAN trên máy mình, chạy `.\scripts\open-demo.ps1 -ServerHost 127.0.0.1`. Dùng các tài khoản khác nhau cho từng cửa sổ. Đăng nhập lần nữa bằng cùng tài khoản sẽ thay phiên trước. Xem [kịch bản demo](docs/final/DEMO.md), [tài liệu ôn vấn đáp](docs/final/ON-THI.md) và [slide bảo vệ](presentation/Group-1-Final.pdf).

Nếu không kết nối được, kiểm tra IP Wi-Fi của máy chủ rồi chạy `Test-NetConnection 192.168.1.13 -Port 5051` trên máy bạn, thay IP ví dụ bằng IP vừa kiểm tra. Nếu `TcpTestSucceeded` là `False`, kiểm tra mạng có chặn các máy kết nối với nhau và quyền truy cập cổng 5051 trên máy chủ.

## Đọc source từ đâu?

Chọn một thao tác trong bảng rồi mở hai file cùng hàng. Client nhận thao tác và hiển thị kết quả. Server kiểm tra quyền, xử lý nghiệp vụ và lưu dữ liệu.

| Thao tác | Client Python/Tkinter | Server C |
| --- | --- | --- |
| Đăng nhập, đổi mật khẩu | [session.py](client/features/session.py) | [auth.c](server/features/accounts/auth.c) |
| Quản lý tài khoản, tra lỗi | [admin.py](client/features/admin.py) | [admin.c](server/features/accounts/admin.c) |
| Soạn và duyệt câu hỏi | [questions.py](client/features/questions.py) | [questions.c](server/features/questions/questions.c) |
| Chọn chủ đề, phân bổ độ khó | [blueprint.py](client/features/blueprint.py) | [blueprint.c](server/features/questions/blueprint.c), [selection.c](server/features/questions/selection.c) |
| Quản lý lớp và thành viên | [classes.py](client/features/classes.py) | [classes.c](server/features/classes/classes.c) |
| Giao bài, bắt đầu một lượt | [homework.py](client/features/homework.py) | [homework.c](server/features/homework/homework.c), [start.c](server/features/homework/start.c) |
| Tạo, tham gia và kết thúc phòng | [rooms.py](client/features/rooms.py) | [rooms.c](server/features/rooms/rooms.c) |
| Tự luyện | [practice.py](client/features/practice.py) | [practice.c](server/features/practice/practice.c) |
| Lưu đáp án, nộp và chấm | [attempts.py](client/features/attempts.py) | [answers.c](server/features/attempts/answers.c), [scoring.c](server/features/attempts/scoring.c) |
| Xem kết quả và biểu đồ | [reports.py](client/features/reports.py) | [results.c](server/features/attempts/results.c) |

## Kiến trúc và luồng chạy

```mermaid
flowchart TB
    subgraph desktop["Mỗi máy người dùng"]
        UI["client/app.py + client/features<br/>Màn hình theo vai trò"]
        CTRL["client/shared/controller.py<br/>Ghép phản hồi với request_id"]
        NET["client/shared/network.py<br/>Luồng gửi, luồng nhận và hàng đợi"]
        UI <--> CTRL
        CTRL <--> NET
    end
    subgraph host["Máy chủ Linux trong Docker"]
        MAIN["server/main.c<br/>Một worker cho mỗi kết nối"]
        ACCESS["Kiểm tra phiên và quyền gọi lệnh"]
        HANDLER["server/features<br/>Kiểm tra dữ liệu, quyền trên tài nguyên và trạng thái"]
        DB[("SQLite · server/app-schema.sql")]
        TIMER["timer_loop → exam_tick"]
        PUSH["event_loop"]
        MAIN --> ACCESS --> HANDLER
        HANDLER <-->|"server/shared/db.c"| DB
        TIMER -->|"Chốt lượt quá hạn"| DB
        DB -->|"Thông báo đã ghi"| PUSH
    end
    NET <-->|"TCP 5051 · JSON Lines"| MAIN
    PUSH -->|"EVENT trên cùng socket"| NET
```

- [client/app.py](client/app.py) khởi tạo cửa sổ và ghép các màn hình. [boundaries.py](client/shared/boundaries.py) quyết định tab nào xuất hiện. [controller.py](client/shared/controller.py) xử lý phản hồi và sự kiện trên luồng Tk.
- [server/main.c](server/main.c) nhận kết nối, ráp từng dòng JSON và gọi handler. [access.c](server/shared/access.c) kiểm tra vai trò. Handler kiểm tra tiếp quyền sở hữu, thành viên lớp, trạng thái và thời hạn.
- `server/shared/` được biên dịch thành `build/libshared.a`. Các nghiệp vụ dùng chung [truy vấn SQLite](server/shared/db.c), [kiểm tra quyền đọc bài](server/shared/assessment.c) và [kiểu lỗi](server/shared/errors.h). [app-schema.sql](server/app-schema.sql) là schema chạy thật.
- `scripts/` chứa các lệnh PowerShell. `deployment/` chứa cấu hình triển khai. `tools/` tạo dữ liệu mẫu và kiểm tra ứng dụng. `tests/` chứa kiểm thử tự động.

### Ví dụ theo dấu một lần đổi đáp án từ A sang B

```mermaid
sequenceDiagram
    actor S as Sinh viên
    participant UI as Tkinter
    participant C as C server
    participant DB as SQLite
    S->>UI: Chọn B
    UI->>C: ANSWER_SET (request_id, attempt_id, question_id, choice)
    C->>C: Kiểm tra phiên, chủ bài, câu hỏi và hạn
    alt Còn quyền ghi
        C->>DB: Cập nhật đáp án theo attempt_id và question_id
        DB-->>C: COMMIT thành công
        C-->>UI: RESPONSE ok=true, cùng request_id
        UI-->>S: Saved nếu B vẫn là lựa chọn mới nhất
    else Đã hết giờ
        C-->>UI: RESPONSE ok=false, ATTEMPT_CLOSED
        UI-->>S: Báo lỗi, giữ đáp án đã được xác nhận
    end
```

Tìm lần lượt `save_answer` trong [attempts.py](client/features/attempts.py), `send` trong [controller.py](client/shared/controller.py), `process` trong [main.c](server/main.c) và `attempt_write` trong [answers.c](server/features/attempts/answers.c).

Mỗi kết nối dùng một luồng byte TCP. Một lần `recv()` có thể nhận nửa message hoặc nhiều message. Hai bên giữ phần chưa đủ và tách message theo byte LF. `request_id` ghép phản hồi với yêu cầu của cửa sổ hiện tại. Khi cần tra lỗi, lấy `trace_id` từ **Show activity** và tìm trong **Admin → Activity log → Request traces**.

Nếu mất kết nối trước phản hồi, đăng nhập lại khi cần và tải bài đã lưu từ **History**. Server có thể đã ghi xong trước khi mạng ngắt. Đồng hồ vẫn chạy.

## Build và kiểm thử

Đọc [AGENTS.md](AGENTS.md) nếu bạn sửa code cùng coding agent. Chạy từ thư mục gốc. Hai lệnh đầu tạo môi trường phát triển và chạy test bằng database tạm. Lệnh cuối mở cửa sổ Tk thật trên Windows và lưu ảnh vào `build/windows-ui/`.

```powershell
docker compose up -d --build dev
docker compose exec -T dev make test
python tools/check_windows_ui.py
```

| Việc cần làm | Lệnh |
| --- | --- |
| Build EXE và ZIP trong `dist/` với PowerShell 7, Python x64 và Tk | `.\scripts\build-client.ps1` |
| Mở bốn cửa sổ để tập trên máy chủ | `.\scripts\open-demo.ps1` |
| Chạy riêng test sinh đề | `docker compose exec -T dev python3 -m unittest discover -s tests -p test_blueprint.py -v` |
| Kiểm tra Python | `ruff check client tests tools` và `ruff format --check client tests tools` |

## Phân công


| Member | Student ID | Main responsibilities |
| --- | --- | --- |
| Trần Anh Dũng | 20226031 | Integration, stream framing, sessions, access, scoring and logging |
| Trần Hữu Đức | 20225963 | Socket I/O and room lifecycle |
| Trần Cao Phong | 20226061 | Accounts, question selection, room discovery and answer changes |
| Lê Diễm Hằng | 20225970 | Desktop GUI, practice, results, history and charts |
