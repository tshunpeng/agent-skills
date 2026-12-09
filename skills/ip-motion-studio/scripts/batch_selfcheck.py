"""Offline regression test for action review, shared scenes and independent WeChat captions."""

import base64
import io
import re
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

SCRIPT = Path(__file__).with_name("batch.py")


def main():
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        project = work / "project"

        def run(*args, ok=True):
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(project), *map(str, args)],
                capture_output=True,
                text=True,
            )
            assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
            return result.stdout

        def save(name, value):
            path = work / name
            path.write_text(json.dumps(value), encoding="utf-8")
            return path

        actions = [
            {"id": f"a{i}", "role": "A" if i % 2 else "B", "scenes": ["home", "welcome"]}
            for i in range(8)
        ]
        run("plan", save("plan.json", {"actions": actions}))
        for i, action in enumerate(actions):
            frames = []
            for x in (3, 10, 20):
                f = Image.new("RGBA", (48, 48))
                ImageDraw.Draw(f).ellipse((x, 4 + i, x + 17, 21 + i), fill=(30 * i, 100, 120, 255))
                frames.append(f)
            path = work / (action["id"] + ".png")
            frames[0].save(
                path, save_all=True, append_images=frames[1:], loop=1 if i == 1 else 0, duration=100
            )
            run("redo", action["id"], path)
            run("approve", action["id"], 1)
        run("redo", "a0", work / "a1.png")
        review = (project / "reviews/a0/v2.html").read_text()
        assert review.count("data:image/png;base64,") == 2
        for encoded in re.findall(r'data:image/png;base64,([^"]+)', review):
            with Image.open(io.BytesIO(base64.b64decode(encoded))) as im:
                assert im.info["loop"] == 0
        run("reject", "a0", 2)
        run("redo", "a0", work / "a2.png")
        run("approve", "a0", 2, ok=False)

        def state():
            return json.loads(run("status", "--role", "B", "--scene", "welcome", "--json"))[0]

        assert state()["approved"] == 1 and state()["candidate"] == 3
        icon = Image.new("RGBA", (48, 48))
        ImageDraw.Draw(icon).ellipse((8, 8, 40, 40), fill="orange")
        icon.save(work / "icon.png")
        Image.new("RGB", (80, 42), "teal").save(work / "banner.png")
        spec = {
            "title": "Test",
            "intro": "Album test",
            "copyright": "Test",
            "cover": "icon.png",
            "icon": "icon.png",
            "banner": "banner.png",
            "stickers": [{"action": a["id"], "word": a["id"]} for a in actions],
        }
        config = save("album.json", spec)
        run("wechat", config, work / "one")
        run("caption", "a0", "wechat", "--text", "Hi", "--position", "top")
        assert state()["wechat"] == "待更新"
        run("wechat", config, work / "two")
        with (
            zipfile.ZipFile(work / "one/微信投稿素材.zip") as a,
            zipfile.ZipFile(work / "two/微信投稿素材.zip") as b,
        ):
            gifs = [p for p in a.namelist() if p.endswith(".gif")]
            assert len(gifs) == 8 and b.testzip() is None
            assert [p for p in gifs if a.read(p) != b.read(p)] == ["投稿素材/表情图/01.gif"]
            for name in gifs:
                raw = b.read(name)
                with Image.open(io.BytesIO(raw)) as im:
                    assert (
                        im.size == (240, 240)
                        and im.n_frames > 1
                        and im.info["loop"] == 0
                        and len(raw) <= 512000
                    )
        run("approve", "a0", 3)
        assert state()["wechat"] == "待更新" and state()["approved"] == 3
        run(
            "wechat",
            save("invalid.json", dict(spec, stickers=spec["stickers"][:7])),
            work / "invalid",
            ok=False,
        )
        assert not (work / "invalid").exists()
    print(
        "OK: shared scenes, immutable review, stale approval, independent captions and validated WeChat archive"
    )


if __name__ == "__main__":
    main()
