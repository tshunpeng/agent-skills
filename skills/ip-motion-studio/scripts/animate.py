"""Export a transparent IP animation from aligned poses or one floating cutout."""
import argparse
import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import GifImagePlugin, Image, ImageColor, ImageOps


def dimensions(text):
    if not re.fullmatch(r"[1-9]\d*x[1-9]\d*", text):
        raise argparse.ArgumentTypeError("use WIDTHxHEIGHT, for example 384x384")
    return tuple(map(int, text.split("x")))


def read_still(path):
    with Image.open(path) as image:
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("provide a still, an equal-cell sheet, or a folder of numbered PNGs")
        return ImageOps.exif_transpose(image).convert("RGBA")


def load_poses(source, grid):
    if source.is_dir():
        if grid:
            raise ValueError("--grid applies only to a single sheet")
        files = [p for p in source.iterdir() if p.suffix.lower() == ".png"]
        if not files or any(not p.stem.isascii() or not p.stem.isdigit() for p in files):
            raise ValueError("use a folder of numbered PNG files such as 001.png, 002.png")
        if len({int(p.stem) for p in files}) != len(files):
            raise ValueError("duplicate frame number")
        return [read_still(p) for p in sorted(files, key=lambda p: int(p.stem))]
    image = read_still(source)
    if not grid:
        return [image]
    columns, rows = grid
    w, h = image.size
    if w % columns or h % rows:
        raise ValueError("sheet dimensions must divide evenly into the grid; trim gutters first")
    w, h = w // columns, h // rows
    return [image.crop((x*w, y*h, (x+1)*w, (y+1)*h))
            for y in range(rows) for x in range(columns)]


def prepare(args):
    poses = load_poses(args.source, args.grid)
    if args.poses:
        order = [int(x) for x in args.poses.split(",")]
        if any(i < 1 or i > len(poses) for i in order):
            raise ValueError("--poses uses one-based indexes into the source")
        poses = [poses[i-1] for i in order]
    size = poses[0].size
    for frame in poses:
        lo, hi = frame.getchannel("A").getextrema()
        if frame.size != size or hi == 0:
            raise ValueError("poses must have equal canvases and visible content")
        if (args.require_alpha or args.float_frames or args.output.suffix.lower() in {".mov", ".webm"}) and lo == 255:
            raise ValueError("opaque input: isolate the character on true transparency first")
    if args.size:
        poses = [ImageOps.pad(frame, args.size, Image.Resampling.LANCZOS,
                              color=(0, 0, 0, 0)) for frame in poses]
    if args.float_frames:
        if len(poses) != 1 or args.float_frames < 4:
            raise ValueError("--float-frames requires one cutout and at least four frames")
        frame = poses[0]
        amplitude = max(1, round(frame.height * 0.025))
        if frame.height <= amplitude*2:
            raise ValueError("canvas too small to float; use a larger --size")
        box = frame.getchannel("A").getbbox()
        if min(box[1], frame.height-box[3]) < amplitude:
            inner = ImageOps.contain(frame, (frame.width, frame.height-2*amplitude),
                                     Image.Resampling.LANCZOS)
            frame = Image.new("RGBA", frame.size)
            frame.paste(inner, ((frame.width-inner.width)//2, (frame.height-inner.height)//2))
        poses = []
        for i in range(args.float_frames):
            offset = round(amplitude * math.sin(2*math.pi*i/args.float_frames))
            canvas = Image.new("RGBA", frame.size)
            canvas.paste(frame, (0, offset))
            poses.append(canvas)
    first = poses[0].tobytes()
    if all(frame.tobytes() == first for frame in poses[1:]):
        raise ValueError("provide distinct poses for this action or use --float-frames for floating")
    return poses


def save_gif(frames, delays, path, once, colors=255):
    with path.open("wb") as out:
        for i, frame in enumerate(frames):
            indexed = frame.convert("RGB").quantize(colors=colors)
            indexed.putpalette((indexed.getpalette() + [0, 0, 0]*256)[:768])
            indexed.paste(255, mask=frame.getchannel("A").point(lambda a: 255 if a < 128 else 0))
            if i == 0:
                header, _ = GifImagePlugin.getheader(indexed, info={
                    **({} if once else {"loop": 0}), "background": 255,
                    "transparency": 255, "optimize": False})
                out.writelines(header)
            # Full frames and a transparent disposal background also clear the loop seam.
            out.writelines(GifImagePlugin.getdata(indexed, duration=delays[i], disposal=2,
                                                   transparency=255, include_color_table=i != 0))
        out.write(b";")


def save_video(frames, args, path, work):
    suffix = path.suffix.lower()
    if not shutil.which("ffmpeg"):
        raise ValueError("video export needs ffmpeg on PATH")
    if args.apple and not shutil.which("avconvert"):
        raise ValueError("Apple HEVC with alpha needs macOS avconvert")
    codecs = {
        ".webm": ["libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", "-lossless", "1"],
        ".mov": ["prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"],
        ".mp4": ["libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
    }
    w, h = frames[0].size
    if suffix in {".mp4", ".webm"} and (w % 2 or h % 2):
        raise ValueError("set an even --size for 4:2:0 video")
    encoded = work / "intermediate.mov" if args.apple else path
    args_ff = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
               "-pixel_format", "rgba", "-video_size", f"{w}x{h}", "-framerate", str(args.fps),
               "-i", "pipe:0", "-an", "-c:v", *codecs[suffix], str(encoded)]
    color = ImageColor.getrgb(args.matte or "#ffffff")
    with subprocess.Popen(args_ff, stdin=subprocess.PIPE) as encoder:
        with encoder.stdin as stream:
            for frame in frames:
                if suffix == ".mp4":
                    frame = Image.alpha_composite(Image.new("RGBA", frame.size, color), frame)
                stream.write(frame.tobytes())
        if encoder.wait():
            raise ValueError("ffmpeg failed to encode the video")
    if args.apple:
        subprocess.run(["avconvert", "--source", str(encoded), "--preset",
                        "PresetHEVCHighestQualityWithAlpha", "--output", str(path)], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="single image, sheet, or folder of numbered PNG frames")
    p.add_argument("output", type=Path, help="new .gif/.apng/.webp/.webm/.mov/.mp4 file")
    p.add_argument("--grid", type=dimensions, metavar="COLSxROWS")
    p.add_argument("--poses", help="ordered 1-based frame numbers; repeat numbers to hold poses")
    p.add_argument("--size", type=dimensions, help="contain and pad to WIDTHxHEIGHT")
    p.add_argument("--fps", type=int, default=12)
    p.add_argument("--float-frames", type=int, help="make a seamless vertical float from one cutout")
    p.add_argument("--require-alpha", action="store_true", help="reject opaque input")
    p.add_argument("--once", action="store_true", help="play GIF/APNG/WebP once")
    p.add_argument("--apple", action="store_true", help="encode HEVC with alpha in .mov on macOS")
    p.add_argument("--matte", help="background color for opaque MP4, default white")
    args = p.parse_args()
    suffix = args.output.suffix.lower()
    if suffix not in {".gif", ".apng", ".webp", ".webm", ".mov", ".mp4"}:
        p.error("unsupported output extension")
    if args.output.exists() or args.source.resolve() == args.output.resolve():
        p.error("destination exists; choose a new name to protect the original")
    if not 1 <= args.fps <= 50:
        p.error("--fps must be 1 through 50")
    if args.once and suffix not in {".gif", ".apng", ".webp"}:
        p.error("video repeat behavior is controlled by the player")
    if args.apple and suffix != ".mov":
        p.error("--apple requires a .mov destination")
    if args.matte and suffix != ".mp4" or args.require_alpha and suffix == ".mp4":
        p.error("use --matte for opaque MP4; use --require-alpha with a transparent format")
    try:
        frames = prepare(args)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
            work = Path(temp)
            path = work / ("animation" + suffix)
            tick = 10 if suffix == ".gif" else 1
            times = [tick * round(i*1000/(args.fps*tick)) for i in range(len(frames)+1)]
            delays = [b-a for a, b in zip(times, times[1:])]
            if suffix == ".gif":
                save_gif(frames, delays, path, args.once)
            elif suffix in {".apng", ".webp"}:
                options = {"lossless": True} if suffix == ".webp" else {"disposal": 0, "blend": 0}
                frames[0].save(path, format="WEBP" if suffix == ".webp" else "PNG",
                               save_all=True, append_images=frames[1:], duration=delays, loop=1 if args.once else 0, **options)
            else:
                save_video(frames, args, path, work)
            # Reserve the name exclusively immediately before replacing it with the completed file.
            with args.output.open("xb"):
                pass
            try:
                path.replace(args.output)
            except OSError:
                args.output.unlink()
                raise
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        p.exit(1, f"export failed: {error}\n")
    print(f"{args.output}  {frames[0].size[0]}x{frames[0].size[1]}  "
          f"{len(frames)/args.fps:.3f}s  {args.fps} fps")


if __name__ == "__main__":
    main()

