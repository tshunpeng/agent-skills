"""Track character actions, review immutable revisions and export approved deliveries."""

import argparse
import html
import os
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from PIL import ImageColor

import delivery
from animate import dimensions


SCHEMA = """
CREATE TABLE IF NOT EXISTS action (
    id TEXT PRIMARY KEY, role TEXT NOT NULL, scenes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revision (
    action TEXT REFERENCES action(id), n INTEGER, state TEXT NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY(action,n)
);
CREATE UNIQUE INDEX IF NOT EXISTS single_pending ON revision(action) WHERE state='pending';
CREATE UNIQUE INDEX IF NOT EXISTS single_approved ON revision(action) WHERE state='approved';
CREATE TABLE IF NOT EXISTS sticker_cache (key TEXT PRIMARY KEY, gif BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS variant (
    action TEXT REFERENCES action(id), target TEXT, style TEXT NOT NULL DEFAULT '{}',
    sent_n INTEGER, sent_style TEXT, artifact TEXT, PRIMARY KEY(action,target)
);
"""


def clean(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError("名称和场景须为非空可见文字")
    return value.strip()


def load_plan(db, path):
    items = json.loads(path.read_text(encoding="utf-8"))["actions"]
    seen = set()
    if not isinstance(items, list) or not items:
        raise ValueError("actions 需要非空数组")
    for item in items:
        key = item["id"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", key) or key in seen:
            raise ValueError(f"无效或重复动作 ID: {key}")
        seen.add(key)
        scenes = item["scenes"]
        if not isinstance(scenes, list) or not scenes:
            raise ValueError("每个动作至少绑定一个场景")
        scenes = list(dict.fromkeys(clean(s) for s in scenes))
        role = clean(item["role"])
        old = db.execute("SELECT role FROM action WHERE id=?", (key,)).fetchone()
        if old and old[0] != role:
            raise ValueError(f"{key} 已属于 {old[0]}；新角色请用新的动作 ID")
        db.execute(
            "INSERT INTO action VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET scenes=excluded.scenes",
            (key, role, json.dumps(scenes, ensure_ascii=False)),
        )
    return f"已登记 {len(seen)} 个动作"


def version(db, key, state):
    return db.execute("SELECT n,data FROM revision WHERE action=? AND state=?", (key, state)).fetchone()


def show_status(db, args):
    rows = []
    for action in db.execute("SELECT * FROM action ORDER BY role,id"):
        key, role, scenes = action
        if args.role and args.role != role:
            continue
        versions = dict(
            db.execute(
                "SELECT state,n FROM revision WHERE action=? AND state IN ('approved','pending')",
                (key,),
            )
        )
        accepted, candidate = versions.get("approved"), versions.get("pending")
        latest = db.execute(
            "SELECT state FROM revision WHERE action=? ORDER BY n DESC LIMIT 1", (key,)
        ).fetchone()
        if candidate:
            state = "待验收"
        elif latest and latest[0] == "rejected":
            state = "已退回，沿用已验收版" if accepted else "待重做"
        else:
            state = "已验收" if accepted else "待制作"
        targets = {}
        for target in ("app", "wechat"):
            row = db.execute(
                "SELECT style,sent_n,sent_style,artifact FROM variant WHERE action=? AND target=?",
                (key, target),
            ).fetchone()
            targets[target] = "待导出"
            if row and row[1] is not None:
                targets[target] = (
                    "已导出"
                    if (row[1] == accepted and row[0] == row[2] and Path(row[3]).is_file())
                    else "待更新"
                )
        for scene in json.loads(scenes):
            if not args.scene or args.scene == scene:
                rows.append(
                    dict(
                        role=role,
                        scene=scene,
                        action=key,
                        status=state,
                        approved=accepted,
                        candidate=candidate,
                        **targets,
                    )
                )
    rows.sort(key=lambda r: (r[args.group], r["action"], r["scene"]))
    if args.html:
        heads = ["角色", "场景", "动作", "验收", "采用版", "候选版", "App", "微信"]
        content = [
            "<!doctype html><html lang=zh-CN><meta charset=utf-8><title>动作验收清单</title>",
            "<style>body{font:16px system-ui;margin:4vw}table{border-collapse:collapse}th,td{padding:.6em;border-bottom:1px solid #ddd;text-align:left}</style>",
            "<h1>动作验收清单</h1><table><tr>" + "".join("<th>" + h + "</th>" for h in heads) + "</tr>",
        ]
        previous = None
        for row in rows:
            group_name = row[args.group]
            if previous != group_name:
                content.append('<tr><th colspan="8">' + html.escape(group_name) + "</th></tr>")
                previous = group_name
            cells = [
                html.escape(str(row[k] if row[k] is not None else "—"))
                for k in ("role", "scene", "action", "status", "approved", "candidate", "app", "wechat")
            ]
            if row["candidate"]:
                review = args.project / "reviews" / row["action"] / f"v{row['candidate']}.html"
                link = html.escape(
                    Path(os.path.relpath(review, args.html.absolute().parent)).as_posix(), quote=True
                )
                cells[5] = f'<a href="{link}">v{cells[5]} 对比</a>'
            content.append("<tr>" + "".join("<td>" + cell + "</td>" for cell in cells) + "</tr>")
        args.html.parent.mkdir(parents=True, exist_ok=True)
        with args.html.open("x", encoding="utf-8") as out:
            out.write("".join(content) + "</table></html>")
        return args.html
    if args.json:
        return json.dumps(rows, ensure_ascii=False, indent=2)
    output = []
    last = None
    for row in rows:
        group = row[args.group]
        if group != last:
            output.append(f"\n{group}")
            last = group
        output.append(
            "{role} / {scene} · {action} · {status}（采用 {approved}，候选 {candidate}） · App {app} / 微信 {wechat}".format(
                **{
                    k: ("v" + str(v) if v else "—") if k in {"approved", "candidate"} else v
                    for k, v in row.items()
                }
            )
        )
    return "\n".join(output).strip() or "没有匹配动作"


def submit(db, root, key, source):
    data = source.read_bytes()
    delivery.decode(data)
    old = version(db, key, "approved")
    pending = version(db, key, "pending")
    if pending and pending[1] == data:
        number = pending[0]
    else:
        if old and old[1] == data:
            raise ValueError("候选与已采用的文件完全相同")
        number = db.execute(
            "SELECT coalesce(max(n),0)+1 FROM revision WHERE action=?", (key,)
        ).fetchone()[0]
        db.execute("UPDATE revision SET state='superseded' WHERE action=? AND state='pending'", (key,))
        db.execute("INSERT INTO revision VALUES(?,?,'pending',?)", (key, number, data))
    cards = []
    if old:
        cards.append((f"当前采用 v{old[0]}", delivery.master_uri(old[1])))
    cards.append((f"待验收 v{number}", delivery.master_uri(data)))
    role, scenes = db.execute("SELECT role,scenes FROM action WHERE id=?", (key,)).fetchone()
    path = root / "reviews" / key / f"v{number}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(
        delivery.page(f"{role} · {key} · {' / '.join(json.loads(scenes))}", cards), encoding="utf-8"
    )
    temp.replace(path)
    return f"候选 v{number} 待验收 · {path}"


def decide(db, key, number, approve):
    current = db.execute("SELECT n FROM revision WHERE action=? AND state='pending'", (key,)).fetchone()
    if not current or current[0] != number:
        raise ValueError("指定版本不是当前候选，请重新查看清单")
    if approve:
        db.execute("UPDATE revision SET state='previous' WHERE action=? AND state='approved'", (key,))
    db.execute(
        "UPDATE revision SET state=? WHERE action=? AND n=?",
        ("approved" if approve else "rejected", key, number),
    )
    return f"{key} v{number} " + ("已采用" if approve else "已退回")


def style_for(db, key, target):
    row = db.execute("SELECT style FROM variant WHERE action=? AND target=?", (key, target)).fetchone()
    return json.loads(row[0]) if row else {}


def caption(db, key, args):
    style = style_for(db, key, args.target)
    for name in ("text", "position", "size", "color", "outline", "font"):
        value = getattr(args, name)
        if value is not None:
            style[name] = value
    if not 5 <= style.get("size", 28) <= 240:
        raise ValueError("字号范围为 5–240 像素")
    for k in ("color", "outline"):
        if k in style:
            ImageColor.getrgb(style[k])
    if style.get("font"):
        style["font"] = str(Path(style["font"]).resolve(strict=True))
    if style.get("text"):
        clean(style["text"])
        delivery.font_for(style)
    db.execute(
        "INSERT INTO variant(action,target,style) VALUES(?,?,?) ON CONFLICT(action,target) DO UPDATE SET style=excluded.style",
        (key, args.target, json.dumps(style, ensure_ascii=False, sort_keys=True)),
    )
    return f"{key} / {args.target} 配字已保存"


def accepted(db, key, target):
    row = version(db, key, "approved")
    if not row:
        raise ValueError(f"{key} 尚无已验收的版本")
    return row[1], style_for(db, key, target), row[0]


def mark_export(db, key, target, path):
    rev = db.execute("SELECT n FROM revision WHERE action=? AND state='approved'", (key,)).fetchone()[0]
    db.execute("INSERT OR IGNORE INTO variant(action,target) VALUES(?,?)", (key, target))
    db.execute(
        "UPDATE variant SET sent_n=?,sent_style=style,artifact=? WHERE action=? AND target=?",
        (rev, str(path.resolve()), key, target),
    )


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan").add_argument("file", type=Path)
    s = sub.add_parser("status")
    s.add_argument("--group", choices=["role", "scene"], default="role")
    s.add_argument("--role")
    s.add_argument("--scene")
    output = s.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--html", type=Path)
    s = sub.add_parser("redo")
    s.add_argument("action")
    s.add_argument("source", type=Path)
    for cmd in ("approve", "reject"):
        s = sub.add_parser(cmd)
        s.add_argument("action")
        s.add_argument("revision", type=int)
    s = sub.add_parser("caption")
    s.add_argument("action")
    s.add_argument("target", choices=["app", "wechat"])
    s.add_argument("--text")
    s.add_argument("--position", choices=["top", "bottom"])
    s.add_argument("--size", type=int)
    s.add_argument("--color")
    s.add_argument("--outline")
    s.add_argument("--font")
    s = sub.add_parser("app")
    s.add_argument("action")
    s.add_argument("output", type=Path)
    s.add_argument("--codec", choices=["prores", "hevc"], default="prores")
    s.add_argument("--size", type=dimensions)
    s.add_argument("--fps", type=int, default=30)
    s = sub.add_parser("wechat")
    s.add_argument("config", type=Path)
    s.add_argument("output", type=Path)
    return p


def main():
    a = parser().parse_args()
    root = a.project.resolve()
    dbpath = root / "motion.sqlite3"
    if a.cmd == "plan":
        root.mkdir(parents=True, exist_ok=True)
    elif not dbpath.is_file():
        raise ValueError("项目尚未建清单，请先运行 plan")
    with closing(sqlite3.connect(dbpath, timeout=60)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        if a.cmd == "plan":
            db.executescript(SCHEMA)
        if a.cmd != "status":
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("BEGIN")
        key = getattr(a, "action", None)
        if key and not db.execute("SELECT 1 FROM action WHERE id=?", (key,)).fetchone():
            raise ValueError(f"动作未登记: {key}")
        if a.cmd == "plan":
            result = load_plan(db, a.file)
        elif a.cmd == "status":
            result = show_status(db, a)
        elif a.cmd == "redo":
            result = submit(db, root, key, a.source)
        elif a.cmd in ("approve", "reject"):
            result = decide(db, key, a.revision, a.cmd == "approve")
        elif a.cmd == "caption":
            result = caption(db, key, a)
        elif a.cmd == "app":
            if a.output.suffix.lower() != ".mov" or not 1 <= a.fps <= 60:
                raise ValueError("App 透明动画使用 .mov，帧率 1–60")
            data, style, _ = accepted(db, key, "app")
            delivery.app(data, style, a.output, a.codec, a.size, a.fps)
            mark_export(db, key, "app", a.output)
            result = a.output
        else:
            actions = delivery.album(a.config, a.output, lambda k: accepted(db, k, "wechat"), db)
            for k in actions:
                mark_export(db, k, "wechat", a.output / "微信投稿素材.zip")
            result = a.output / "微信投稿素材.zip"
    print(result)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        sys.exit(f"batch: {exc}")
