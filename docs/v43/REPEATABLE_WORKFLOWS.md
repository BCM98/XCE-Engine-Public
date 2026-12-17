# XCE: chuẩn chạy lại và nghiệm thu

Mục tiêu: hai người dùng, hai thư mục mới, cùng cấu hình đã lưu và môi trường
thuộc phạm vi hỗ trợ, phải vượt qua **cùng tiêu chí**. Không lấy cache dùng chung
làm bằng chứng chạy lại. Không yêu cầu từng byte giống nhau giữa driver/nền tảng
khác nhau, hoặc giữa các báo cáo có thời gian hay dữ liệu môi trường khác nhau.

## Ba tệp, không chia sẻ quyền truy cập

1. **Recipe**: `schemas/WorkflowRecipe.json`. Chọn mã công việc cố định, phiên bản
   công thức, tham số và mã đầu vào kèm SHA-256/giấy phép. Chia sẻ công thức,
   không chia sẻ thông tin xác thực, đường dẫn cá nhân, token XCE hay quyền cài đặt.
   Recipe là dữ liệu, **không phải lệnh**. Lệnh thực thi đọc schema nghiệp vụ riêng
   (ví dụ `AnimationPreset.json` cho Walk). Đừng đặt shell, URL hay bí mật vào tham số.
2. **Ánh xạ cục bộ**: mã bằng chứng → tên tệp tương đối dưới thư mục tự chọn.
   Không đưa vào tệp chia sẻ nếu tên có dữ liệu nhạy cảm. Mỗi người dùng tự cấp quyền
   đầu vào, quét điều kiện thiết bị và đồng ý cài đặt theo phạm vi của máy họ.
3. **Báo cáo**: `schemas/WorkflowAcceptance.json`. Ghi hash recipe, build, nền
   tảng, phiên bản công cụ, hash tệp bằng chứng và kết quả từng mục.

```sh
xce workflow-standard list-gates
xce workflow-standard fingerprint recipe.json
xce workflow-standard verify recipe.json acceptance.json path/to/local/evidence evidence-map.json
```

`verify` kiểm cấu trúc, liên kết và hash thật của bằng chứng, **không phát lại**
job hay tự xác nhận tuyên bố trong báo cáo. Chỉ ghi `PASS` từ kiểm thử độc lập
đã chạy; mục bắt buộc thiếu, chưa chạy, bị chặn hoặc thất bại không được tính đạt.
Exit 0: hồ sơ hợp lệ và mọi mục bắt buộc ghi PASS; 2: hồ sơ/bằng chứng không hợp lệ;
3: bằng chứng hợp lệ nhưng chưa đạt đủ mục. Mỹ thuật, chữ ký người phát hành,
Windows/macOS native, GPU và Unity chỉ ghi đạt khi có phép thử riêng tương ứng.

Ví dụ recipe kỹ thuật (preset Walk thật xem [hướng dẫn riêng](ANIMATION_PRESETS.md)):

```json
{"kind":"xce.recipe","version":"1.0","operation":"locomotion","revision":"walk.1","parameters":{"profile":"real-male","rig_bones":56},"inputs":{}}
```

Khi tạo recipe thực tế, ghi cả preset đã chuẩn hóa và thông số xuất. Không dùng
recipe ví dụ để thay kiểm tra quyền đối với tài nguyên do người dùng cung cấp.

## Phạm vi và cổng bắt buộc

| Nhóm tác vụ | Kiểm tối thiểu khi phát hành hoặc thay đổi nhóm đó |
| --- | --- |
| Asset, danh mục, công thức | Mã băm/giấy phép đầu vào, catalog có phiên bản, thao tác tìm/đọc không thay dữ liệu. |
| Tách nền, render, sprite 2D | Hai thư mục độc lập; PNG/mask/alpha, số góc đúng, kích thước, ngưỡng sai lệch công bố. |
| Dựng nhân vật 3D | Số/quan hệ xương, trọng số trên mesh thật, kết quả mở bằng engine đích, gói đúng hash, dựng lại độc lập. |
| Animation và đi/chạy | Clip chuyển động thật, điểm nối vòng lặp, đo tiếp đất và trượt chân nếu có, xem trên engine đích. |
| Studio, session, queue | Nhập/lưu cấu hình và kết quả mới, không lấy job/chi tiết của phiên khác, kiểm resume và cache hỏng trên bản sao. |
| Gói bàn giao | Kiểm hash ngoài + kiểm cấu trúc/nội dung bên trong + mở ở đích nếu nằm trong phạm vi. |
| Nghiên cứu, ảnh tham chiếu, model | Kiểm năng lực đúng build, quyền sử dụng, mã model + ca mẫu; tắt/không có là BLOCKED, không thay bằng mẫu giả. |
| Thiết lập, gói cài, cập nhật | Môi trường/tài khoản sạch, phạm vi một lần chấp thuận, pin phụ thuộc, đúng tệp đã ký, khôi phục và thử native. |

Danh sách cổng là hợp đồng cho nhóm tính năng, **không** phải bằng chứng mọi chức
năng đã có bộ kiểm tự động hoặc mọi installer đã đạt. Các lệnh cũ vẫn nhận đầu
vào cũ; không tự chuyển một job cũ sang phiên bản thuật toán mới. Animation/Walk, tách nền và kiểm ZIP bàn giao là các ca đầu tiên. xce verify-handoff
kiểm ZIP ngay tại chỗ với biên nhận CLI đã tin cậy; không giải nén hay phát thử. Đọc
[quy tắc bằng chứng hiện có](../v42/AI_AGENT_GUIDE.md#5-trạng-thái-kết-quả-và-bằng-chứng)
về dữ liệu riêng, phạm vi, kiểm mỹ thuật và phát hành.

## Dùng lại GLB khi chỉ đổi cách dựng ảnh

Với luồng bàn giao có `--delivery` và cửa sổ Studio, công đoạn tạo rig, chuyển
động, GLB và kiểm nhập Godot được lưu riêng khỏi công đoạn dựng ảnh. Đổi số góc
hoặc độ phân giải trong cùng kho làm việc có thể dùng lại hình 3D; thay preset,
nguồn, rig hay Godot sẽ dựng lại phần liên quan. `geometry_cache` cho biết
`EXECUTED`, `CACHED` hoặc `REBUILT`. Đối chiếu `geometry_inventory` và SHA-256
GLB để chứng minh dùng lại đúng phần hình 3D. Không sao chép cache giữa người
dùng để thay việc dựng độc lập khi nghiệm thu. Kho cache sẽ lớn hơn do có thêm
bản hình học kiểm chứng; chỉ lưu trong thư mục riêng được phép.

Ví dụ trên cùng model, cùng rig và cùng kho cục bộ:

```sh
xce produce male /private/test-store --delivery 3d --rig-bones 56 --count 4 --size 256
xce produce male /private/test-store --delivery 3d --rig-bones 56 --count 6 --size 512
```

Lượt hai phải báo `geometry_cache: CACHED` và dựng ảnh mới. Nó không có nghĩa
là OpenGL không cần thiết, GLB được chứng nhận mỹ thuật, hay mọi cấu hình đều
nhanh hơn khi dựng mới.
