# 门店短视频混剪

门店素材一键混剪成竖屏带货/探店短视频，并提供可对外的付费混剪服务（HTTP API + Web 页面）。

全流程本地执行，不依赖付费剪辑 SaaS：文案（大模型）→ 配音（fish.audio 克隆音色 / EdgeTTS）→ 逐句字幕 → 按镜头取片段 → 转场拼接 → 混音 → 烧字幕出片。

> 本仓库分支 `2026-12-12` 是门店混剪的独立版本线，与主干的历史互不相干，可单独 clone 使用：
> `git clone -b 2026-12-12 https://github.com/wojiadexiaoming-copy/auto_capcut_skill.git mendian-mix`

## 能力

| 模块 | 说明 |
|---|---|
| 文案 | 兼容 OpenAI 协议的大模型（cucloud / deepseek / qwen / moonshot / 智谱 / openai），失败回退本地模板；输出 token 消耗可查 |
| 配音 | fish.audio 克隆音色（`s3-pro-free`）优先，失败自动降级 EdgeTTS；返回逐句时间轴 |
| 字幕 | 8 种 ASS 样式（白字/综艺黄/红字/色块/顶部/花字/青绿/打字机），按句切分、避免词内断行 |
| 取片 | 场景检测切镜头，只从完整镜头内部取段；结果按素材缓存，二次复用 |
| 转场 | 8 种 xfade 轮换，帧率/时间基/像素格式先归一化，失败自动回退 fade 保证出片 |
| 音频 | **原素材音轨一律丢弃**，成片只有新配音 + BGM；BGM sidechain 自动闪避；统一 -14 LUFS |
| 服务 | 零额外依赖的 `http.server` REST + 静态页；按元计费（预扣、失败退款、少出退差价） |
| 存储 | `local`（本地目录模拟）与 `dcloud`（DCloud 云存储，接口占位） |

## 目录

```
门店混剪/
├── 门店混剪.py           # 单条模式主脚本（文案→配音→字幕→取片段→转场→混音）
├── 批量混剪.py           # 片段池批量模式（一次出多条，速度快）
├── 字幕样式.py           # ASS 字幕样式与断行规则
├── 剪映草稿导出.py        # 导出剪映草稿（可选）
├── 服务版/               # 可对外服务
│   ├── server.py         # HTTP 服务 + REST API + 静态页
│   ├── task_manager.py   # 任务队列与状态机
│   ├── engine.py         # 调度上层混剪脚本
│   ├── llm.py            # 大模型文案
│   ├── tts.py            # fish.audio / EdgeTTS
│   ├── credits.py        # 余额与充值阶梯
│   ├── storage.py        # 存储抽象（local / dcloud）
│   ├── cli.py            # 命令行混剪
│   ├── 复测.py            # 固定素材一键复测
│   ├── config.example.json
│   └── web/index.html
├── 测试素材/固定集/        # 复测用固定素材（不入库）
└── 输出/                 # 成片（不入库）
```

## 快速开始

依赖：Python 3.8+、本机 `ffmpeg`/`ffprobe`（需含 `xfade`、`sidechaincompress`、`loudnorm`）、`pip install edge-tts`。

```bash
# 1) 单条：直接用本地素材 + 指定文案
python 门店混剪.py --src ./素材 --prompt "这家店的招牌真的绝了……" --out 输出/001.mp4

# 2) 命令行：大模型写文案 + fish 克隆配音，出 3 条并打印 token
cd 服务版
cp config.example.json config.json     # 然后填入 llm.api_key / fish.api_key
python cli.py --src ../素材 --count 3 --clips 4 --shop 街角咖啡

# 3) 起服务（默认 8765）
python 服务版/server.py
```

浏览器打开 `http://127.0.0.1:8765/` 即是用户端页面。

## 配置

`服务版/config.json` 含 API Key，**已在 `.gitignore` 中排除**，首次部署从模板复制：

```bash
cd 服务版 && cp config.example.json config.json
```

关键段：

| 段 | 作用 |
|---|---|
| `llm` | 大模型 Key / base_url / model，只在服务端 |
| `fish` | fish.audio Key 与克隆音色 ID |
| `mix` | 默认条数、字号样式、转场池、BGM、响度、并发 |
| `credits` | 单价、充值阶梯、管理员令牌 |
| `storage` | `local` 或 `dcloud` |
| `auth` | 公网访问令牌（留空不校验） |

## 固定素材复测

改完混剪逻辑必须跑这个，素材与文案固定，才能看出改动带来的差异：

```bash
cd 服务版 && python 复测.py
```

输出到 `输出/复测_MMDD_HHMM/`，三组：标准白字 / 黄字带 BGM / 快节奏转场。
每条成片的 `_manifest.json` 里 `items[].segments` 记录「哪条素材的第几秒」，可人工复核取片是否合理。

## 已知限制

- **画面语义靠素材**：脚本能避开镜头交界和糊帧，但判断不了「这帧是菜品还是招牌」。素材里若混入店招、路人、他人水印，仍可能被抽中，需人工筛素材。
- **素材自带文字**：`CLEAN` 表按文件名前缀定向裁边（`03_` 裁底部 32%、`05_` 裁顶部 24%）。终端用户上传的随机文件名不会命中，需改名或另配规则。
- **fish 无逐句时间戳**：字幕轴按标点 + 字数比例分摊，接近但不如 EdgeTTS 精确。

## 版本

- 当前分支：`2026-12-12`
- 该版本改动：原素材音轨彻底静音、BGM 自动闪避、响度归一 -14 LUFS、8 种转场轮换 + 失败回退、字幕放大与断行优化、场景检测取片、固定素材复测脚本。
