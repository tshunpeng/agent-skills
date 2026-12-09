"""Render delivery variants from an immutable animated master."""

import base64
import bisect
import hashlib
import html
import io
import json
import os
import tempfile
import zipfile
from itertools import accumulate
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont, ImageOps

from animate import save_gif, save_video


def decode(data):
    frames, times = [], []
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in {"GIF", "PNG", "WEBP"} or not getattr(im, "is_animated", False):
            raise ValueError("请提供带透明背景的动画母版 GIF、APNG 或动态 WebP")
        for index in range(int(bool(im.info.get("default_image"))), im.n_frames):
            im.seek(index)
            frame = im.convert("RGBA")
            duration = round(im.info.get("duration", 0))
            if duration <= 0:
                raise ValueError("原片含零时长帧")
            frames.append(frame)
            times.append(duration)
    if len(frames) < 2 or all(f.getchannel("A").getextrema()[0] == 255 for f in frames):
        raise ValueError("原片需要多个动画帧和真实透明背景")
    return frames, times


def uri(data, kind):
    return "data:image/" + kind + ";base64," + base64.b64encode(data).decode("ascii")


def page(title, cards):
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><title>' + html.escape(title) + "</title>"
        "<style>body{font:16px system-ui;background:#faf8f2;color:#292725;margin:4vw}main{display:flex;"
        "flex-wrap:wrap;gap:1rem}figure{margin:0;padding:1rem;background:#eee8db;border-radius:12px}"
        "img{width:min(260px,75vw);height:230px;object-fit:contain}figcaption{margin-top:.5rem}"
        "body:has(input:checked) figure{background:#2d3240;color:white}</style><h1>"
        + html.escape(title)
        + '</h1><label><input type="checkbox"> 深色背景</label><p></p><main>'
        + "".join(
            '<figure><img alt="" src="'
            + url
            + '"><figcaption>'
            + html.escape(label)
            + "</figcaption></figure>"
            for label, url in cards
        )
        + "</main></html>"
    )


def master_uri(data):
    with Image.open(io.BytesIO(data)) as im:
        kind = {"PNG": "png", "GIF": "gif", "WEBP": "webp"}[im.format]
        if im.info.get("loop") == 0:
            return uri(data, kind)
    # A one-shot master stays untouched; reviewers can compare its timing repeatedly.
    frames, times = decode(data)
    preview = io.BytesIO()
    frames[0].save(
        preview,
        format="PNG",
        save_all=True,
        append_images=frames[1:],
        duration=times,
        loop=0,
        disposal=0,
        blend=0,
    )
    return uri(preview.getvalue(), "png")


def font_for(style):
    if style.get("font"):
        paths = [style["font"]]
    else:
        paths = [
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "C:/Windows/Fonts/msyh.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ]
        if style["text"].isascii():
            paths.append("DejaVuSans.ttf")
    for path in paths:
        try:
            return ImageFont.truetype(path, style.get("size", 28))
        except OSError:
            continue
    raise ValueError("未找到配字字体，请用 caption --font 指定支持所需文字的 TTF/TTC/OTF")


def render(frames, size, style):
    text = style.get("text", "")
    if not text:
        return [ImageOps.pad(f, size, Image.Resampling.LANCZOS, color=(0, 0, 0, 0)) for f in frames]
    font = font_for(style)
    layer = Image.new("RGBA", size)
    draw = ImageDraw.Draw(layer)
    width, height = size
    stroke = max(1, font.size // 12)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
    pad = max(3, round(min(size) * 0.025))
    band = bottom - top + pad * 2
    if right - left + pad * 2 > width or band > height // 2:
        raise ValueError("配字超出安全区，请缩小字号或缩短文字")
    above = style.get("position") == "top"
    y = pad if above else height - band + pad
    draw.text(
        ((width - (right - left)) // 2 - left, y - top),
        text,
        font=font,
        fill=style.get("color", "white"),
        stroke_width=stroke,
        stroke_fill=style.get("outline", "#292725"),
    )
    result = []
    for frame in frames:
        canvas = layer.copy()
        fitted = ImageOps.contain(frame, (width, height - band), Image.Resampling.LANCZOS)
        canvas.alpha_composite(
            fitted,
            (
                (width - fitted.width) // 2,
                (band if above else 0) + (height - band - fitted.height) // 2,
            ),
        )
        result.append(canvas)
    return result


def app(data, style, output, codec, size, fps):
    frames, times = decode(data)
    frames = render(frames, size or frames[0].size, style)
    ends = list(accumulate(times))
    count = round(ends[-1] * fps / 1000)
    if count < 2:
        raise ValueError("动画在此帧率下不足两帧，提高 --fps")
    sequence = [frames[bisect.bisect_right(ends, (i + 0.5) * ends[-1] / count)] for i in range(count)]
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError("输出文件已存在，请使用新文件名")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp)
        dest = folder / "output.mov"
        save_video(sequence, SimpleNamespace(apple=codec == "hevc", fps=fps, matte=None), dest, folder)
        with output.open("xb"):
            pass
        try:
            dest.replace(output)
        except OSError:
            output.unlink()
            raise


def sticker(data, style, dest):
    frames, times = decode(data)
    frames = render(frames, (240, 240), style)
    for step in (1, 2, 3, 4):
        chosen = frames[::step]
        if len(chosen) < 2:
            break
        groups = [sum(times[i : i + step]) for i in range(0, len(times), step)]
        ends = [0] + [10 * round(x / 10) for x in accumulate(groups)]
        delays = [b - a for a, b in zip(ends, ends[1:])]
        if min(delays) < 10:
            continue
        for colors in (255, 128, 64, 32):
            save_gif(chosen, delays, dest, False, colors=colors)
            if dest.stat().st_size <= 500 * 1024:
                with Image.open(dest) as im:
                    first = im.convert("RGBA").tobytes()
                    moves = False
                    for i in range(1, im.n_frames):
                        im.seek(i)
                        if im.convert("RGBA").tobytes() != first:
                            moves = True
                            break
                    if moves and im.info.get("loop") == 0:
                        return
    raise ValueError("无法在 500 KB 内保留有效动作，请精简原片或缩短时长")


def artwork(src, dest, size, limit, transparent):
    with Image.open(src) as im:
        frame = im.convert("RGBA")
    if transparent:
        if frame.getchannel("A").getextrema()[0] == 255 or not frame.getbbox():
            raise ValueError(f"{dest.name} 需要有可见前景的透明源图")
        image = ImageOps.pad(frame, size, Image.Resampling.LANCZOS, color=(0, 0, 0, 0))
    else:
        if frame.getchannel("A").getextrema()[0] < 255:
            raise ValueError(f"{dest.name} 需要已设计底色的完整画面")
        image = ImageOps.fit(frame.convert("RGB"), size, Image.Resampling.LANCZOS)
    image.save(dest, optimize=True)
    if dest.stat().st_size > limit * 1024:
        image.quantize(colors=256).save(dest, optimize=True)
    if dest.stat().st_size > limit * 1024:
        raise ValueError(f"{dest.name} 超过 {limit} KB，请简化素材")


def field(obj, key, low, high):
    text = obj[key]
    if (
        not isinstance(text, str)
        or text != text.strip()
        or not low <= len(text) <= high
        or not text.isprintable()
    ):
        raise ValueError(f"{key} 需要 {low}–{high} 个可见字符")
    return text


def cached_sticker(db, data, style, dest):
    digest = hashlib.sha256(b"wechat-gif-v1")
    digest.update(hashlib.sha256(data).digest())
    digest.update(json.dumps(style, sort_keys=True).encode())
    if style.get("text"):
        digest.update(hashlib.sha256(Path(font_for(style).path).read_bytes()).digest())
    key = digest.hexdigest()
    row = db.execute("SELECT gif FROM sticker_cache WHERE key=?", (key,)).fetchone()
    if row:
        dest.write_bytes(row[0])
    else:
        sticker(data, style, dest)
        db.execute("INSERT INTO sticker_cache VALUES(?,?)", (key, dest.read_bytes()))


def album(config, output, get_action, db):
    spec = json.loads(config.read_text(encoding="utf-8"))
    title = field(spec, "title", 1, 8)
    if not title.isalnum():
        raise ValueError("微信专辑名称不能含标点或空格")
    intro = field(spec, "intro", 1, 80)
    author = field(spec, "copyright", 1, 10)
    entries = spec["stickers"]
    if not isinstance(entries, list) or not 8 <= len(entries) <= 24:
        raise ValueError("微信动态专辑需要 8–24 张表情")
    words = [field(entry, "word", 1, 4) for entry in entries]
    ids = [entry["action"] for entry in entries]
    if len(set(words)) != len(words) or len(set(ids)) != len(ids):
        raise ValueError("请为专辑中的每一项指定不同的含义词和动作")
    if output.exists():
        raise ValueError("输出目录已存在，请指定新的专辑目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / "album"
        stickers = root / "投稿素材" / "表情图"
        stickers.mkdir(parents=True)
        cards, manifest = [], []
        for n, (action, word) in enumerate(zip(ids, words), 1):
            data, style, rev = get_action(action)
            name = f"{n:02}.gif"
            dest = stickers / name
            cached_sticker(db, data, style, dest)
            cards.append((word, uri(dest.read_bytes(), "gif")))
            manifest.append(f"{name}  {word}  {action} v{rev}")
        specs = [
            ("cover", "封面图", (240, 240), 500, True),
            ("icon", "聊天面板图标", (50, 50), 100, True),
            ("banner", "详情页横幅", (750, 400), 500, False),
        ]
        reward_line = ""
        if "reward" in spec:
            reward_line = field(spec["reward"], "text", 5, 15)
            specs += [
                ("guide", "赞赏引导图", (750, 560), 500, False),
                ("thanks", "赞赏致谢图", (750, 750), 500, False),
            ]
        for key, label, size, limit, alpha in specs:
            source = spec["reward"] if key in {"guide", "thanks"} else spec
            artwork(config.parent / source[key], stickers.parent / (label + ".png"), size, limit, alpha)
        (root / "上架文案.txt").write_text(
            "\n".join([title, intro, author, reward_line, *manifest]), encoding="utf-8"
        )
        (root / "预览.html").write_text(page(title, cards), encoding="utf-8")
        with zipfile.ZipFile(root / "微信投稿素材.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for f in sorted(stickers.parent.rglob("*")) + [root / "上架文案.txt"]:
                if f.is_file():
                    archive.write(f, f.relative_to(root))
        os.rename(root, output)
    return ids
