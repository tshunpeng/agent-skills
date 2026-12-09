# 批量验收、App 交付和微信表情专辑

以下命令从 Skill 根目录运行，`project` 是用户项目目录。把命令交给 Agent 执行也可以。已准备好的动图可直接登记为候选；有单张图、分镜或编号帧时，先按 SKILL.md 用 `animate.py` 输出不带字的透明 APNG。首次接入既有 App 时，保留旧包实际采用的母版，再做新动作。

## 1. 建清单并查看两个维度

在 `actions.json` 中登记稳定的动作 ID、角色和使用它的场景。一个动作被两个页面复用时写两个场景。一个场景也可以出现多个角色。

```json
{"actions":[
  {"id":"kettle-blink","role":"水壶","scenes":["首页","欢迎页"]},
  {"id":"leaf-wave","role":"小叶","scenes":["欢迎页"]}
]}
```

```sh
python3 scripts/batch.py project plan actions.json
python3 scripts/batch.py project status --group role
python3 scripts/batch.py project status --group scene --scene 欢迎页
python3 scripts/batch.py project status --role 水壶 --json
python3 scripts/batch.py project status --group scene --html review-board.html
```

清单中每行显示角色、场景、动作、已采用版本、待验收候选，以及 App 和微信上次导出的状态。再次运行 plan 可以新增动作或更新已有动作的场景。本项目的母版、版本、配字及验收决定保存在 `project/motion.sqlite3`，预览在 `project/reviews/`。将整个目录一起备份。

## 2. 只重做一个动作，先交付对比

```sh
python3 scripts/batch.py project redo kettle-blink blink-v1.apng
# 首次制作只有候选；用户同意采用 v1 后运行下一行
python3 scripts/batch.py project approve kettle-blink 1
python3 scripts/batch.py project redo kettle-blink blink-v2.apng
```

重做时只为这个动作生成独立的无字动画。运行 redo 后，把返回的 HTML 发给用户，指出改动和所有受影响的场景，停在待验收。页面并排循环播放当前采用版与候选版，支持深浅底。用户选定版本后运行 `approve kettle-blink 2` 或 `reject kettle-blink 2`。新候选替代旧候选，使用过期版本号会报错。已有通过版本仍可交付；通过新动作后，上次按旧版本导出的平台变为“待更新”。

## 3. 独立配字与 App 透明动画

```sh
python3 scripts/batch.py project caption kettle-blink wechat --text '收到' --position bottom --size 28 --color '#ffffff' --outline '#263238'
python3 scripts/batch.py project caption kettle-blink wechat --text '好呀'
python3 scripts/batch.py project app kettle-blink app/blink.mov --codec hevc --size 384x384 --fps 30
```

App 和微信各有一份配字。文本、字号、上/下位置、字色、描边色可以分别修改；只改一项就只传这一项，清空用 `--text ""`。脚本为文字预留一条独立区域，角色等比缩放。通过 `--font 路径` 选择本机有相应字形的字体；换机器时重新指定字体文件。导出前看实图确认字形。改微信配字后重新打包，不用重新生图或验收动作，App 文件照常可用。重打微信包时会复用母版和字样均未变化的已编码贴纸。

App 输出 MOV。默认 ProRes 4444，`--codec hevc` 走 macOS 的 avconvert，适合 Apple 播放组件。保留母版透明度，按指定视频帧率就近采样原来的时间轴。App 和微信都只取已采用版本。每次交付使用新的文件名或目录，旧交付可回溯。

## 4. 制作微信动态表情投稿包

准备 8–24 个不同动作的已验收版本，一张完整的透明封面、一张透明的聊天面板图标，以及一张无文字、有底色的横幅。为每个动作准备独立配字（可留空）和微信含义词。把以下示例中的动作和素材路径换成实际项目数据。素材路径相对于专辑 JSON。

```json
{
  "title":"水壶日常","intro":"小水壶的八种日常回应。","copyright":"创作团队",
  "cover":"art/cover.png","icon":"art/icon.png","banner":"art/banner.png",
  "stickers":[
    {"action":"kettle-blink","word":"收到"},{"action":"kettle-wave","word":"你好"},
    {"action":"kettle-cheer","word":"开心"},{"action":"kettle-nod","word":"好的"},
    {"action":"kettle-yawn","word":"困了"},{"action":"kettle-sleep","word":"晚安"},
    {"action":"kettle-thanks","word":"谢谢"},{"action":"kettle-hug","word":"抱抱"}
  ]
}
```

若启用赞赏，在 JSON 中添加 `"reward":{"text":"请水壶喝杯茶","guide":"art/guide.png","thanks":"art/thanks.png"}`。命令会处理赞赏引导图与致谢图。

```sh
python3 scripts/batch.py project wechat album.json deliveries/wechat-v1
```

输出包含 `预览.html`、`上架文案.txt`、`投稿素材/` 和 `微信投稿素材.zip`。GIF 为 240×240 无限循环，单张上限 500 KB。超限依次尝试减少色数、合并相邻帧时长并抽帧。封面为 240×240 透明 PNG；面板图标为 50×50 透明 PNG，限 100 KB；横幅为 750×400。可选赞赏素材为 750×560 和 750×750。按字段检查素材尺寸、大小和含义词，再打开成品检查配字、相似动作、循环和素材权利。实名登录微信后按字段上传并由投稿人确认提交。具体规格以[微信表情开放平台制作规范](https://sticker.weixin.qq.com/cgi-bin/mmemoticon-bin/readtemplate?t=guide/index.html#/makingSpecifications)为准。
