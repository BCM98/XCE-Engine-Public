# Quy trình mẫu nữ tự nhiên · thử nghiệm 01

**Preset:** \`female-anatomical-study-v1\`, phiên bản 1.0. Đây là lựa chọn bổ sung cho một nhân vật trưởng thành hư cấu; không phải scan, chuẩn cơ thể, hay tuyên bố chân thực như ảnh chụp. Không thay chế độ tự động và không áp lên dự án cũ.

1. Mở **Studio → Mẫu nữ trưởng thành → Tham chiếu khuôn mặt → Mặt nữ tự nhiên · thử nghiệm 01 (256 xương)**. Mẫu cần Factory, Godot và OpenGL 3.3 như các mẫu dựng thật; không tự tải thêm gì. Lựa chọn này dùng khuôn mặt và thân gốc (không đổi thân bằng thanh Build, không trộn ID hay công thức tỷ lệ riêng); vẫn dùng được màu áo, độ dài tóc, cánh tay và gió theo ràng buộc hiện có. Muốn giữ công thức riêng, lưu trước và tạo một bản mới từ mẫu gốc. Không có tệp dự án nào bị ghi đè.
2. Bấm **Dựng**, kiểm ảnh mặt và xem nhân vật 3D xoay ở các góc. So khuôn mặt với mẫu tự động dưới cùng góc/ánh sáng. Lưu thiết lập Studio (JSON) và tệp bàn giao 3D. Để tái tạo, mở JSON đã lưu rồi dựng vào workspace mới, hoặc dùng CLI.
3. Đọc phần số đo mục tiêu / đo trên hình chiếu trong Studio. Trong tệp bàn giao, \`master.json\` ghi tham số đã áp dụng; \`qa.json\` ghi phiên bản, dịch chuyển đỉnh, khoảng mở mắt trước/sau, và dòng nào không có điểm đo so sánh phù hợp. Kết quả mỹ thuật vẫn là \`ART_REVIEW_REQUIRED\`.

    xce produce real-female XCE-Study --delivery 3d --size 256 --count 4 --face-reference female-anatomical-study-v1

Sau khi kiểm, lấy \`parameters\` từ \`master.json\` hoặc lưu lại JSON từ Studio. Lặp cùng JSON và cùng kế hoạch render:

    xce produce real-female XCE-Study-Replay --delivery 3d --size 256 --count 4 --edit Edit.json

So SHA-256 của \`master.glb\` giữa hai workspace dùng cùng phiên bản mã, dữ liệu đi kèm và tham số. Không so toàn bộ biên bản thời gian hoặc hứa ảnh giống hệt khi GPU, renderer hay chất lượng render khác. Kiểm kỹ thuật soát khung 256 xương và clip, không thay chấm mỹ thuật hay đánh giá mọi tư thế quần áo.

**Blender (không bắt buộc):** Blender 4.3 trở lên đã cài. Nếu chọn hiệu ứng mắt, da và tóc nguyên bản trong Blender, dùng đúng \`master\` và \`inventory\` của lần dựng:

    xce blender-face-review MASTER --sha256 INVENTORY --output Review.blend --optics-groom

Lệnh kiểm mã băm, mở GLB gốc, tạo thêm optics/groom và lưu sẵn camera/ánh sáng chân dung qua mã XCE, rồi đọc lại tệp .blend mới. F12 dùng góc 73 mm đã lưu; chọn Pose Position trong Blender để chạy hoạt ảnh. Không thay file GLB, không cài Blender, không tự lấy dữ liệu ngoài. Những hiệu ứng Cycles này chỉ chứng minh trong Blender, không bảo đảm chuyển qua Unity/Godot hay xuất lại GLB.
