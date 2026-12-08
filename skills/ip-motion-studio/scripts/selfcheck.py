"""Run with the same Python as animate.py. Tests timing, transparency and safe input handling."""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

SCRIPT = Path(__file__).with_name("animate.py")


def run(*args, ok=True):
    result = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True)
    assert (result.returncode == 0) == ok, result.stderr.decode()


def main():
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        sheet = Image.new("RGBA", (64, 32))
        colors = ["white", "black"]
        expected = []
        for i, x in enumerate((3, 18)):
            pose = Image.new("RGBA", (32, 32))
            ImageDraw.Draw(pose).rectangle((x, 8, x+7, 18), fill=colors[i])
            pose.putpixel((x, 7), (215, 180, 145, 85))
            sheet.paste(pose, (32*i, 0))
            expected.append(pose)
        src = work / "two poses.png"
        sheet.save(src)
        for suffix in ("gif", "apng", "webp"):
            dst = work / ("two." + suffix)
            run(src, dst, "--grid", "2x1", "--poses", "1,2,1", "--fps", "12", "--require-alpha")
            with Image.open(dst) as animation:
                assert animation.n_frames == 3 and animation.info.get("loop") == 0
                for _ in range(3):
                    total = 0
                    for i, ref in enumerate((expected[0], expected[1], expected[0])):
                        animation.seek(i)
                        frame = animation.convert("RGBA")
                        alpha = ref.getchannel("A")
                        if suffix == "gif":
                            alpha = alpha.point(lambda a: 255 if a >= 128 else 0)
                        assert frame.getchannel("A").tobytes() == alpha.tobytes(), (suffix, i)
                        x = (3, 18, 3)[i]
                        assert frame.getpixel((x+2, 10)) == ref.getpixel((x+2, 10))
                        total += animation.info["duration"]
                    assert abs(total - 250) <= 1
            before = dst.read_bytes()
            run(src, dst, "--grid", "2x1", ok=False)
            assert dst.read_bytes() == before
        one = work / "cutout.png"
        expected[0].save(one)
        floating = work / "float.gif"
        run(one, floating, "--float-frames", "12", "--once")
        with Image.open(floating) as animation:
            assert animation.n_frames == 12 and "loop" not in animation.info
        opaque = work / "opaque.jpg"
        Image.new("RGB", (32, 32), "white").save(opaque)
        for source, options in ((opaque, ["--float-frames", "12"]), (src, ["--grid", "3x1"]),
                                (src, ["--grid", "2x1", "--poses", "3"])):
            rejected = work / "rejected.gif"
            run(source, rejected, *options, ok=False)
            assert not rejected.exists()
    print("OK: GIF/APNG/WebP round trips, three loops, floating, input and overwrite guards")


if __name__ == "__main__":
    main()

