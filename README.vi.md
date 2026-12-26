<div align="center">

# WinOwner MCP v1.3.0

**Máy Windows của bạn. AI của bạn. Quyền kiểm soát của bạn.**

Kết nối ChatGPT với máy Windows để lập trình từ xa, làm việc với tệp và Git, chạy lệnh, kiểm thử và điều khiển desktop thông qua MCP được cấp quyền.

[![Bản phát hành](https://img.shields.io/github/v/release/losbancos/winowner-mcp?label=release)](https://github.com/losbancos/winowner-mcp/releases/latest)
[![CI](https://github.com/losbancos/winowner-mcp/actions/workflows/ci-security.yml/badge.svg?branch=main)](https://github.com/losbancos/winowner-mcp/actions/workflows/ci-security.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4)](#yêu-cầu-hệ-thống)
[![39 công cụ](https://img.shields.io/badge/owner%20catalog-39%20tools-2563eb)](docs/CAPABILITIES.md)

[English](README.md) | **Tiếng Việt**

[Bắt đầu nhanh](#bắt-đầu-nhanh) · [Tính năng](#tính-năng-chính) · [39 công cụ](docs/CAPABILITIES.md) · [Bảo mật](#bảo-mật--phân-quyền) · [Xử lý sự cố](#xử-lý-sự-cố)

</div>

## Bắt đầu nhanh

**1. Cài đặt → 2. Kết nối → 3. Cấp quyền → 4. Sẵn sàng**

Trên Windows 10/11 x64, mở **Command Prompt (CMD)** rồi chạy lệnh cài đặt ghim phiên bản:

```cmd
powershell -NoP -C "irm https://github.com/losbancos/winowner-mcp/raw/v1.3.0/go.ps1|iex"
```

Lệnh này tải và thực thi bộ cài của dự án. Nên xem trước `go.ps1`, hoặc tải [ZIP và mã kiểm tra SHA-256](https://github.com/losbancos/winowner-mcp/releases/tag/v1.3.0), giải nén rồi nhấp đúp `Install-WinOwner.cmd`.

Cần tài khoản/workspace ChatGPT đủ điều kiện thêm custom MCP server, quyền OpenAI Platform phù hợp và Internet. Xem [yêu cầu hệ thống](#yêu-cầu-hệ-thống).

| Bước | Thao tác |
|---|---|
| **1 · Cài đặt** | Setup Center tự mở sau khi cài. Kiểm tra máy đã sẵn sàng (`LOCAL_READY`). |
| **2 · Kết nối** | Tạo Runtime API key và Tunnel ID riêng, nhập vào Setup Center, thêm tunnel vào ChatGPT. Gọi thử một tool chỉ đọc (`CHATGPT_CONNECTED`). |
| **3 · Cấp quyền** | Giữ Chỉ xem, chọn thư mục Scoped hoặc xác nhận quyền Owner tại máy. Kiểm tra phạm vi và thời hạn quyền. |
| **4 · Sẵn sàng** | Bấm Refresh trong Plugin settings rồi kiểm tra công cụ và mức quyền thực tế. Quản lý/thu hồi quyền trong Setup Center. |

Thư mục cài mặc định: `%LOCALAPPDATA%\WinOwnerMCP\v1.3.0`. Mở lại trình hướng dẫn Việt/Anh bằng `Open-SetupCenter.cmd` hoặc `Check-WinOwner.cmd -OpenSetupCenter`.

### Kết nối ChatGPT

<details>
<summary><b>Mở hướng dẫn kết nối bằng hình ảnh (4 bước)</b></summary>

Sử dụng đúng OpenAI organization và ChatGPT workspace được cấp phép. Bốn hình hướng dẫn giao diện dưới đây dùng định danh minh họa (`tunnel_1234...`), không chứa thông tin đăng nhập thật.

#### Bước 1 · Tạo Runtime API key

[Trang OpenAI API keys](https://platform.openai.com/settings/organization/api-keys) · [Hướng dẫn Secure MCP Tunnels chính thức](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

![Bước 1 — Tạo runtime API key: đặt tên key, kiểm tra kỹ quyền và chỉ dùng cho tunnel client trên máy](docs/assets/guide-01-vi.png)

1. **Đặt tên key:** nhập tên dễ nhận biết như `WinOwner MCP Runtime`.
2. **Quyền API:** ảnh đang chọn `All` **để minh họa giao diện, không phải quyền bắt buộc**. Khi tạo khóa runtime thực tế, nên chọn `Restricted` với quyền **Tunnels Read + Use** nếu tài khoản hỗ trợ; quyền tạo hoặc sửa tunnel (**Tunnels Read + Manage**) dành riêng cho người quản trị được phép. `All` cấp quyền API rộng hơn nhu cầu của tunnel client. Xem [phân quyền chính thức của OpenAI](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
3. **Tạo key:** bấm **Create secret key** và giữ khóa riêng tư (chỉ dùng cho `tunnel-client` trên máy; tuyệt đối không dán khóa vào khung chat, Git hoặc ảnh chụp màn hình).
   - *Dùng gói ChatGPT Business?* Chọn organization Platform được phép và đúng ChatGPT workspace; kiểm tra quyền tương ứng.

#### Bước 2 · Tạo Tunnel riêng

[Trang OpenAI Tunnels](https://platform.openai.com/settings/organization/tunnels) · [Tài liệu tunnel-client chính thức](https://github.com/openai/tunnel-client/blob/master/docs/end-user-guide.md)

![Bước 2 — Tạo tunnel: đặt tên winowner-mcp, chọn tổ chức/workspace được phép và sao chép Tunnel ID](docs/assets/guide-02-vi.png)

1. **Đặt tên tunnel:** nhập tên như `winowner-mcp` và mô tả ngắn như `WinOwner MCP`.
2. **Chọn tổ chức và workspace:** chọn OpenAI organization được phép và đúng **ChatGPT workspace** cần dùng (bao gồm **Workspace Business** nếu bạn dùng gói Business; tài khoản cá nhân giữ nguyên mặc định).
3. **Tạo tunnel:** bấm **Create**, sau đó sao chép `Tunnel ID` (`tunnel_...`).

Tiếp theo, dán `Tunnel ID` và Runtime API key vào **WinOwner Setup Center** (`Open-SetupCenter.cmd`, tự mở sẵn sau khi cài đặt) rồi bấm **Kết nối và tiếp tục** (nếu muốn chạy qua dòng lệnh có thể dùng `Connect-ChatGPT.cmd` trong `%LOCALAPPDATA%\WinOwnerMCP\v1.3.0`).

#### Bước 3 · Tạo Plugin trong ChatGPT

[Trang plugin ChatGPT](https://chatgpt.com/plugins) · [Hướng dẫn Secure MCP Tunnels chính thức](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [Giải thích Authentication None](docs/AUTH_NONE.vi.md)

![Bước 3 — Tạo plugin trong ChatGPT: mở Add custom MCP server, chọn Tunnel, dán Tunnel ID bước 2 và đọc kỹ cảnh báo](docs/assets/guide-03-vi.png)

1. **Mở hộp thoại thêm MCP:** vào mục Plugins trên ChatGPT, bấm **Add > Add custom MCP server**.
2. **Nhập tên plugin:** điền `winowner-mcp` và mô tả ngắn nếu cần (ví dụ `remote desktop`).
3. **Chọn Tunnel và dán ID:** chuyển **Connection** sang **Tunnel** rồi dán `Tunnel ID` đã tạo ở Bước 2.
4. **Chọn Authentication và tạo plugin:** chọn **No authentication** cho **tunnel riêng cá nhân 1 chủ máy**. Kết nối luôn khởi đầu ở chế độ an toàn **`read_only` (`Read`)** (`gateway_caller.token` chỉ có quyền đọc). Để mở khóa quyền `Scoped` hoặc `Owner`, chỉ cần xác nhận một lần ngay trong **WinOwner Setup Center (Bước 3)** để cấp phiên token ký riêng hết hạn sau 8 giờ và thu hồi được bất cứ lúc nào (vẫn hỗ trợ OAuth 2.1 khi dùng nhiều client). Đọc cảnh báo rủi ro, đánh dấu xác nhận và bấm **Create as a plugin**.
   - *Mẹo nhỏ:* Plugin tự thêm sẽ không hiện trên trang danh mục chung — hãy mở **Đoạn chat mới** rồi gõ `@<tên plugin>` để gọi ngay, hoặc bấm **Manage** (`chatgpt.com/settings/plugins-settings`). Sau khi duyệt quyền chủ máy ở Bước 3, bấm **Refresh** trong phần cài đặt plugin (hoặc tạo chat mới) để ChatGPT nạp đủ 39 công cụ.

#### Bước 4 · Quyền Plugin (tùy chọn)

[Tài liệu quản lý quyền ứng dụng trong ChatGPT](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt)

![Bước 4 — Quyền plugin (tùy chọn): chỉnh thông báo xác nhận của ChatGPT và lưu ý rủi ro khi chọn Allow all tools](docs/assets/guide-04-vi.png)

Bước này là **tùy chọn và không bắt buộc để kết nối**.

1. **Mở phần cài đặt plugin:** vào `Plugin settings > winowner-mcp`.
2. **Mở Permissions:** chọn chế độ khi nào ChatGPT cần hỏi xác nhận trước khi gọi tool (`Always ask`, `Allow read-only tools`, `Allow low-risk tools`, hoặc `Allow all tools`).
3. **Giảm hỏi lặp hoặc giữ xác nhận theo nhu cầu:** ảnh minh họa cách chọn `Allow all tools` để giảm hộp thoại hỏi xác nhận trên ChatGPT sau khi bạn đã cấp quyền ở WinOwner (lưu ý rủi ro `Elevated risk`).

**Phê duyệt của ChatGPT và quyền của backend là hai lớp độc lập:** thiết lập trên ChatGPT chỉ kiểm soát hộp thoại hỏi trên giao diện chat. Backend WinOwner và Windows tự kiểm tra độc lập token phiên đã được chủ máy phê duyệt (hoặc OAuth grant), TTL, danh sách thu hồi, Dừng khẩn cấp và chính sách workspace trên từng request. Chọn `Allow all tools` không thể vượt qua kiểm tra phía backend.

</details>

### Kiểm tra kết nối

| Trạng thái | Bằng chứng |
|---|---|
| `LOCAL_READY` | Dịch vụ local và kiểm tra HTTP 401 đối với truy cập ẩn danh |
| `TUNNEL_READY` | Tunnel sẵn sàng; chưa chứng minh ChatGPT gọi được |
| `CHATGPT_CONNECTED` | ChatGPT gọi thành công tool chỉ đọc thực tế |
| `OWNER_VERIFIED` / `OWNER_CONTROL_READY` | Đã duyệt tại máy hoặc ghép nối OAuth; cần xác minh phạm vi và grant đang hiệu lực |

Sau nâng cấp, nếu vẫn thấy danh mục cũ 34 công cụ, bấm **Refresh** trong phần cài đặt plugin hoặc mở chat mới. Nếu server vẫn báo danh mục cũ, cần kiểm tra runtime, không mặc định chỉ lỗi cache. Xem [cài đặt](docs/INSTALLATION.md) và [xử lý sự cố](docs/TROUBLESHOOTING.md).

## Tổng quan

WinOwner là MCP gateway mã nguồn mở độc lập. Code, lệnh và tác vụ desktop chạy trên PC Windows của bạn, không phải trên máy ảo cloud thay thế. Dữ liệu yêu cầu và kết quả tool được gửi tới ChatGPT; tránh chia sẻ nội dung nhạy cảm. Dịch vụ local chỉ bind loopback; tunnel riêng kết nối client được phép.

## Tính năng chính

**Mới trong v1.3.0 — remote coding gọn nhẹ**

| Tính năng | Công dụng |
|---|---|
| Process nền | Khởi chạy, liệt kê, đọc log, dừng build/test/dev server; giới hạn log và thời hạn chạy. |
| Tìm code | Tìm symbol và văn bản bằng ripgrep đã ghim và kiểm tra hash; fallback offline giới hạn, có thông báo rõ. |
| Checkpoint đa tệp | Theo dõi thao tác tệp được hỗ trợ, xem trước xung đột khi khôi phục. Vẫn dùng Git/backup, không coi checkpoint là bản sao lưu duy nhất. |
| Đọc gọn & con trỏ log | Đọc theo dòng, trả kết quả file gọn và phân trang log tác vụ. |

Giữ nguyên các tính năng chỉnh sửa theo phạm vi, Git, chạy lệnh/test, quan sát và thao tác desktop được cấp phép, chẩn đoán, cập nhật và gỡ cài. [Lịch sử thay đổi](CHANGELOG.md) · [Release notes](https://github.com/losbancos/winowner-mcp/releases/tag/v1.3.0).

## Ví dụ sử dụng

Bắt đầu với thư mục dự án thử nghiệm hoặc đã được phê duyệt. Đây là câu lệnh minh họa, không phải cam kết mọi thao tác đã được cấp quyền:

- **Chỉ đọc:** "Liệt kê workspace đã cấp phép và tóm tắt Git status, không sửa file."
- **Tìm code:** "Tìm các vị trí sử dụng hàm này trong dự án, hiển thị dòng liên quan."
- **Build/test:** "Sau khi được duyệt, chạy test dự án và báo tiến độ, mã thoát."
- **Khôi phục:** "Tạo checkpoint cho các file này, sửa theo yêu cầu rồi xem kế hoạch khôi phục dry-run nếu cần."

Với tiến trình dài, đặt thời hạn chạy, kiểm tra trạng thái cuối và xác minh đã dừng khi cần. Với thay đổi mã nguồn, kiểm tra Git diff và kết quả test.

## Danh mục chức năng — 39 công cụ

Danh mục cloud Owner có **tối đa 39 công cụ**: 14 cơ bản + 25 công cụ bổ sung. Nhìn thấy tool không đồng nghĩa đã được cấp quyền; quyền hiệu lực phụ thuộc danh tính, workspace và grant. Danh mục local/legacy khác danh mục cloud.

| Tool mới | Công dụng |
|---|---|
| `agent_process_start` | Khởi chạy process được quản lý |
| `agent_process_poll` | Liệt kê hoặc đọc log theo offset |
| `agent_process_control` | Gửi input được cấp quyền hoặc dừng process |
| `agent_code_search` | Tìm code có giới hạn |
| `agent_checkpoint` | Tạo, liệt kê, đóng hoặc khôi phục checkpoint được hỗ trợ |

[Xem đủ 39 công cụ và ranh giới quyền](docs/CAPABILITIES.md). Nghiệm thu thao tác nhạy cảm trong thư mục thử nghiệm trước khi dùng dữ liệu thật.

## Kiến trúc

```mermaid
flowchart LR
  C["ChatGPT"] --> T["MCP tunnel riêng"]
  T --> G["MCP gateway local trên Windows"]
  G --> P["Danh tính + policy + grant"]
  P --> F["Workspace / Git"]
  P --> J["Lệnh / Process nền"]
  P --> D["Desktop"]
```

Gateway chỉ bind loopback (`127.0.0.1:8768` mặc định); dùng `tunnel-client` chính thức của OpenAI để kết nối đi ra. Không tự nâng quyền Windows.

## Yêu cầu hệ thống

- Windows 10 hoặc 11 x64; Windows PowerShell 5.1.
- Python 3.12 (bộ cài có thể dùng winget nếu hỗ trợ).
- Tài khoản/workspace ChatGPT đủ điều kiện, quyền OpenAI Platform phù hợp để tạo key runtime và tunnel.
- Phiên Windows đang hoạt động; thao tác desktop cần màn hình mở khóa. PC và mạng phải duy trì kết nối.

## Bảo mật & Phân quyền

Mặc định `read_only`. **Chỉ xem / Scoped / Owner** là các mức quyền tại máy, không phải tùy chọn hỏi xác nhận của ChatGPT. Thiết lập phê duyệt ChatGPT không cấp thêm quyền backend. Chỉ cấp quyền cần thiết, nên giữ xác nhận cho thao tác nhạy cảm.

- Tunnel riêng cho mô hình một chủ máy tin cậy; OAuth 2.1 kèm ghép nối cho nhiều client. Không đưa API key, token hay Tunnel ID thật lên chat, ảnh hoặc issue.
- Cấp quyền tại máy, grant thu hồi được, ACL Windows và Emergency Stop là các lớp độc lập. Chạy lệnh là thực thi được tin cậy, không phải sandbox hệ điều hành.
- Danh mục tool, CI xanh và kiểm tra local không chứng nhận mọi thao tác hoặc an toàn tuyệt đối. Thử thu hồi quyền, dừng process và khôi phục trong môi trường cách ly trước khi dùng production.

**Quản lý tại máy:** `Open-SetupCenter.cmd`, `Grant-OwnerAccess.cmd`, `Show-OwnerKey.cmd`, `Revoke-OwnerAccess.cmd`, `Disconnect-ChatGPT.cmd`, `Uninstall-WinOwner.cmd`. [Chính sách bảo mật](SECURITY.md) · [Quản trị nâng cao](docs/ADVANCED_CHATGPT.vi.md) · [Authentication None](docs/AUTH_NONE.vi.md).

## Xử lý sự cố

| Triệu chứng | Kiểm tra đầu tiên |
|---|---|
| Cài đặt/local health lỗi | `Check-WinOwner.cmd`, Python, port; xem `WinOwner-SETUP-RESULT.txt` |
| HTTP 401 / tool bị từ chối | Danh tính tunnel, phạm vi workspace, grant; không tắt xác thực backend |
| Thiếu tool sau nâng cấp | Kiểm tra phiên bản/health local rồi Refresh plugin, mở chat mới nếu cần |
| Tunnel mất kết nối / 429 | Kiểm tra tác vụ tunnel và mạng |
| Cần dừng quyền truy cập | Emergency Stop và thu hồi grant tại máy; xác minh process đã dừng |

[Hướng dẫn xử lý sự cố](docs/TROUBLESHOOTING.md) · [Cài/gỡ cài](docs/INSTALLATION.md) · [Báo lỗi](https://github.com/losbancos/winowner-mcp/issues/new/choose)

## Giấy phép

[MIT](LICENSE) · [Đóng góp](CONTRIBUTING.md) · [Bản phát hành](https://github.com/losbancos/winowner-mcp/releases) · [CI](https://github.com/losbancos/winowner-mcp/actions).

Dự án độc lập, không trực thuộc OpenAI hoặc Microsoft.
