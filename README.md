# AI 视频自动剪辑、配音与剪映草稿自动化工具 v2.0

这是一个专为自媒体视频创作者、教程制作人员打造的**一键式视频自动剪辑、语音合成与剪映（CapCut）草稿工程自动构建系统**。

它能够通过本地大模型或多模态 AI (Gemini) 智能分析录屏动作、自动撰写台词剧本、执行智能粗剪（裁剪静止无操作片段），并发进行配音和字幕对齐，直接为您的视频绘制 4K 超清章节进度条，并一键生成完全包含音视频轨道、转场与特效的剪映专业版草稿。

---

## 🌟 核心功能特性

### 1. 🎬 双阶段 AI 智能导演（Double-Pass AI Director）
*   **动作理解**：利用 Gemini 多模态模型自动观看您的原始录屏，分析其中的关键操作步骤。
*   **脚本撰写**：智能匹配操作画面，自动生成专业且口语化的教程旁白（台词）剧本，并拟定出贴合视频主题的项目名称。
*   **元数据映射**：将项目名称作为注释（`# name: xxx`）写入剧本，保证后续流程的命名一致性。

### 2. ⚡ 智能音画局部同步与粗剪
*   **静止画面裁剪**：自动识别录屏中由于等待、加载导致的画面静止无操作片段，进行智能裁剪。
*   **音画变速对齐**：根据生成的配音时长，自动对对应区间的视频进行变速拉伸或定格画面（支持主讲肖像占位），完美做到“话停画停，话动画动”。
*   **并发语音合成**：采用多线程并发调用 Edge-TTS 生成高音质配音及字幕，极速完成编译。

### 3. 📊 4K 章节进度条（Chapter Progress Bar）
*   **章节底色封装**：复刻开源项目 `serenawangCU/chapter-progress-bar` 的默认章节样式，呈现高端米色底纹与褐色播放进度指示。
*   **居中文字渲染**：章节名称在进度条内完美水平和垂直居中，字号增大至 20px（移动端友好）。
*   **2.0x 4K 升阶绿幕贴片**：在绿幕模式下，进度条将直接渲染为 **`3840x2160` (4K)** 分辨率，使导入剪映色度抠像/滤色后无绿边，文字清晰锐利。

### 4. 🎛️ 剪映（CapCut）草稿一键生成（免解密单向写入）
*   **纯文本 JSON 重构**：避开新版剪映草稿加密的限制，单向重构生成标准的未加密 `draft_content.json` 写入草稿文件夹，剪映可直接免红字正常载入！
*   **多轨道自包含**：自动建立视频轨、背景音乐轨、配音轨、字幕轨、绿幕进度条轨，并将所有素材自动拷贝至草稿 assets 目录下，实现 100% 独立的工程。
*   **智能转场与特效（资源双重解析）**：
    *   **剧本级配置**：支持在分段括号内写明 `transition="闪白"` 或 `effect="全息扫描"`。
    *   **双层解析**：优先从 `pyJianYingDraft` 内置的数百个常用转场、特效中解析名称，若不存在则自动扫描用户本地剪映的 SQLite 资产数据库（如 `download_effect.db`）进行模糊查询匹配，打破硬编码 ID 限制。

### 5. 💻 现代暗黑科技交互 Web 终端 (Web GUI Console)
*   **玻璃拟态 (Glassmorphism) UI**：采用现代化渐变霓虹发光与磨砂玻璃卡片视觉设计，极具科技质感。
*   **系统级原生文件浏览器**：点击“浏览”可直接调起 Windows 系统文件选择框，免去手动复制路径的烦恼。
*   **实时终端日志流**：后台执行的 Python 剪辑管道日志实时同步滚动输出在网页终端框内。
*   **可视化配置面板**：可在线实时修改 config 并即时保存。

---

## 🛠️ 项目目录结构

```text
自动剪辑skill/
├── main.py                 # 自动剪辑与配音主入口脚本
├── web_gui.py              # Flask Web 交互后台
├── requirements.txt        # 依赖包列表
├── config.yaml             # 系统全局配置（包括字幕、进度条、API Key 样式）
├── utils/
│   ├── gemini_helper.py    # Gemini 闭环理解与脚本生成
│   ├── audio_helper.py     # 音频混音与 BGM 处理（支持本地缓存自愈）
│   ├── video_helper.py     # 视频切片、合并与 4K 章节进度条绘制
│   ├── jianying_helper.py  # 剪映 Pro 草稿工程 JSON 重构与路径映射
│   ├── tts_helper.py       # 字幕切分、对齐与 edge-tts / 声音克隆
│   └── resource_helper.py  # 动态检索 SQLite 与 pyJianYingDraft 特效解析 (NEW)
├── templates/
│   └── index.html          # Web 端暗黑控制面板
├── projects/               # 各项目成品及临时文件归类归档文件夹 (防覆盖)
└── jianying_drafts/        # 导出的剪映草稿工程 (以项目名命名)
```

---

## 🚀 快速上手指南

### 1. 安装环境依赖
请确保本地安装了 Python 3.10+ 环境。在项目根目录下执行以下命令安装依赖：
```bash
pip install -r requirements.txt
```
*(注：FFmpeg 会由 `imageio-ffmpeg` 自包含提供，无需手动配置环境变量)*

### 2. 填写 API Key 配置
打开 `config.yaml` 配置文件，根据提示填入您的 Gemini API Key：
```yaml
gemini:
  api_key: "您的GEMINI_API_KEY"
  model: "gemini-flash-lite-latest"
```
若需开启声音克隆服务（如 Fish Audio），可以配置 `voice_cloning`：
```yaml
voice_cloning:
  enabled: false # 默认关闭，测试时建议保持 false 以使用高速 Edge-TTS
  provider: "fishaudio"
  api_key: "您的FISHAUDIO_API_KEY"
  reference_audio: "自己的音色.MP3"
```

### 3. 运行 Web 可视化面板
在终端中执行：
```bash
python web_gui.py
```
程序会自动调起您的默认浏览器并打开控制台页面 `http://127.0.0.1:5000`。
*   在页面中点击**“选择视频”**、**“选择背景音乐”**等，选好后，点击**“开始智能导演与自动剪辑”**。
*   观察终端日志，待任务成功后，前往提示路径双击打开剪映草稿即可。

### 4. 命令行 CLI 模式
若需直接在命令行运行，可以使用以下参数：
```bash
# 全功能模式（智能分析 + 配音 + 剪辑 + 导出剪映工程）
python main.py --video recording.mp4 --bgm bgm.mp3 --avatar "站位/站位 (2).png"

# 仅拼接模式（若您已手动修改过 script.txt，且不想重新调大模型）
python main.py --video recording.mp4 --script script.txt
```

---

## 📝 剧本脚本语法参考 (`script.txt`)

系统会自动解析以下格式的剧本，每一段的括号内定义了对应的动作元数据，其后是配音文本：

```text
# name: 我的教程项目

[0:00 - 0:10, freeze=0.37, mode=avatar, title="福利背景", transition="闪白", effect="全息扫描"]
各位开源大神，大家好！今天为大家送上重磅福利，只要项目符合条件即可申请 ChatGPT Pro。

[0:11 - 0:18, freeze=0.73, mode=freeze, title="表单录入", transition="叠化", effect="幻影"]
进入申请页面后，按照提示填写你的 GitHub 链接和仓库名称。

[0:20 - 0:25, freeze=0.17, mode=freeze, title="提交申请", transition="运镜"]
最后点击页面底部的提交，静候 OpenAI 审核即可。
```

---

## 🤝 参与贡献
1. 本项目采用 **单向明文重构写入** 的方式解决剪映 6.0+ 版本草稿加密问题。
2. 特效、转场使用 `utils/resource_helper.py` 的解析逻辑，欢迎在此模块中补充更多的 SQLite 映射表。
