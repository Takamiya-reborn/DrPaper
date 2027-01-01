# DrPaper 发行版用户手册（@drpaper/master）

本手册面向拿到打包版 `drpaper.exe`、但没有 Python 和 uv 环境的 Windows 用户。发行版不需要安装 Python，也不需要执行 `uv sync`；接入 CherryStudio 等 MCP 客户端后即可使用。

## 1. 放置程序

发行版是**单个 exe**：把 `drpaper.exe` 放到一个有写入权限的目录即可，例如：

```text
D:\Apps\DrPaper\
  drpaper.exe
```

建议不要把程序放在 `C:\Program Files\` 等需要管理员权限的目录中，因为程序默认会在 exe 同级创建配置文件（`.env`）、用户资源目录（`skills/`、`workflows/`、`sources.yaml` 等）和工作区（`.drpaper/`、`.output/`）。

注意：程序启动时需要先解包运行时文件，首次接入后**等待几秒**才能就绪属正常现象；部分杀毒软件可能对 PyInstaller 单文件程序误报，添加信任即可。

## 2. 配置内部模型接口（.env）

`@drpaper/master` 里有四类工作由**内部模型**完成，与你在聊天界面使用的宿主模型无关：

- 写作子代理逐节撰写正文（质量核心）
- 调研子代理与审校子代理
- 中文课题 → 英文检索词的改写
- 指标抽取与语言质量判分

因此首次使用前需要配置一个 API 接口：在 exe 同级新建一个名为 `.env` 的纯文本文件（注意不是 `.env.txt`），填入：

```dotenv
CURRENT_MODEL=你的模型名称
OPENAI_API_KEY=你的_API_Key
```

支持 OpenAI 兼容接口和 Anthropic 原生接口，两者填其一即可；第三方兼容服务再加一行 `OPENAI_BASE_URL=接口根地址`。没配 `.env` 时工具调用会返回配置错误提示，按提示补齐即可，不影响其他已接入的服务器。

## 3. 接入 MCP 客户端

以 CherryStudio 为例，在 MCP 服务器设置中添加（JSON 中路径写 `/` 或转义的 `\\`）：

```json
{
  "mcpServers": {
    "@drpaper/master": {
      "command": "<drpaper.exe 的路径>"
    }
  }
}
```

保存后确认 `@drpaper/master` 显示已连接（绿色/启用状态）。

附属的 Office 文件工具 `@drpaper/offibot`（Word / Excel / PPT）有自己的接入配置，见 [Offibot 仓库](https://github.com/Takamiya-reborn/Offibot)。接入后可把论文全文排版成 docx、把 PPT 大纲做成幻灯片；不装它也能用检索、起草、诊断、查新等纯文本能力，只是拿不到最终文档文件。

之后陆续加入的 `@drpaper/*` 工具沿用同一注册约定，`@drpaper/master` 是工具组的主服务。

## 4. 怎么用

接入后直接用自然语言对话即可，示例：

- **起草论文**：`研究方向是大语言模型，课题是"检索增强生成缓解大模型幻觉"，正文 5000 字左右`——工具组会先检索真实文献、给出提纲请你确认，确认后逐节撰写；期间你的对话模型会把进度和提纲展示给你
- **诊断/润色**：`帮我看看这段引言有什么问题`（附上文字）
- **查新**：`这个课题有没有人做过`
- **成稿排版**：起草完成后说 `用 Offibot 把论文排成 Word，再生成答辩 PPT`
- **重新开始**：`放弃当前论文，重新开一篇`

> 检索与调研过程每次都是真实调用 arXiv / OpenAlex / Semantic Scholar，耐心等待是正常现象；建议给内部模型选一个能力较强的型号（写作质量由它决定）。

## 5. 工作区与产出文件

所有落盘文件都在工作区里（默认 exe 同级；客户端启动目录不可控时，可在客户端配置里给 `@drpaper/master` 加环境变量 `DRPAPER_WORKSPACE` 指定工作区根目录）：

| 路径                                  | 内容                                                         |
| ------------------------------------- | ------------------------------------------------------------ |
| `.output/references.json`             | 当前论文的文献库（编号、标题、作者、DOI 等完整元数据）       |
| `.output/<论文题目>/eval.json`        | 质量评分卡（五项任务得分与基线差值）                         |
| `.output/<论文题目>/ppt_outline.json` | 结构化 PPT 大纲（交给 Offibot 制作幻灯片）                   |
| `.drpaper/session.json`               | 会话快照：exe 重启后自动恢复未完成草稿，发送「继续」即可接续 |

## 6. 自定义资源

全部可选，无需重新打包：

| 资源                          | 位置（exe 同级） | 作用                                                                       |
| ----------------------------- | ---------------- | -------------------------------------------------------------------------- |
| `sources.yaml`                | exe 同级         | 增删检索源、调整分层与预算；挂载自己的本地文献库（BibTeX / RIS / JSONL）   |
| `eval.yaml` / `baseline.yaml` | exe 同级         | 调整评分权重与阈值；回填自己的基线分数                                     |
| `skills/`                     | exe 同级         | 自定义技能：`skills/<名称>/SKILL.md`（frontmatter 含 name 与 description） |
| `workflows/`                  | exe 同级         | 自定义起草流程：`workflows/<名称>/WORKFLOW.md` + `stages/` 阶段文档        |

## 7. 常见问题

**Q：工具调用报「配置错误：未检测到 API 密钥」？**
`.env` 没放对位置或没填：必须与 `drpaper.exe` 同目录，且包含 `CURRENT_MODEL` 与至少一个 API 密钥。

**Q：连接成功但调用工具很慢？**
单文件 exe 每次启动要解压运行时（数秒）；之后首次工具调用还要装配检索源。属正常现象。

**Q：正文里的†数值是什么？**
是工具基于文献统计给出的**预期参考区间**，不是实验结果——论文定稿前必须替换为你自己的实测数据，直接保留属于学术造假（详见 README 的「数据必须替换」一节）。

**Q：怎么彻底重开一篇论文？**
对话里说「重置会话/重新开始」即可（会触发 reset_session）；或删除工作区里的 `.drpaper/session.json` 后重启客户端。
