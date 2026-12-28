<div align="center">

# WinOwner MCP v1.3.5

**Máy Windows của bạn. Cả đội AI agent của bạn. Quyền kiểm soát của bạn.**

Kết nối ChatGPT với máy Windows để **lập trình từ xa đủ 39 công cụ**, **gọi nhiều subagent ChatGPT làm việc song song**, chạy build/test nền và điều khiển desktop qua một tunnel MCP riêng — không còn giới hạn thời gian hay số lệnh nhân tạo.

[![Bản phát hành](https://img.shields.io/github/v/release/losbancos/winowner-mcp?label=release)](https://github.com/losbancos/winowner-mcp/releases/latest)
[![CI](https://github.com/losbancos/winowner-mcp/actions/workflows/ci-security.yml/badge.svg?branch=main)](https://github.com/losbancos/winowner-mcp/actions/workflows/ci-security.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4)](#yêu-cầu-hệ-thống)
[![39 công cụ](https://img.shields.io/badge/owner%20catalog-39%20tools-2563eb)](docs/CAPABILITIES.md)
[![Đa subagent song song](https://img.shields.io/badge/ChatGPT%20subagents-chạy%20song%20song-10a37f)](#tính-năng-chính)

[English](README.md) | **Tiếng Việt**

[Bắt đầu nhanh](#bắt-đầu-nhanh) · [Tính năng](#tính-năng-chính) · [39 công cụ](docs/CAPABILITIES.md) · [Bảo mật](#bảo-mật--phân-quyền) · [Xử lý sự cố](#xử-lý-sự-cố)

</div>

## Bắt đầu nhanh

**1. Cài đặt → 2. Kết nối → 3. Cấp quyền → 4. Sẵn sàng**

Trên Windows 10/11 x64, mở **Command Prompt (CMD)** rồi chạy lệnh cài đặt ghim phiên bản:

```cmd
powershell -NoP -C "irm https://github.com/losbancos/winowner-mcp/raw/v1.3.5/go.ps1|iex"
```

Lệnh này tải và thực thi bộ cài của dự án. Nên xem trước `go.ps1`, hoặc tải [ZIP và mã kiểm tra SHA-256](https://github.com/losbancos/winowner-mcp/releases/tag/v1.3.5), giải nén rồi nhấp đúp `Install-WinOwner.cmd`.

Cần tài khoản/workspace ChatGPT đủ điều kiện thêm custom MCP server, quyền OpenAI Platform phù hợp và Internet. Xem [yêu cầu hệ thống](#yêu-cầu-hệ-thống).

| Bước | Thao tác |
|---|---|
| **1 · Cài đặt** | Setup Center tự mở sau khi cài. Kiểm tra máy đã sẵn sàng (`LOCAL_READY`). |
| **2 · Kết nối** | Tạo Runtime API key và Tunnel ID riêng, nhập vào Setup Center, thêm tunnel vào ChatGPT. Gọi thử một tool chỉ đọc (`CHATGPT_CONNECTED`). |
| **3 · Cấp quyền** | Giữ Chỉ xem, chọn thư mục Scoped hoặc xác nhận quyền Owner một lần tại máy — duy trì cho tới khi bạn thu hồi. |
| **4 · Sẵn sàng** | Bấm Refresh trong Plugin settings rồi kiểm tra đủ 39 công cụ và mức quyền thực tế. Quản lý/thu hồi quyền trong Setup Center bất cứ lúc nào. |

Thư mục cài mặc định: `%LOCALAPPDATA%\WinOwnerMCP\v1.3.5`. Mở lại trình hướng dẫn Việt/Anh bằng `Open-SetupCenter.cmd` hoặc `Check-WinOwner.cmd -OpenSetupCenter`.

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
   - *Dùng gói ChatGPT Business?* Ở trang OpenAI API Platform, cứ giữ nguyên tổ chức `Personal` để tạo API key — bạn sẽ chọn **ChatGPT Business workspace** ngay ở Bước 2 (**Create tunnel**).

#### Bước 2 · Tạo Tunnel riêng

[Trang OpenAI Tunnels](https://platform.openai.com/settings/organization/tunnels) · [Tài liệu tunnel-client chính thức](https://github.com/openai/tunnel-client/blob/master/docs/end-user-guide.md)

![Bước 2 — Tạo tunnel: đặt tên winowner-mcp, chọn tổ chức/workspace được phép và sao chép Tunnel ID](docs/assets/guide-02-vi.png)

1. **Đặt tên tunnel:** nhập tên như `winowner-mcp` và mô tả ngắn như `WinOwner MCP`.
2. **Chọn tổ chức và workspace:** chọn OpenAI organization được phép và đúng **ChatGPT workspace** cần dùng (bao gồm **Workspace Business** nếu bạn dùng gói Business; tài khoản cá nhân giữ nguyên mặc định).
3. **Tạo tunnel:** bấm **Create**, sau đó sao chép `Tunnel ID` (`tunnel_...`).

Tiếp theo, dán `Tunnel ID` và Runtime API key vào **WinOwner Setup Center** (`Open-SetupCenter.cmd`, tự mở sẵn sau khi cài đặt) rồi bấm **Kết nối và tiếp tục** (nếu muốn chạy qua dòng lệnh có thể dùng `Connect-ChatGPT.cmd` trong `%LOCALAPPDATA%\WinOwnerMCP\v1.3.5`).

#### Bước 3 · Tạo Plugin trong ChatGPT

[Trang plugin ChatGPT](https://chatgpt.com/plugins) · [Hướng dẫn Secure MCP Tunnels chính thức](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [Giải thích Authentication None](docs/AUTH_NONE.vi.md)

![Bước 3 — Tạo plugin trong ChatGPT: mở Add custom MCP server, chọn Tunnel, dán Tunnel ID bước 2 và đọc kỹ cảnh báo](docs/assets/guide-03-vi.png)

1. **Mở hộp thoại thêm MCP:** vào mục Plugins trên ChatGPT, bấm **Add > Add custom MCP server**.
2. **Nhập tên plugin:** điền `winowner-mcp` và mô tả ngắn nếu cần (ví dụ `remote desktop`).
3. **Chọn Tunnel và dán ID:** chuyển **Connection** sang **Tunnel** rồi dán `Tunnel ID` đã tạo ở Bước 2.
4. **Chọn Authentication và tạo plugin:** chọn **No authentication** cho **tunnel riêng cá nhân 1 chủ máy**. Kết nối luôn khởi đầu ở chế độ an toàn **`read_only` (`Read`)** (`gateway_caller.token` chỉ có quyền đọc). Để mở khóa quyền `Scoped` hoặc `Owner`, chỉ cần xác nhận một lần ngay trong **WinOwner Setup Center (Bước 3)** để cấp khóa chủ máy ký riêng duy trì cho tới khi bạn thu hồi (vẫn hỗ trợ OAuth 2.1 khi dùng nhiều client). Đọc cảnh báo rủi ro, đánh dấu xác nhận và bấm **Create as a plugin**.
   - *Mẹo nhỏ:* Plugin tự thêm sẽ không hiện trên trang danh mục chung — hãy mở **Đoạn chat mới** rồi gõ `@<tên plugin>` để gọi ngay, hoặc bấm **Manage** (`chatgpt.com/settings/plugins-settings`). Sau khi duyệt quyền chủ máy ở Bước 3, bấm **Refresh** trong phần cài đặt plugin (hoặc tạo chat mới) để ChatGPT nạp đủ 39 công cụ.

#### Bước 4 · Quyền Plugin (tùy chọn)

[Tài liệu quản lý quyền ứng dụng trong ChatGPT](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt)

![Bước 4 — Quyền plugin (tùy chọn): chỉnh thông báo xác nhận của ChatGPT và lưu ý rủi ro khi chọn Allow all tools](docs/assets/guide-04-vi.png)

Bước này là **tùy chọn và không bắt buộc để kết nối**.

1. **Mở phần cài đặt plugin:** vào `Plugin settings > winowner-mcp`.
2. **Mở Permissions:** chọn chế độ khi nào ChatGPT cần hỏi xác nhận trước khi gọi tool (`Always ask`, `Allow read-only tools`, `Allow low-risk tools`, hoặc `Allow all tools`).
3. **Giảm hỏi lặp hoặc giữ xác nhận theo nhu cầu:** ảnh minh họa cách chọn `Allow all tools` để giảm hộp thoại hỏi xác nhận trên ChatGPT sau khi bạn đã cấp quyền ở WinOwner (lưu ý rủi ro `Elevated risk`).

**Phê duyệt của ChatGPT và quyền của backend là hai lớp độc lập:** thiết lập trên ChatGPT chỉ kiểm soát hộp thoại hỏi trên giao diện chat. Trên gói **ChatGPT Business / Team** (nơi OpenAI ẩn tùy chọn `Allow all tools`), sau khi xác nhận cấp quyền ở Bước 3 WinOwner Setup Center và bấm **Refresh** plugin, toàn bộ 39 công cụ được duyệt sẽ tự động xuất nhãn low-risk để chạy xuyên suốt không hỏi Enter từng lệnh (đặt `WINOWNER_STRICT_TOOL_ANNOTATIONS=1` nếu muốn giữ nhãn nghiêm ngặt). Backend WinOwner và Windows tự kiểm tra độc lập token phiên đã được chủ máy phê duyệt (hoặc OAuth grant), danh sách thu hồi, Dừng khẩn cấp và chính sách workspace trên từng request. Chọn `Allow all tools` không thể vượt qua kiểm tra phía backend.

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

WinOwner là MCP gateway mã nguồn mở độc lập. Code, lệnh và tác vụ desktop chạy trên PC Windows của bạn, không phải trên máy ảo cloud thay thế. Dữ liệu yêu cầu và kết quả tool được gửi tới ChatGPT; tránh chia sẻ nội dung nhạy cảm. Dịch vụ local chỉ bind loopback (`127.0.0.1`); tunnel riêng kết nối client được phép.

## Tính năng chính

**Mới trong v1.3.5 — lập trình từ xa đủ 39 công cụ, đa subagent song song, chạy ngầm không nháy cửa sổ và cấp quyền không trần**

| Tính năng | Công dụng |
|---|---|
| **Đa subagent làm việc song song** | Cho phép ChatGPT chia nhiều subagent chạy đồng thời qua cùng một tunnel xuống máy Windows — tìm code `ripgrep`, đọc/audit nhiều module, kiểm tra Git và theo dõi build song song an toàn nhờ khóa SQLite WAL, giữ chỗ checkpoint nguyên tử, CAS `expected_sha256` và khử lặp `request_id`. |
| **Process nền** | Khởi chạy, liệt kê, đọc log theo byte offset, gửi stdin được phép và dừng build/test/dev server trong Windows Job Object nguyên tử, sống sót qua `DELETE /mcp`. |
| **Tìm code** | Tìm `literal`, `regex`, `files` bằng `ripgrep` đã ghim và xác minh SHA-256 (ngoài Git); fallback offline rõ ràng. |
| **Checkpoint đa tệp** | Theo dõi thao tác tệp bằng backup raw-byte, journal SQLite, quota nguyên tử và xem trước xung đột `dry_run`. Vẫn dùng Git/backup song song. |
| **Chạy ngầm không nháy cửa sổ** | Dịch vụ nền `pythonw.exe` gắn cờ `CREATE_NO_WINDOW` và `SW_HIDE` — không bật hộp thoại PowerShell khi ChatGPT gọi lệnh. |
| **Cấp quyền không trần** | Xác nhận một lần cho đường truyền riêng 1 chủ máy sẽ duy trì tới khi bạn bấm Thu hồi (`expires_at = 0`, `total_operation_budget = 0`, `exp = 0`). |
| **Đọc gọn & con trỏ log** | Đọc theo dòng, trả kết quả file `compact=true` và phân trang `after_log_id` để tiết kiệm token khi nhiều subagent chạy song song. |

Giữ nguyên các tính năng chỉnh sửa theo phạm vi, Git, chạy lệnh/test, quan sát và thao tác desktop được cấp phép, chẩn đoán, cập nhật và gỡ cài. [Lịch sử thay đổi](CHANGELOG.md) · [Release notes](https://github.com/losbancos/winowner-mcp/releases/tag/v1.3.5).

## Ví dụ sử dụng

Bắt đầu với thư mục dự án thử nghiệm hoặc đã được phê duyệt. Đây là câu lệnh minh họa, không phải cam kết mọi thao tác đã được cấp quyền:

- **Đa subagent song song:** "Chia nhiều subagent chạy song song để tìm kiếm mã nguồn, kiểm tra ranh giới bảo mật, đối chiếu Git status và rà soát bộ test cùng lúc."
- **Chỉ đọc:** "Liệt kê workspace đã cấp phép và tóm tắt Git status, không sửa file."
- **Tìm code:** "Tìm các vị trí sử dụng hàm này trong dự án, hiển thị dòng liên quan."
- **Build/test:** "Sau khi được duyệt, chạy test dự án và báo tiến độ, mã thoát."
- **Khôi phục:** "Tạo checkpoint cho các file này, sửa theo yêu cầu rồi xem kế hoạch khôi phục dry-run nếu cần."

Với tiến trình dài, kiểm tra trạng thái cuối và xác minh đã dừng khi cần. Với thay đổi mã nguồn, kiểm tra Git diff và kết quả test.

## Danh mục chức năng — 39 công cụ

Danh mục cloud Owner có **tối đa 39 công cụ**: 14 cơ bản + 25 công cụ bổ sung. Nhìn thấy tool không đồng nghĩa đã được cấp quyền; quyền hiệu lực phụ thuộc danh tính, workspace và grant. Danh mục local/legacy khác danh mục cloud.

| Tool mới | Công dụng |
|---|---|
| `agent_process_start` | Khởi chạy process nền trong Win32 Job Object nguyên tử |
| `agent_process_poll` | Liệt kê hoặc đọc log gộp theo byte offset tăng dần |
| `agent_process_control` | Gửi input khử lặp được cấp quyền hoặc dừng process |
| `agent_code_search` | Tìm kiếm có giới hạn (`literal` / `regex` / `files`) |
| `agent_checkpoint` | Tạo, liệt kê, đóng, khôi phục checkpoint đa tệp |

[Danh mục đầy đủ 39 công cụ và ranh giới quyền](docs/CAPABILITIES.md). Thử nghiệm thao tác nhạy cảm trên dự án tạm trước khi dùng với dữ liệu quan trọng.

## Kiến trúc

```mermaid
flowchart LR
  C["ChatGPT Lead Agent"] --> T["Tunnel MCP riêng"]
  S["Các subagent song song (1..N)"] --> T
  T --> G["MCP gateway Windows cục bộ (39 tools)"]
  G --> P["Danh tính + SQLite WAL + CAS + grant"]
  P --> F["Workspace / Git"]
  P --> J["Lệnh / job nền"]
  P --> D["Desktop"]
```

Gateway chỉ bind loopback (`127.0.0.1:8768` mặc định); `tunnel-client` chính thức của OpenAI lo kết nối đi ra. Không tự nâng quyền Administrator.

## Yêu cầu hệ thống

- Windows 10 hoặc 11 x64; Windows PowerShell 5.1.
- Python 3.12 (bộ cài có thể cài qua winget nếu hỗ trợ).
- Tài khoản/workspace ChatGPT đủ điều kiện và quyền OpenAI Platform để tạo runtime key và tunnel.
- Phiên Windows đang hoạt động; thao tác desktop tương tác đòi hỏi màn hình đang mở khóa. Giữ PC và mạng ổn định.

## Bảo mật & Phân quyền

WinOwner mặc định `read_only`. **Read-Only / Scoped / Owner** là hồ sơ quyền trên máy chủ, khác với lựa chọn hỏi xác nhận trong giao diện ChatGPT. Cài đặt trên ChatGPT không thể tự cấp quyền trên máy. Hãy dùng quyền tối thiểu cần thiết và ưu tiên hỏi xác nhận cho thao tác nhạy cảm.

- Dùng tunnel riêng cho mô hình 1 chủ máy tin cậy (xác nhận 1 lần, duy trì tới khi thu hồi); dùng OAuth 2.1 ghép nối cho mô hình nhiều client. Không dán API key, token hoặc tunnel ID thật vào chat, ảnh chụp màn hình hoặc issue.
- Phê duyệt tại máy, thu hồi vĩnh viễn, Windows ACL và Dừng khẩn cấp là các lớp riêng biệt. Chạy lệnh là thực thi tin cậy, không phải sandbox hệ điều hành.
- Thấy đủ tool, CI xanh và `/health` OK không chứng nhận mọi khía cạnh bảo mật hoặc thực thi thực tế. Hãy thử thu hồi, dừng process và khôi phục trong workspace cô lập trước khi dùng production.

**Quản lý cục bộ:** `Open-SetupCenter.cmd`, `Grant-OwnerAccess.cmd`, `Show-OwnerKey.cmd`, `Revoke-OwnerAccess.cmd`, `Disconnect-ChatGPT.cmd` và `Uninstall-WinOwner.cmd`. [Chính sách bảo mật](SECURITY.md) · [Cài đặt nâng cao](docs/ADVANCED_CHATGPT.vi.md) · [Authentication None](docs/AUTH_NONE.vi.md).

## Xử lý sự cố

| Triệu chứng | Bước kiểm tra đầu tiên |
|---|---|
| Lỗi cài đặt hoặc `/health` | `Check-WinOwner.cmd`, Python và cổng; xem `WinOwner-SETUP-RESULT.txt` |
| HTTP 401 / bị từ chối tool | Kiểm tra định danh tunnel, phạm vi workspace và grant còn hiệu lực; không tắt kiểm tra backend |
| Vẫn thấy số tool cũ sau nâng cấp | Kiểm tra phiên bản local/health rồi bấm Refresh plugin; mở chat mới nếu cần |
| Mất kết nối tunnel / 429 | Kiểm tra tác vụ tunnel và kết nối mạng |
| Cần dừng truy cập gấp | Bật Dừng khẩn cấp và thu hồi quyền tại máy; xác minh các job nền đã dừng |

[Xử lý sự cố đầy đủ](docs/TROUBLESHOOTING.md) · [Cài đặt và gỡ cài](docs/INSTALLATION.md) · [Báo lỗi](https://github.com/losbancos/winowner-mcp/issues/new/choose)

## Giấy phép

[MIT](LICENSE) · [Đóng góp](CONTRIBUTING.md) · [Releases](https://github.com/losbancos/winowner-mcp/releases) · [CI](https://github.com/losbancos/winowner-mcp/actions).

Dự án độc lập; không liên kết với OpenAI hoặc Microsoft.
