# Agent Skills

这个仓库收集可独立安装的 Agent Skill。每个 Skill 都放在 `skills/` 下的独立目录中。

| Skill | 用途 |
| --- | --- |
| [IP 角色动图工坊](skills/ip-motion-studio/SKILL.md) | 上传角色图或描述一个新角色，制作循环 GIF、网页透明视频、Apple 透明视频和剪辑素材。 |

## 安装到 Codex

有 Node.js 的用户可以在终端运行以下命令，仅安装 IP 角色动图工坊到个人技能目录。

```sh
npx skills add tshunpeng/agent-skills --skill ip-motion-studio --agent codex --global
```

手动安装时，点击仓库的 **Code → Download ZIP** 并解压，把 `skills/ip-motion-studio` 文件夹复制到自己的 `~/.agents/skills/`。在 Windows 上，这个目录位于用户主目录下的 `.agents\skills`。

新开一个 Codex 对话试用：

> 用 $ip-motion-studio 把随包的水壶分镜做成眨眼的透明 GIF。

动图导出依赖 Python 和 Pillow，视频另需 FFmpeg。更多说明见[格式与依赖](skills/ip-motion-studio/references/export.md)。
