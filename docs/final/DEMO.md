# Bảo vệ 15/12 · Chạy nhiều máy

## Trước giờ vào lớp

1. Máy Dũng mang repo đầy đủ, mở Docker Desktop chế độ Linux, chạy PowerShell ở online-testing-app. Chạy `.\scripts\start-lan.ps1` trước khi mọi người đăng nhập. Lệnh biên dịch lại và khởi động lại server, giữ dữ liệu trong volume. Khi đã chạy thì không cần gọi lại để xem IP. Dùng `ipconfig` lấy IPv4 Wi-Fi hiện tại.
2. Gửi OnlineTestingClient-Windows-x64.zip cho từng máy. Giải nén và mở EXE. Cùng Wi-Fi hoặc hotspot cá nhân. 127.0.0.1 chỉ dùng ngay trên máy server. Các máy khác nhập IPv4 của Dũng vào Server host, TCP port 5051, bấm Connect / reconnect. Dòng xanh xác nhận kết nối. Không dùng domain cũ.
3. Kiểm tra từ máy khác bằng `Test-NetConnection <IPv4-của-Dũng> -Port 5051`, thay cả dấu ngoặc. Nếu False, kiểm tra cùng subnet, mạng có cô lập client hay không, firewall chỉ cho TCP 5051 trên mạng riêng của nhóm. Không tắt firewall. Thử hotspot nếu mạng trường chặn.
4. Mật khẩu ban đầu nằm riêng trên máy chủ trong build/lan/password.txt. Dùng tài khoản demo, không dùng mật khẩu thật vì TCP chưa có TLS. Không gửi file mật khẩu cùng mã nguồn. Mỗi người đăng nhập một account riêng. Các máy nên mở sẵn và đăng nhập trước khi trình bày.
5. Dũng mở source trong VS Code và terminal `docker compose -p online-testing-lan -f deployment/lan.yml logs -f server`. Ghi lại IP mới nếu đổi mạng. Thử rehearsal dưới đây với hậu tố khác. Tuyệt đối không reset DB trước buổi bảo vệ.

## Demo chính khoảng 6 phút

- **Dũng / admin** mở Topics → Create topic, đặt NET-1512-A. Nếu trùng đổi hậu tố cho cả nhóm. Form thường bấm Send to server. Khi tạo phòng, homework hoặc practice, bấm Next → Preview → Confirm.
- **Phong / teacher** vào Questions → Create question, chọn topic mới, EASY. Nhập “Which POSIX call accepts a TCP connection?”, A socket(), B accept(), C bind(), D listen(), key B. Trạng thái PENDING.
- **Dũng** vào Questions → Pending only → chọn đúng câu → Review selected → APPROVED. Teacher lúc này mới dùng được câu hỏi.
- **Phong** vào Classes → Create class → RESTRICTED, cùng tên. Chọn lớp → Add student lần lượt student1 và student2. Manage members phải thấy cả hai ACTIVE. Rooms → Create room, chọn lớp, PUBLIC, capacity 2, duration 90 giây. Bấm Next →. Thử Balanced với 3 topic có đủ nguồn, 20 câu và 40/40/20 rồi Preview để chỉ ra 8 dễ, 8 vừa, 4 khó. Chưa Confirm. Đổi sang Custom và nhập 1 vào cột Easy của topic mới, các ô khác để 0. Preview → Confirm. Có thể xem lại bằng View blueprint và sửa bằng Edit blueprint trước Start. PUBLIC chỉ giúp thành viên lớp tìm thấy phòng.
- **Đức / student1 và Hằng / student2** trên hai máy khác bấm Rooms → Refresh rooms → chọn phòng → Join selected. Giữ cửa sổ trạng thái. Teacher chỉ bấm Start room sau khi thấy đủ hai người. Nếu cần, Rooms → Open / status → Open my attempt.
- **Đức** chọn A, chờ Saved, đổi B, chờ Saved, Submit attempt → Yes. Chiếu cửa sổ cho thấy đã nộp mà điểm còn ẩn. **Hằng** chọn A rồi chờ hết giờ. Trong lúc chờ, Dũng chỉ log ANSWER_SET và ATTEMPT_SUBMIT, mở exam_tick và finalize. Không bấm End room nếu muốn thấy TIMEOUT.
- **Khi FINISHED**, Student1 được 100% MANUAL, Student2 được 0% TIMEOUT nếu làm đúng kịch bản. Teacher mở Owner results kiểm tra cả hai. Hằng mở History → Review result và Statistics → Refresh statistics. Admin mở Activity log → Refresh activity log.
- **Nếu thầy hỏi thêm**, Student tạo Practice → Next → Custom. Nhập 1 vào mỗi cột Easy, Medium, Hard của Networking, các hàng khác 0. Preview → Confirm. Nộp để xem phản hồi ngay. Teacher có thể chuẩn bị sẵn Homework cho lớp, quota 2, BEST, MANUAL, rồi kiểm tra Class results và Release total scores. Feedback vẫn đợi due.

## Phân công điểm đề xuất để cả nhóm xác nhận

Đây là cách chia để ôn và trình bày theo barem, không xác nhận ai đã viết từng dòng. Chốt lại theo đóng góp thực trước khi đưa lên slide. Không cộng điểm nâng cao chưa được thầy chấp nhận.

| Người | Chức năng và điểm | Tổng |
| --- | --- | --- |
| Trần Anh Dũng 20226031 | Quản lý phiên 2, phân quyền 1, nộp và chấm 2, logging 1, stream framing 1 | 7 |
| Trần Hữu Đức 20225963 | Server socket I/O 2, tạo phòng 2, tham gia 2, bắt đầu 1 | 7 |
| Trần Cao Phong 20226061 | Đăng ký và quản lý tài khoản 2, topic/difficulty 3, danh sách phòng 1, đổi đáp án 1 | 7 |
| Lê Diễm Hằng 20225970 | GUI 3, lưu lịch sử và biểu đồ 2, practice 1, xem kết quả phòng 1 | 7 |

Tổng 28 nếu mục phân loại được 3/3. Cả nhóm cần hiểu luồng chung và cả phần mình thao tác trên máy demo. Thời lượng slide tối đa 15 phút, sau đó demo sản phẩm và Q&A riêng. Đủ mặt cả bốn người. Sau bảo vệ ký bảng điểm, một người nộp source, slide và report qua Teams, nộp thêm report in theo lịch trường.
