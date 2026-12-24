# XCE 4.3 · Character Preview

<table>
  <tr>
    <td width="50%"><a href="distribution/public43/readme-media/xce-white-robe-concept.webp"><img src="distribution/public43/readme-media/xce-white-robe-concept.webp" width="540" alt="AI-generated 2D white-robe character concept in an XCE Studio mockup"></a></td>
    <td width="50%"><a href="distribution/public43/readme-media/xce-viewer-256.webp"><img src="distribution/public43/readme-media/xce-viewer-256.webp" width="540" alt="XCE 3D viewer showing a 256-bone character and animation playback controls"></a></td>
  </tr>
  <tr>
    <td><strong>Mẫu nữ áo trắng</strong> · Minh họa 2D bằng AI / AI concept</td>
    <td><strong>Trình xem 3D</strong> · Rig 256 xương / 256-bone rig</td>
  </tr>
</table>

*Ảnh trái là minh họa 2D, không phải kết xuất XCE. Ảnh phải chụp XCE thật trên Linux. / Left: 2D concept, not an XCE render. Right: actual XCE screenshot on Linux.*

**Tiếng Việt:** Tạo nhân vật 3D từ hai mẫu nam và nữ trưởng thành dựng sẵn, xuất GLB có xương và bốn chuyển động, rồi kiểm tra trong trình xem Three.js. Luồng tùy chọn ảnh → 3D có điều kiện riêng của từng backend; không đảm bảo giống ảnh.

**English:** Create a rigged GLB with four animation clips from two fictional adult presets and review it locally in Three.js. The opt-in image-to-3D route has independent backend prerequisites; it does not guarantee likeness.

**简体中文：** 使用两个虚构的成年人物预设，导出带骨骼和四种动作的 GLB，并在本地 Three.js 查看器中预览。可选图像转三维流程需要独立后端和依赖；不保证相似度。

## Tải XCE · Download

**Bản thử công khai:** [Windows và macOS preview.6 · SHA-256](https://github.com/BCM98/XCE-Engine-Public/releases/tag/v4.3.0-preview.6)

| Nền tảng | Phiên bản | Bộ cài |
| --- | --- | --- |
| Windows x64 | 4.3.0-preview.6 | [Tải XCE Setup cho Windows x64](https://github.com/BCM98/XCE-Engine-Public/releases/download/v4.3.0-preview.6/XCE-4.3.0-preview.6-Windows-x64-Unsigned-Setup.exe) |
| macOS 14+ · Apple Silicon | 4.3.0-preview.6 | [Tải XCE cho Mac dùng chip Apple](https://github.com/BCM98/XCE-Engine-Public/releases/download/v4.3.0-preview.6/XCE-4.3.0-preview.6-macOS-arm64-Unsigned.zip) |
| macOS 14+ · Intel | 4.3.0-preview.6 | [Tải XCE cho Mac dùng chip Intel](https://github.com/BCM98/XCE-Engine-Public/releases/download/v4.3.0-preview.6/XCE-4.3.0-preview.6-macOS-x64-Unsigned.zip) |

**Các bộ cài chưa ký số và không hỗ trợ tự cập nhật. Bản Windows chưa được kiểm thử trọn quy trình cài, chạy và gỡ trên tài khoản thường; bản Mac chưa được Apple công chứng.** Nếu hệ điều hành chặn ứng dụng, hãy chờ bản có chữ ký, không tắt tính năng bảo vệ hệ thống.

[Windows Preview 5 (bản trước)](https://github.com/BCM98/XCE-Engine-Public/releases/tag/v4.3.0-preview.5)

- **Windows:** Cài riêng [Python 3.12.10 x64 chính thức](https://www.python.org/downloads/release/python-31210/) ở đường dẫn mặc định của Python.org. XCE cũng chấp nhận bản ổn định mới hơn trong nhánh 3.12 x64 có cùng bố cục cài đặt. Bộ cài XCE không kèm và không tự cài Python. Sau khi bạn đồng ý, bộ cài tải sáu thư viện nền từ các URL PyPI đã ghim và đối chiếu SHA-256. Khi cài xong, mở XCE từ Start Menu để gọi trình duyệt mặc định.
- **macOS:** Giải nén, kéo `XCE.app` vào thư mục Applications rồi mở ứng dụng để XCE tự mở trình duyệt mặc định.

Bốn mẫu 3D và trình xem Three.js r187 có sẵn ngoại tuyến sau khi cài đặt. Xem mẫu và phát chuyển động trong trình duyệt không cần tải Factory, cài Godot hay cài Blender.

**Để dựng nhân vật mới:** Factory dùng NumPy, SciPy, OpenCV, ModernGL, glcontext, Godot và OpenGL 3.3. Các bản thử tải ở trên xin phép riêng cho thư viện Factory. Trên Windows x64, Launcher cũng có thể đề xuất tải Godot portable nếu thiếu; trên macOS, cài thủ công [Godot 4.7.2 Universal](https://github.com/godotengine/godot-builds/releases/tag/4.7.2-stable) vào `Applications`. Godot kiểm nhập GLB; OpenGL do hệ điều hành hoặc driver cung cấp. XCE chỉ kiểm tra đồ họa, không cài hoặc đổi driver.

**Thiết lập Factory bằng một lần chấp thuận (preview.6 và mã nguồn):** Launcher liệt kê các tệp đang thiếu và chỉ tải sau một lần bạn đồng ý với danh sách đó. Trên Windows x64, danh sách có thể gồm năm gói Python Factory từ PyPI và Godot portable từ GitHub của Godot; trên macOS chỉ gồm gói Python Factory. Dữ liệu tải về được kiểm kích thước và mã băm, cài riêng cho tài khoản hiện tại, không đổi PATH. Python hệ thống, driver và Blender không nằm trong lần chấp thuận này. Sau khi tải thư viện Python mới, hãy mở lại XCE để sử dụng Factory.

[Mã nguồn Windows và macOS preview.6](https://codeload.github.com/BCM98/XCE-Engine-Public/zip/4fd5d6f26197e236443c86ef899b34785a8078f2) · [Thông báo giấy phép macOS](https://github.com/BCM98/XCE-Engine-Public/releases/download/v4.3.0-preview.6/XCE-4.3.0-preview.6-macOS-Third-Party-Notices.txt) · [Hướng dẫn đóng gói](distribution/public43/README.md). Mã nguồn không phải bộ cài. Để tự dựng Studio, hãy clone repo.

## Run from source

Requirements: Python 3.12, Godot 4.7.2, a Linux OpenGL 3.3/EGL-compatible session (software is sufficient for validation), and the normal build tools for an editable Python install. Install dependencies in your own virtual environment; the code does not download them.

    python -m pip install -r requirements-factory.txt
    python -m pip install -e .
    xce doctor
    xce produce real-female /path/outside/source/female --delivery 3d --count 4 --size 256
    xce produce real-male /path/outside/source/male --delivery 3d --count 4 --size 256

The production JSON provides the master directory, inventory hash, GLB and handoff hashes. Run **xce master3d MASTER_DIRECTORY --sha256 INVENTORY_HASH** to verify. Use an isolated workspace; do not overwrite source inputs. Use **python -m pytest -q** after installing pytest and jsonschema to run the included public-source checks.

### Repeatable workflows (preview.6 and source)

See the [shared workflow and acceptance standard](docs/v43/REPEATABLE_WORKFLOWS.md)
and the [reusable Walk preset](docs/v43/ANIMATION_PRESETS.md). The same preset
can be run independently without sharing a workspace or permissions.
Run `xce workflow-standard list-gates` for the check IDs by operation.

### Rig tiers (preview.6 and source)

Use `--rig-bones 20` (the original rig), `56`, `64`, `96`, `128`, `192` or `256` when building a human preset. Omitting it preserves the original rig: 20 joints for humans and 7 for the creature. The creature does not accept an explicit human tier. These are actual joints in the exported GLB skin, not animation-track or vertex counts. The added joints have skin weights and can be posed in an editor; existing XCE clips keep their original motion. Higher tiers add more joints and can increase file size and playback work. These options are included in Windows and macOS preview.6 and current source. Running Factory requires the optional dependencies above.

    xce produce real-female /path/outside/source/female56 --rig-bones 56 --delivery 3d --count 4 --size 256

## Local browser Studio (optional)

Use a Git checkout for this builder; the source ZIP alone is sufficient for the CLI, not the Studio assembler. Build the four sample masters from this exact source, each in a separate workspace (profiles **male**, **creature**, **real-female**, **real-male**; flags as above). Copy each receipt's **master** directory to an independent sample root under the corresponding profile name. Copy only your own generated masters with their **SHA256SUMS**, not personal input files. The separate high-resolution PNG download is optional: add `--hero 2048` when building a sample to include it.

Make a local copy of the Three.js r187 runtime. Its npm integrity is in **adapters/web40/package-lock.json**; every loaded file and its required MIT license match **adapters/web40/modules.sha256**. The next command takes only those existing local inputs:

    python distribution/build43_public.py /path/to/samples /path/to/three /path/to/new-local-app
    python /path/to/new-local-app/start.py launcher

Launcher opens the default browser on the same device. For a non-interactive session, set `XCE_NO_BROWSER=1` to receive the private local address on stdout instead. Never share or log that address. Launcher, Studio and the GLB viewer support Vietnamese, English and Simplified Chinese. The source checkout does not bundle Godot, Python or Three.js. Node.js, Blender and an AI account are not required at runtime for these presets. A Linux software OpenGL 3.3/EGL session can be used for source validation; the RTX 3050 profile is an optional tuning preset rather than a GPU driver, CUDA dependency or guarantee of native GPU compatibility.

## Known limits and rights

The exact unsigned macOS preview.6 ZIPs were tested on [Apple Silicon](https://github.com/BCM98/XCE-Engine-Public/actions/runs/50022029033/job/154197660445) and [Intel](https://github.com/BCM98/XCE-Engine-Public/actions/runs/50022029033/job/154197660052): native CLI, Launcher, four offline samples and default Safari opening. Full standard-user testing of the exact **Windows preview.6** installer, including installation, visible browser launch and uninstall, was **NOT RUN**. These macOS checks do not cover native Factory/OpenGL or notarization. These checks do not certify SmartScreen or Gatekeeper acceptance, rendering quality or Unity compatibility. Art still needs review, especially soft garments/hair and skin anatomy. Clips are baked, not a runtime cloth simulation. No claim of a supported production release. See [notices](THIRD_PARTY_NOTICES.md) and the [AI Agent guide](docs/v42/AI_AGENT_GUIDE.md). AST is separate.

## XCE updates · Cập nhật XCE · XCE 更新

**Các bản thử ở trên không tự cập nhật.** Những tùy chọn dưới đây chỉ áp dụng cho bản có cấu hình và chữ ký của nhà phát hành.

**Windows x64 Launcher:** once a trusted bootstrap with the publisher's public key is available,
choose **Check now** or opt in to automatic checks and verified downloads every 24 hours while
Launcher is open. A separate, default-off option installs an eligible Windows-signed package after you choose Quit. **This source preview contains no publisher pin,
does not activate the feed, and cannot update previously installed copies.** See the
[update and publisher guide](docs/v42/UPDATES.md).

**Tiếng Việt:** Trong bản cài Windows x64 đã có khóa xác minh, chọn **Kiểm tra ngay** hoặc bật
**Tự kiểm tra và tải bản mới từ GitHub**. Nếu muốn tự cài sau khi bấm Thoát, bật thêm tùy chọn riêng (cần bộ cài đã ký). Bản cũ cần nâng cấp thủ công một lần;
bản mã nguồn này chưa có khóa xác minh nên chưa tải được cập nhật.

**简体中文：** Windows x64 安装版内置发行者公钥后，可立即检查或选择自动检查并下载更新。
可另行选择在退出后自动安装发行者签名的更新。旧版需要手动升级一次，当前源码预览版未配置公钥。


## Sáu luồng theo mục đích / Opt-in six workflows (Preview 7 source)
The local launcher adds an optional workflow panel without replacing Studio or Factory.
Start from the intended deliverable; inspect the local plan, prerequisites, rights,
input checks and exact plan hash before approving execution.

1. 2D normalization / known-background cutout / labeled visible layers.
2. Sprite 2D/2.5D from a compatible Factory master or preset.
3. Image-to-3D provider selection with exact pinned source/weight preparation plans.
4. 3D character creation from a supported source/preset or authorized Humanoit handoff.
5. Existing 3D geometry / editable Blender review.
6. Rig and animation from compatible Factory presets or review of existing tracks.

Run `python XCE.py optimal-flow catalog` for the available routes and
`python XCE.py optimal-flow --help` for plan/verify/execute.
The panel is loopback-only and never installs or starts a provider merely by
planning. Factory, Blender and third-party runtimes are independent
requirements, not bundled features. Model source/weights and their own license
conditions remain separate. External image-to-3D inference is gated to a
properly isolated Linux runtime with real compatible hardware; native Windows
GPU inference has not been validated. Private reference boards, MetaHuman
assets, raw model weights and private fitting recipes are not redistributed.
Generated geometry is not proof of photorealism or likeness.

Windows setup requires an official x64 Python 3.12.10+ 3.12 final release.
It verifies the Python runtime and asks for consent before retrieving missing
pinned Core wheels. It does not install drivers, alter PATH, or redistribute
Python or model weights. Native Windows standard-user lifecycle remains
**not tested** until explicitly verified on Windows.
