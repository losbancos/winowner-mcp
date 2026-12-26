# WinOwner MCP — bắt đầu

[English](../README.md) | **Tiếng Việt**

## 1. Cài đặt

Mở CMD trên Windows (hoặc tải gói ZIP `v1.3.0` đã kiểm chứng tại [GitHub Releases](https://github.com/losbancos/winowner-mcp/releases)):

```cmd
powershell -NoP -C "irm https://github.com/losbancos/winowner-mcp/raw/v1.3.0/go.ps1|iex"
```

**THÀNH CÔNG**: bộ cài đã tự kiểm tra dịch vụ, xác thực cục bộ và tự mở giao diện 4 bước **WinOwner Setup Center**. **THẤT BẠI**: xem thông báo lỗi. Không tắt phần mềm bảo mật.

Ghi chú: đối chiếu SHA-256 trên GitHub Releases trước khi chạy nếu cài thủ công từ ZIP.

## 2. Kết nối riêng

[Xem hình minh họa và liên kết trong README tiếng Việt](../README.vi.md#kết-nối-chatgpt).

Đọc [hướng dẫn Secure MCP Tunnel của OpenAI](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Chỉ sử dụng tài khoản và workspace được phép kết nối.

```mermaid
flowchart LR
  A["Tunnel ID<br/>Mã định danh"] --> C["Kết nối riêng"]
  B["Runtime API key<br/>Khóa xác thực"] --> C
```

*Hình trên là sơ đồ minh họa, không phải ảnh chụp giao diện.*

Hai giá trị này có mục đích khác nhau; không phải hai API key. Tiện ích hiện có là `Connect-ChatGPT.cmd`. Không chia sẻ khóa hoặc ảnh màn hình chứa khóa.

## 3. Plugin ChatGPT & WinOwner Setup Center

Xem [hướng dẫn thêm custom MCP server của OpenAI](https://developers.openai.com/api/docs/guides/custom-mcp-server). Kiểm tra thông tin plugin và quyền truy cập được yêu cầu. Giữ chế độ chỉ đọc (`read_only`) để nghiệm thu bước đầu.

Authentication None không có nghĩa là bỏ xác thực phía máy; HTTP 401 có thể xuất hiện khi chưa được cấp quyền. Kết nối luôn khởi đầu an toàn ở chế độ chỉ đọc (`Read`, `gateway_caller.token` bị khóa chỉ đọc). Để nâng lên quyền chủ máy (`Scoped` / `Owner`) trên tunnel riêng cá nhân 1 chủ máy, chỉ cần bấm một nút **"Xác nhận cấp quyền chủ máy"** ngay ở Bước 3 trong **WinOwner Setup Center** (`Open-SetupCenter.cmd`, tự động đăng nhập theo người dùng Windows) để cấp token phiên ký riêng hết hạn sau 8 giờ và thu hồi được bất cứ lúc nào (vẫn hỗ trợ OAuth 2.1 + `Grant-OwnerAccess.cmd` cho môi trường nhiều người dùng).

## 4. Quyền plugin (tùy chọn)

`Allow all tools` giảm yêu cầu xác nhận nhưng tăng rủi ro, không cấp quyền owner và không bắt buộc để kết nối. Giữ xác nhận cho thao tác nhạy cảm.

## 5. Trình hướng dẫn 4 bước & Kiểm tra kết nối

Nhấp đúp `Open-SetupCenter.cmd` để đi theo 4 bước trực quan (**Cài đặt -> Kết nối -> Xác nhận quyền -> Sẵn sàng**); các công cụ kỹ thuật (chẩn đoán, nhật ký, cập nhật, khôi phục, gỡ cài đặt) nằm gọn trong **Cài đặt nâng cao**:

| Bước / Kết quả | Ý nghĩa xác minh thực tế |
|---|---|
| `LOCAL_READY` (`LOCAL_INSTALL_PASS` / `CHECK_PASS`) | Dịch vụ và chặn ẩn danh HTTP 401 cục bộ sẵn sàng |
| `TUNNEL_READY` (`TUNNEL_SETUP_PASS`) | Đường truyền sẵn sàng tại máy (chưa tính là đã nối ChatGPT) |
| `CHATGPT_CONNECTED` | ChatGPT gọi thành công công cụ chỉ đọc thật |
| `OWNER_VERIFIED` -> `OWNER_CONTROL_READY` | Chủ máy xác nhận cấp quyền một lần trên máy (Đường truyền riêng hoặc OAuth 2.1) |

```mermaid
flowchart LR
  A["1. Cài đặt<br/>LOCAL_READY"] --> B["2. Kết nối<br/>CHATGPT_CONNECTED"]
  B --> C["3. Xác nhận quyền<br/>OWNER_VERIFIED"]
  C --> D["4. Sẵn sàng<br/>OWNER_CONTROL_READY"]
```

## Xử lý sự cố và ngắt kết nối

Nhấn **Win + R**, mở `%LOCALAPPDATA%\WinOwnerMCP\v1.3.0` rồi dùng `Open-SetupCenter.cmd` để mở giao diện Setup Center (hoặc `Check-WinOwner.cmd` để kiểm tra nhanh).

`Disconnect-ChatGPT.cmd` ngắt tunnel cục bộ; `Uninstall-WinOwner.cmd` dừng và gỡ dịch vụ đã xác minh. Thu hồi quyền bất cứ lúc nào trong Setup Center hoặc `Revoke-OwnerAccess.cmd`. Không tự chuyển Full Control chỉ để sửa lỗi kết nối.

[Tài liệu kỹ thuật](ADVANCED_CHATGPT.vi.md) · [Sửa lỗi](TROUBLESHOOTING.md) · [Bảo mật](../SECURITY.md)
