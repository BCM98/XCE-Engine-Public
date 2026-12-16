# XCE 4.3 · Character Source Preview

**English:** A local character-production tool for two fictional adult Real Human presets. Create a rigged GLB and four animation clips, verify the handoff, and inspect the result in a local Three.js viewer. This is a source preview, not photo-to-3D, not a public Windows installer and not photorealism.

**Tiếng Việt:** Tạo mẫu nhân vật 3D nam/nữ trưởng thành, có xương và bốn chuyển động. Dựng GLB, kiểm gói bàn giao và xem trong Three.js. Đây là bản thử từ mã nguồn, không phải bộ cài Windows công khai hay công cụ dựng người từ ảnh.

**简体中文：** 本地生成虚构成年人物预设，导出带骨骼和四种动作的 GLB，并在 Three.js 中查看。这是源代码预览，不是 Windows 安装包，也不能从照片重建人物。

## Tải XCE · Download

| Phiên bản | Tệp tải |
| --- | --- |
| XCE 4.3 Source Preview | [Tải ZIP mã nguồn](https://codeload.github.com/BCM98/XCE-Engine-Public/zip/a4c0a65439cac0df32115dc62e6df2c6c8f0fa3f) |

Đây là mã nguồn, không phải bộ cài. Bộ cài thử Windows/macOS chưa được phát hành công khai. Để tự dựng Studio, hãy clone repo thay vì dùng file ZIP.

## Run from source

Requirements: Python 3.12, Godot 4.7.2, a Linux OpenGL 3.3/EGL-compatible session (software is sufficient for validation), and the normal build tools for an editable Python install. Install dependencies in your own virtual environment; the code does not download them.

    python -m pip install -r requirements-factory.txt
    python -m pip install -e .
    xce doctor
    xce produce real-female /path/outside/source/female --delivery 3d --count 4 --size 256
    xce produce real-male /path/outside/source/male --delivery 3d --count 4 --size 256

The production JSON provides the master directory, inventory hash, GLB and handoff hashes. Run **xce master3d MASTER_DIRECTORY --sha256 INVENTORY_HASH** to verify. Use an isolated workspace; do not overwrite source inputs. Use **python -m pytest -q** after installing pytest and jsonschema to run the included public-source checks.

## Local browser Studio (optional)

Use a Git checkout for this builder; the source ZIP alone is sufficient for the CLI, not the Studio assembler. Build the four sample masters from this exact source, each in a separate workspace (profiles **male**, **creature**, **real-female**, **real-male**; flags as above). Copy each receipt's **master** directory to an independent sample root under the corresponding profile name. Copy only your own generated masters with their **SHA256SUMS**, not personal input files.

Make a local copy of the Three.js r187 runtime. Its npm integrity is in **adapters/web40/package-lock.json**; every loaded file and its required MIT license match **adapters/web40/modules.sha256**. The next command takes only those existing local inputs:

    python distribution/build43_public.py /path/to/samples /path/to/three /path/to/new-local-app
    python /path/to/new-local-app/start.py launcher

Use the URL printed by Launcher on that same device. Never share the local session address or expose the service remotely. Launcher, Studio and the live GLB viewer provide Vietnamese, English and Simplified Chinese. Godot, Python and Three.js are not bundled here; Node.js is not needed at runtime. No Blender or account/model is needed for Real Human. If the Windows tool setup is used in compatible source environments, the user must explicitly consent before any download; that path has not been run natively.

## Known limits and rights

Cloud Linux/generic graphics only for current runtime evidence; native Windows, RTX, Unity import, packaging and code signing are **NOT RUN** for this source preview. Art still needs review, especially soft garments/hair and skin anatomy. Clips are baked, not a runtime cloth simulation. No claim of a supported production release. See [notices](THIRD_PARTY_NOTICES.md) and the [AI Agent guide](docs/v42/AI_AGENT_GUIDE.md). AST is separate.

## XCE updates · Cập nhật XCE · XCE 更新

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
