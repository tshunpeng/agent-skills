# 导出与播放验证

## 依赖和选型

Python 3.9+、Pillow 10+ 可以处理图片与动图。在有多个 Python 环境时，用运行脚本的同一解释器执行 `python3 -m pip install Pillow`。Windows 可将 `python3` 换成 `py -3`。视频另需本地 FFmpeg 和相应编码器。脚本本地读取素材与编码；绘制新角色或姿势使用宿主提供的图像生成/编辑能力。

| 目标 | 交付 | 播放特性 |
| --- | --- | --- |
| 聊天贴纸、快速审稿 | GIF | 循环兼容性好，最多 255 个可见颜色，透明边缘只有全透明和全不透明两档 |
| UI 细线、半透明烟雾 | APNG | 无损、支持渐变透明，适合图片播放组件 |
| 网页动图体积控制 | 动态 WebP | 支持渐变透明，脚本默认无损，检查目标组件支持 |
| 网页透明视频 | WebM / VP9 + alpha | 用支持透明 VP9 的浏览器/播放器叠在底色上验证 |
| 交给后期剪辑 | MOV / ProRes 4444 | 有 alpha 通道，适合合成，体积通常较大 |
| Apple 端透明视频 | MOV / HEVC with Alpha | 在 macOS 上由 avconvert 转码，在目标 Apple 播放链路验证 |
| 通用视频预览 | MP4 / H.264 | 预先合成指定底色 |
| 引擎或设计师要逐帧图 | 编好号的 RGBA PNG 文件夹 | 直接交付等尺寸源帧，附帧率和顺序 |

## 命令

从 Skill 根目录运行，输入、输出可用绝对路径。含空格的路径加引号。每次写入新文件名。下列文件名用于说明。

```sh
# 单张透明图，12 fps × 24 帧 = 2 秒，整体轻浮动
python3 scripts/animate.py cutout.png float.gif --float-frames 24 --fps 12 --size 384x384

# 等格分镜，1 起算，重复 1 号姿势形成停顿
python3 scripts/animate.py poses.png blink.apng --grid 3x2 --poses 1,1,1,2,3,4,5,6 --fps 8 --require-alpha

# 已对齐的编号 PNG 帧，按编号数值排序
python3 scripts/animate.py frames wave.webp --fps 12 --require-alpha
python3 scripts/animate.py frames wave.webm --fps 12 --require-alpha
python3 scripts/animate.py frames wave-edit.mov --fps 12 --require-alpha
python3 scripts/animate.py frames wave-apple.mov --fps 12 --apple --require-alpha
python3 scripts/animate.py frames review.mp4 --fps 12 --matte "#efe9e1"
```

`--size` 等比缩放并补透明边，整组帧使用同一变换。未指定就沿用单格或源帧尺寸。WebM 和 MP4 请给偶数宽高。GIF 的帧时长以 10 ms 为单位，脚本会分配舍入误差以保持总时长。视频封装一个动作周期，由播放器控制循环。GIF、APNG、WebP 默认无限循环，加 `--once` 可只播一次。

## 验收

1. 从同一组源帧导出所需格式，打开成品核对动作顺序、速度、画幅和半透明边缘。GIF 的边缘按 50% 透明度阈值取舍。源画布若铺满背景，先分离角色；单纯转换为 RGBA 或更改扩展名不能抠图。
2. 把成品叠在深色和浅色上播放三遍。观察脚部基线、发梢、小道具、整体漂移和循环接缝处的残影。视频从结束处重播。无穷循环、一次性播放都要按交付约定试一次。
3. 用 `ffprobe -v error -show_entries stream=codec_name,width,height,avg_frame_rate,pix_fmt:format=duration -of json wave.webm` 确认视频轨和时长。单凭扩展名或像素格式无法确认透明层。WebM 可用以下命令导出第一帧透明度蒙版，其他时间点同样抽查。角色应亮、背景应暗，烟雾可呈灰色。
   
   ```sh
   ffmpeg -c:v libvpx-vp9 -i wave.webm -vf alphaextract -frames:v 1 alpha.png
   ```

4. ProRes 可去掉上例的强制 VP9 解码器，同样抽查 alpha。HEVC with Alpha 要用支持辅助透明层的 Apple 解码器查看，普通解码器可能只显示主视频层。用户指定目标 App 或设备时，在实际调用组件中检查循环、背景与缩放。交付说明写明已验证的环境。
