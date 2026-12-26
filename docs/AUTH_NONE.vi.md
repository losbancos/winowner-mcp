# Authentication None trong ChatGPT: chỉ đọc đơn giản, tách biệt hoàn toàn với quyền Chủ máy

Khi bạn thêm WinOwner MCP vào ChatGPT bằng tunnel riêng, mục **Authentication** có thể chọn **None** cho nhu cầu **chỉ đọc (`Read`)** khi kết nối tunnel riêng đã được xác thực với WinOwner.

**Ranh giới nền tảng (Platform Truth):**
- Chọn **Authentication: None** (hoặc `Authentication None`) tại màn hình ChatGPT chỉ bỏ đăng nhập OAuth ở màn hình tạo plugin. Nó KHÔNG vô hiệu hóa chứng thực HTTP `401` phía máy, KHÔNG tự cấp quyền `Scoped` hay `Owner`, và `gateway_caller.token` mặc định luôn bị khóa cứng ở chế độ chỉ đọc (`read_only` / `Read`) — kể cả khi chọn `Allow all tools` trong giao diện ChatGPT.
- Trên **tunnel riêng cá nhân 1 chủ máy**, sau khi xác minh đọc thật, chủ máy có thể bấm xác nhận một lần ở Bước 3 trong **WinOwner Setup Center** để sinh riêng một token phiên ký số cho quyền owner (duy trì cho tới khi chủ máy thu hồi, kèm capability grant tự gia hạn 900 giây, thu hồi tức thì và fail-closed khi bật Dừng khẩn cấp). Với môi trường nhiều người dùng dùng chung tunnel, bắt buộc dùng **OAuth 2.1**.

## Hành trình 4 bước chuẩn trên v1.3.3

1. **Cài đặt (`LOCAL_READY`):** Cài WinOwner bằng một dòng CMD; bộ cài tự kiểm tra cục bộ và tự mở **WinOwner Setup Center** (`http://127.0.0.1:8767/setup`).
2. **Kết nối (`CHATGPT_CONNECTED`):** Dán `Tunnel ID` và `API Key` vào Bước 2 trong Setup Center (hoặc `Connect-ChatGPT.cmd`), thêm plugin trong **ChatGPT → Plugins → Add → Add custom MCP server → Connection: Tunnel → No authentication**, rồi gửi thử một câu lệnh chỉ đọc thật (ví dụ `agent_workspace_list`). WinOwner chỉ chuyển sang `CHATGPT_CONNECTED` sau khi nhận lệnh gọi tool đọc thật thành công.
3. **Xác nhận một lần (`OWNER_VERIFIED`):** Nếu chỉ cần đọc, bạn có thể dừng ở chế độ Chỉ xem. Để mở quyền `Scoped` hoặc `Owner` trên tunnel riêng cá nhân, bấm **"Xác nhận cấp quyền chủ máy"** ngay tại Bước 3 (hoặc dùng luồng ghép nối OAuth 2.1 + mã thử thách `XXXX-XXXX` cho môi trường nhiều người dùng).
4. **Sử dụng đầy đủ tính năng (`OWNER_CONTROL_READY`):** Danh mục Owner có tối đa 39 công cụ (14 cơ bản + 25 bổ sung) tùy quyền và capability grant còn hiệu lực. Bấm **Refresh** trong Plugin settings nếu còn thấy danh mục cũ; luôn kiểm tra quyền thực tế. Có thể thu hồi quyền hoặc bật **Dừng khẩn cấp** tại máy.

## Nếu báo 401

Bộ cài WinOwner v1.3.3 mặc định chặn mọi request không có credential bằng HTTP 401. Chọn Authentication None một mình không tự tạo credential phía máy; lỗi 401 chứng tỏ tunnel đang ở chế độ OAuth, chưa cấu hình đúng khóa xác thực nội bộ, hoặc token đã bị thu hồi. Hãy kiểm tra trong WinOwner Setup Center hoặc chạy `Connect-ChatGPT.cmd` để cấu hình lại an toàn. Không bao giờ tắt xác thực backend.

Tài liệu: https://developers.openai.com/api/docs/guides/secure-mcp-tunnels