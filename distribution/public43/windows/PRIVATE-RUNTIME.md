# XCE Windows x64: bản Setup có Python riêng

> Hướng dẫn cho **ứng viên 4.3.0-preview.7 cho Windows x64**, không phải bộ cài Preview 6 đang đăng công khai. Tệp đang ở phạm vi QA riêng, không phải bản phân phối công khai. Chỉ dùng tệp được phép kiểm thử và đối chiếu SHA-256 cho đúng bản; chưa có kết quả chạy xác nhận trên Windows cho đến khi có biên bản của chính tệp đó. Các bộ cài và hướng dẫn macOS hiện tại không đổi.

## Cài và mở XCE

1. Đóng Launcher/Studio XCE đang mở. Mở tệp **XCE-4.3.0-preview.7-Windows-x64-Unsigned-Setup.exe** đã đối chiếu bằng tài khoản Windows thường; không chọn **Run as administrator**.
2. Làm theo hộp thoại Setup. Bản mới chứa **CPython 3.12.16 đi kèm riêng của XCE** và sáu thư viện Core đã ghim. Python này nằm bên trong thư mục cài XCE, không phải Python cài chung cho Windows. Không cần cài Python, pip, Git hay mã nguồn; XCE không thay Python có sẵn, không chỉnh PATH và không thay cài đặt SmartScreen/Defender. Nếu Windows chặn bản thử chưa ký số, dừng và chờ bản ký số; không tắt bảo vệ hoặc bỏ qua cảnh báo.
3. Trong menu Start, mở **XCE Public 4.3.0-preview.7**. Launcher mở trình duyệt mặc định để hiển thị XCE cục bộ. Setup nền và bốn mẫu dựng sẵn dùng ngoại tuyến; chúng không yêu cầu cài Factory, Godot hay Blender.
4. Nếu cần **dựng nhân vật mới**, vào **Factory**, xem đúng danh sách bổ sung mà XCE phát hiện còn thiếu và chấp thuận một lần. Lần tải này cần Internet khi máy chưa có các gói đã xác minh. XCE soát dung lượng và SHA-256 từng gói; đóng và mở lại XCE nếu màn hình yêu cầu. Phiên bản và driver đồ họa do Windows cung cấp không bị thay đổi. Không cần chấp thuận nếu chỉ xem mẫu.

## Chuyển từ Windows Preview 6

- **Preview 6 đã phát hành vẫn cần Python.org riêng.** Ứng viên Preview 7 có thư mục cài riêng và có thể nằm cùng máy với Preview 6; không gỡ Python hiện có chỉ để chuyển XCE vì phần mềm khác (kể cả bản Preview 6) có thể còn dùng Python đó.
- Giữ nguyên workspace. Mặc định đó là thư mục **XCE-Public-Workspace** trong thư mục người dùng Windows (%USERPROFILE%); nếu bản cũ dùng đường dẫn XCE_HOME khác thì tiếp tục dùng đúng workspace đó. Trước khi đổi bản, đóng cả hai XCE rồi sao lưu workspace và những dự án đã lưu ở nơi khác. Không chép dữ liệu người dùng vào thư mục cài chương trình.
- Sau Setup, chỉ mở **một bản XCE mỗi lần**. Kiểm tra lại dự án/thư viện, locale và bản sao lưu của bạn. Nếu Factory cần xác minh hoặc tải bổ sung, duyệt danh sách mới trong XCE; đừng chép các tệp Python hoặc cache từ bản cũ vào runtime.
- Nếu còn thấy mục Preview 6 và muốn gỡ, chọn **đúng mục của bản cũ** trong **Settings → Apps → Installed apps**, chỉ sau khi kiểm tra dữ liệu bằng bản mới. Việc gỡ ứng dụng không phải thao tác xóa workspace; không chọn xóa dữ liệu thủ công khi mục tiêu chỉ là gỡ hoặc quay lại. Bản mới không tự cập nhật hay thay link tải cũ.

## Cổng kiểm thử cho người phát hành

Chạy cho **đúng SHA-256 của Setup ứng viên**, trên máy Windows x64 với tài khoản thường và workspace thử riêng; biên bản Linux, đọc PE/ZIP hay biên dịch NSIS không thay cho cổng này.

| Trường hợp | Bằng chứng cần giữ |
| --- | --- |
| Máy Windows x64 sạch, chưa có Python hệ thống, không có kho mã nguồn | Setup tự cung cấp runtime; shortcut mở Launcher bằng Python riêng trong thư mục cài. Xác nhận đích shortcut là %LOCALAPPDATA%\XCE-Public-4.3-p7\app\runtime\python.exe và ghi phiên bản 3.12.16 thực tế. Các mẫu mở trong trình duyệt mặc định khi tắt mạng; không suy rộng tới Factory. |
| Máy có Python khác, PATH tùy chỉnh hoặc alias của Store | Giữ nguyên Python/PATH của tài khoản. XCE vẫn chạy đúng runtime của nó; không tạo đăng ký PythonCore riêng. Nên so sánh giá trị PATH và thiết lập Windows trước/sau trong VM thử. Không thay đổi SmartScreen hoặc Defender để lấy kết quả đạt. |
| Máy có Preview 6 + workspace thử đã có dữ liệu | Soát bản mới mở cùng dự án, thư viện và locale; trạng thái phần bổ sung phải được xác minh, không chỉ nhìn nhãn. Kiểm bytes/hash các tệp dự án thử trước/sau. |
| Chỉ xem mẫu, hủy và duyệt Factory trên workspace thử | Tách bằng chứng Setup khỏi tải nhu cầu. Không có tải tùy chọn trước chấp thuận/hủy; một lần duyệt danh sách thiếu kích hoạt đúng gói, xác minh lỗi/ràng buộc, rồi thử dựng mẫu mới. |
| Gỡ bản mới và kiểm tra sau gỡ | Shortcut, mục Installed apps và runtime riêng của **bản gỡ** biến mất. Workspace, dự án, sao lưu, Python bên ngoài và bản cài khác còn nguyên. So sánh một tệp ngoài thư mục cài làm mốc. |
| Windows ngăn chạy hoặc máy không sẵn sàng | Ghi BLOCKED/NOT_RUN. Không dùng lệnh bật ngoại lệ bảo mật. Không báo Setup đã chạy chỉ vì biên dịch NSIS hay giải nén kết quả đạt. |

Ghi phiên bản Windows/build, loại tài khoản, tình trạng ký số, SHA-256 của bộ cài, bước nào PASS/FAIL/NOT_RUN và ngữ cảnh chế độ mạng. Mac chỉ được nâng cấp bằng một bản phát hành khác có kiểm thử riêng.

## Dành cho người dựng bản QA riêng

Dùng inputs đủ kiểm duyệt theo [hướng dẫn đóng gói](../README.md), giữ mã nguồn và mã băm bảo toàn. Runtime chỉ để dựng ứng viên QA riêng lúc chưa hoàn tất thẩm định phân phối lại (bao gồm tệp native đi kèm); không dùng phát hành tự động. Việc tạo Setup hay đọc receipt chưa chứng minh giấy phép đã được duyệt hoặc Setup đã chạy.

Sau khi dựng staging hoàn chỉnh, bộ soát chỉ đọc dưới đây kiểm shortcut, kiến trúc, các băm đã chọn và uninstall chỉ gỡ tệp sở hữu. Không dùng kết quả này thay cho thử Windows thật:

    python3.12 -B distribution/public43/windows/verify_user_entry.py --nsis FRESH_DIR/xce.nsi --include FRESH_DIR/media.nsh --media FRESH_DIR/media

**Windows N:** OpenCV trong Factory dùng Media Foundation. Nếu bản Windows N thiếu tính năng này, dùng [Media Feature Pack của Microsoft](https://support.microsoft.com/vi-vn/windows/experience/platform-variants/media-feature-pack-for-windows-n). XCE không tự đổi tính năng Windows và Core ngoại tuyến không phụ thuộc gói này.

Nhà đóng gói chuẩn bị thêm thư mục `cpython31216-notices` cạnh archive CPython. Lấy đúng mười `LICENSE*.txt` được khai báo trong `cpython-win-x64.json` từ archive đồng hành đã ghim (đường dẫn thành viên `python/licenses/<tên>`); giữ nguyên byte, không chép file nhị phân từ archive đồng hành. Builder so SHA-256 từng notice trước khi đóng gói.
