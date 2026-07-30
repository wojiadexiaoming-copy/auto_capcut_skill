# AI Video Editor Agent Skill (MCP / OpenClaw 智能剪辑协议)

本规范定义了如何将《AI自动剪辑与智能导演工具》作为标准技能（Agent Tool / MCP Server）接入到外部 Agent 框架（如 OpenClaw、Claude Desktop、Trae、Kimi 等）。

通过装载此 Skill，Agent 能够使用全功能参数（如智能裁剪、声音克隆、进度条贴片、竖版快剪模版）对视频进行**全生命周期的一键剪辑、以及交互式的二次优化微调**。

---

## 1. 核心交互工作流 (Workflow)

Agent 在接收到用户的自然语言剪辑指令后，应当遵循以下标准的交互步骤：

```mermaid
sequenceDiagram
    autonumber
    actor User as 用户
    participant Agent as 智能 Agent (OpenClaw)
    participant Engine as 本地剪辑引擎 (MCP)

    User->>Agent: "帮我剪辑这个视频: C:\Users\...\video.mp4"
    Note over Agent: Agent 查询本 Skill 拥有的全功能配置项
    Agent-->>User: 追问："是否开启智能静止废片剪辑？需要克隆您的声音吗？画幅需要 9:16 竖版教程模式吗？"
    User->>Agent: "开启废片裁剪，启用声音克隆（自己音色.mp3），做成 9:16 竖屏模糊背景的快剪教程"
    Agent->>Engine: 【一键执行】调用 analyze_video (带全套参数) 进行智能分帧大纲生成
    Engine-->>Agent: 返回生成的剧本框架 (script.txt) 和关键帧资产
    Note over Agent: Agent 理解画面内容，结合教程模板精修台词与布局控制
    Agent->>Engine: 【开始合成】调用 compile_video 生成成品视频与剪映草稿
    Engine-->>Agent: 合成成功，生成成品视频与剪映工程
    Agent-->>User: "视频剪好啦！"
    User->>Agent: 二次优化：“第一段口播再说快一点，把 Gemini 换成 ChatGPT”
    Agent->>Engine: 【二次优化】调用 optimize_video_script 自动修改剧本并重剪
    Engine-->>Agent: 重新渲染完成
    Agent-->>User: "优化版视频已生成，您可以打开剪映微调！"
```

---

## 2. 工具定义与 JSON Schema (MCP 接口)

本服务在启动时若带有 `--mcp-mode` 参数，将暴露以下三个核心工具：

### 🛠️ 1. `analyze_video` (智能分帧与首轮视频分析)
* **描述**：分析视频并自动提取运动关键帧与动作描述，生成首版旁白与剧本大纲结构。
* **输入参数 (Properties)**：
  * `video_path` (string, 必填): 视频绝对路径。
  * `project_name` (string, 必填): 项目唯一名称（将在剪映草稿夹中创建对应项目）。
  * `video_mode` (string, `long` 或 `short`): `short` 为竖版快剪教程模版，`long` 为常规长视频。
  * `aspect_ratio` (string, `16:9` 或 `9:16`): 输出比例，9:16 适用于抖音/视频号竖屏。
  * `layout_style` (string, `fit_blur`、`fill` 或 `fit_black`): 竖屏填充样式，`fit_blur` 为模糊填充背板。
  * `smart_trim` (string, `true` 或 `false`): 是否开启静止废片自动裁剪。
  * `smart_trim_duration` (number): 静止画面判定时长上限。
  * `smart_trim_threshold` (number): 静止画面运动灰度变化阈值。
  * `progress_bar_enabled` (string, `true` 或 `false`): 是否添加章节绿幕进度条。
  * `progress_bar_type` (string, `chapter` 或 `classic`): 进度条类型。
  * `progress_bar_pos` (string, `top` 或 `bottom`): 进度条位置。
  * `voice_cloning_enabled` (string, `true` 或 `false`): 是否启用声音克隆。
  * `voice_cloning_provider` (string): 声音克隆提供商，如 `fishaudio`。
  * `voice_cloning_key` (string): 克隆 API Key。
  * `voice_cloning_id` (string): 声音克隆 ID。
  * `voice_cloning_ref` (string): 本地参考音频（如 `自己的音色.MP3`）。
  * `subtitle_style` (string, `stroke`、`capsule`、`classic`): 字幕底框类型。
  * `subtitle_font_size` (integer): 字幕字号。

---

### 🛠️ 2. `compile_video` (全流程音画同步合成)
* **描述**：根据修改确定的 `script.txt` 剧本进行旁白语音合成、字幕对齐、音视频拼接混音，并自动导出剪映草稿。
* **输入参数**：
  * `video_path` (string, 必填)
  * `project_name` (string, 必填)
  * `script_path` (string, 必填): 剧本文件 (`script.txt`) 路径。
  * `bgm_path` (string): 背景音乐 `.mp3` 路径。
  * *(支持上述 `analyze_video` 中定义的所有扩展控制项)*

---

### 🛠️ 3. `optimize_video_script` (已生成视频的二次优化反馈)
* **描述**：当成品视频生成后，针对用户提出的二次微调要求，自动调起大模型微调会话，重写剧本并自动重新渲染成品。
* **输入参数**：
  * `project_name` (string, 必填): 已存在的项目名称。
  * `feedback` (string, 必填): 用户的二次修改反馈意见（如：“第三段解说词语速调快，画面加上叠化转场”）。
  * `video_path` (string): 原始视频路径，留空将自动使用原项目资产。

---

## 3. CLI 终端集成支持

在不启用 MCP 协议的情况下，外部 Agent 同样可以通过直接调用 `main.py` CLI 命令行参数运行：

```bash
# 一键端到端进行【竖屏快剪+智能废片裁剪+声音克隆】剪辑
python main.py \
  --video "C:/Users/YouTube/Desktop/my_tutorial.mp4" \
  --project-name "my_agent_cut" \
  --video-mode "short" \
  --aspect-ratio "9:16" \
  --layout-style "fit_blur" \
  --smart-trim "true" \
  --voice-cloning-enabled "true" \
  --voice-cloning-ref "自己的音色.MP3" \
  --progress-bar-enabled "true" \
  --progress-bar-type "chapter" \
  --progress-bar-pos "top"
```
