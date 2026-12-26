# Video2X Qt6 6.4.0 — bản sửa mặc định (giao diện gốc)

Nguồn: https://github.com/k4yt3x/video2x-qt6 tag 6.4.0
commit 4793103301b0e8208813c0b04ef8657744da390d
Máy xử lý: libvideo2x 6.4.0 (https://github.com/k4yt3x/video2x)

## Chỉ sửa mặc định, không đổi giao diện
- Mở New Task: Frame Interpolation, RIFE, model RIFE v4.26,
  Frame Rate Multiplier 2, Scene Detection Threshold 100.
- GPU: tự chọn Quadro P620 nếu máy có.
- Xuất: .mp4, codec libx264, pix_fmt yuv420p, crf 18, preset ultrafast
  (preset nhanh nhất của x264 để khâu nén không nghẽn RIFE trên P620;
  đổi lại file có thể lớn hơn preset slow).
- Encoder threads: 0 = tự dùng hết luồng CPU. RIFE threads: 0 = tự động.
- Mọi file xuất tự vào thư mục "VIDEO ĐÃ XỬ LÝ" cạnh video gốc
  (tự tạo thư mục, trùng tên tự thêm .1, .2... như cơ chế gốc).

## Build Windows (MSVC — bắt buộc, vì libvideo2x.dll gốc build bằng MSVC)
Cách nhanh nhất: đẩy thư mục này lên một repo GitHub rồi chạy
Actions > "Build Video2X Qt6 Windows" > Run workflow.
Workflow ở .github/workflows/build-windows.yml tự:
cài Vulkan SDK + Qt 6.8 MSVC, tải FFmpeg 7.1 shared + ncnn shared,
build libvideo2x Release, build GUI Release, đóng gói zip portable.

Build tay trên Windows: Visual Studio 2022 (Desktop C++), Qt 6.8 MSVC 2022 64-bit,
Vulkan SDK, FFmpeg 7.1 shared đặt ở third_party/ffmpeg-shared,
ncnn shared đặt ở third_party/video2x/third_party/ncnn-shared,
rồi chạy đúng các lệnh cmake trong workflow.

## Lưu ý tốc độ P620
RIFE v4.26 ở 1080p dọc trên Quadro P620 khoảng 8 khung/giây là đúng sức card.
Bản này nâng trần ở khâu nén/luồng CPU; phần RIFE vẫn do GPU quyết định.
Muốn nhanh hơn nữa phải giảm độ phân giải xử lý hoặc đổi model nhẹ hơn
(chủ đã chốt giữ v4.26 nên không đổi).
