# 门店混剪服务版（带网页 + 按元计费）

把命令行混剪脚本包成**带网页的服务**，串联完整业务链路：

> 素材上传云存储 → 下载到本地 → AI 写文案 → 混剪配音字幕 → 成片回传云存储

## 权限与计费模型（重要）

- **大模型 Key 只在 `config.json` 由服务方配置**，前端用户**看不到也改不了**——所有用户共用你配好的模型，费用你承担。
- **终端用户凭「用户码 + 余额」使用**：标价 **5 元/条**，按条扣费（`count × 5`），提交时预扣、失败全额退还、少出退差价。
- **充值多充多送**：充 50→5元/条，充100送25→4元/条，充300送150→3.3元/条，充500送500→2.5元/条，充1000送1500→2元/条，充2000送8000→**低至1元/条**（阶梯可在 `config.json` 改）。
- **管理员**（持有 `admin_token`）可建用户/充值/冻结/查所有用户。
- 用户可用自己的文案（`custom_text`）跳过 AI 调用。

## 三步跑起来（网页版）

1. 放素材：把门店视频复制到 `storage/incoming/`
2. 启动：双击 `启动服务.bat`（或 `python server.py`）
3. 打开 `http://127.0.0.1:8765`：先注册拿用户码 → 勾选素材 → 提交 → 右侧看进度和成片

## 命令行版（CLI）

不用开网页，直接在终端出片。和网页版共用同一份 `config.json`、同一个大模型、同一套渲染函数。

```bash
cd 服务版

# 用配置的大模型写文案 + fish.audio 克隆音色，出 3 条
python cli.py --src ../素材 --count 3 --shop "老街砂锅" --sells "砂锅虾球,柠檬冰茶" --style 综艺黄字

# 只看文案和 token 消耗，不渲染
python cli.py --src ../素材 --count 3 --shop "老街砂锅" --dry-run

# 临时用 EdgeTTS 而不是 fish
python cli.py --src ../素材 --count 3 --tts edge

# 自己给文案（跳过 AI，不消耗 token）
python cli.py --src ../素材 --text "这家店的虾球真的绝了……"
```

常用参数：`--clips 4`（每条用几段素材）、`--size 1080x1920`、`--trans 0.5`（转场秒）、`--seed 42`（片段选择可复现）、`--bgm 音乐.mp3 --bgm-vol 0.22`、`--lufs -14`、`--trans-pool fade,wipeleft,circleopen`。

**Token 消耗**：每次运行都会打印 `prompt / completion / total`，并写进输出目录的 `_manifest.json`。

## 声音与转场（重要）

- **原素材音轨一律丢弃**：切片阶段 `-an`，拼接阶段也只输出视频流，成片音轨只有「新配音 + BGM」两路，不会混进原素材的人声/环境声。
- **BGM 自动闪避（duck）**：配音一开口，BGM 通过 sidechain 压缩自动下压（`threshold=0.035 / ratio=8`），说完自动回升；结尾 2 秒淡出。
- **响度归一**：成片统一 `-14 LUFS / True Peak -1.5dB`，符合抖音、视频号投放标准，不再忽大忽小。
- **转场轮换**：每段换一种 xfade（fade / dissolve / fadeblack / wipeleft / slideup / circleopen / smoothleft / wipeup），片段先做 `format/settb/setsar/fps` 归一化，避免时间基不一致导致拼接失败；若某种转场不兼容会自动整条回退 fade 重试，保证一定出片。
- **素材自带原生文字/水印**：`CLEAN` 表按文件名前缀定向裁边（如 `05_` 裁顶部 24%、`03_` 裁底部 32%），避免和我们的字幕打架。

## 取片：按镜头挑，不瞎抽

- 先用 `fps=8 / 240 宽` 扫镜头切换点（`_scene_cuts`），再把素材切成若干「完整镜头」区间，只从**长度够的镜头内部**取段——不会取到两个镜头交界的糊帧，也基本避开整段落在店招/logo/外景上的情况。
- 检测结果按「路径 + 大小 + 修改时间」缓存在 `.cache/scene/`，同一素材第二次直接读缓存（首次扫一批 4K 素材约 30s，之后 0s）。
- 没检测到切换点（单镜头素材）时自动退回「跳过首尾 12% 再随机」。
- 每条成片的 `_manifest.json` 里 `items[].segments` 会记录每段来自**哪条素材的第几秒**，方便人工复核抽得好不好。

## 固定素材复测

```bash
python 复测.py
```

固定用 `../测试素材/固定集`（5 条，含 `03_` 底部原生字幕、`05_` 顶部原生文字两个裁切案例），固定一条通用文案，跑 3 组配置：

| 组 | 配置 | 看什么 |
|---|---|---|
| 01_标准白字 | 经典白字 / 0.5s / 8 种转场 | 基础观感、字幕大小位置 |
| 02_黄字带BGM | 综艺黄字 / 0.45s / BGM 0.3 | BGM 闪避是否自然 |
| 03_快节奏 | 红字醒目 / 0.28s / punch 转场 | 快切是否糊、转场是否出错 |

输出到 `../输出/复测_MMDD_HHMM/`。**改完混剪逻辑就跑这个**，素材和文案固定，才能看出改动带来的差异。

## 配音：fish.audio 克隆音色

- 配置在 `config.json` 的 `fish` 段：`api_key`、`voice_id`（克隆音色 ID）、`model`（默认 `s3-pro-free`）。
- fish 接口**不返回逐句时间戳**，`tts.py` 会按标点切句 + 字数比例分摊时长生成字幕轴，效果接近但不如 EdgeTTS 精确。
- fish 失败（额度/网络/Key 失效）会**自动降级 EdgeTTS**，保证能出片，CLI 会打印降级原因。
- `voice_id` 留空则用模型默认音色。

## 能力对照

| 需求 | 实现 |
|---|---|
| Key 只服务方配置、用户按元付费 | `credits.py` 余额系统 + `config.json` 的 `credits` 段；前端已移除 Key 输入框，`/api/config` 不返回任何 Key 信息 |
| 接入自己的 API Key | `llm.py` 只走服务端配置，当前为 cucloud 网关（aisp-auto-route），OpenAI 兼容接口可换 |
| 暴露端口给用户 | `server.py` 标准库 HTTP 服务，网页 + REST API；`部署说明.md` 有内网穿透/云服务器方案 |
| 云存储下载→混剪→回传 | `storage.py` 的 `StorageBackend` 接口 + 任务队列；本地目录模拟云存储已跑通 |
| 云函数/云存储先留位置 | `DCloudStorageBackend` 5 个 TODO 方法 + `云存储接口说明.md`，上线填实现不改主流程 |
| 可部署本地/云服务器 | 标准 Python + ffmpeg，无新增 Web 依赖 |
| 不开网页也能批量出片 | `cli.py`，复用同一套配置与渲染函数，打印 token 消耗 |
| 品牌口播音色 | `tts.py` 接 fish.audio 克隆音色（`s3-pro-free`），失败自动降级 EdgeTTS |

## 文件一览

```
服务版/
├── config.json          # 配置：端口/存储/LLM Key(服务端专属)/积分规则/令牌
├── server.py            # HTTP 服务 + REST API（含用户/管理员接口）
├── task_manager.py      # 任务队列、状态机、失败退款/少出退差价
├── engine.py            # 复用上层混剪脚本的封装
├── storage.py           # 存储抽象层（local 实现 + dcloud 占位）
├── llm.py               # 文案生成（服务端 Key，多 provider + 模板兜底 + token 统计）
├── tts.py               # 配音层：fish.audio 克隆音色（首选）+ EdgeTTS（兜底）
├── cli.py               # 命令行混剪（本地素材 + 大模型 + fish 配音）
├── credits.py           # 余额系统（用户码/余额(元)/扣减/退还/充值阶梯/管理员）
├── web/index.html       # 用户网页（用户码+余额、充值套餐表、选素材、进度、成片）
├── 启动服务.bat          # Windows 一键启动
├── 云存储接口说明.md      # DCloud 接口位置与伪代码
├── 部署说明.md           # 本地/穿透/云服务器部署
├── storage/incoming/    # 模拟云存储：放素材
├── storage/outgoing/    # 模拟云存储：出成片
└── logs/credits.json    # 用户与积分数据（重启不丢）
```

## API（给前端 / 云函数 / 第三方对接）

**普通用户**
- `GET  /api/config` — 公开配置（无 Key，仅样式/计费规则）
- `GET  /api/incoming` — 待混剪素材列表
- `POST /api/user/register` — `{code?, name}` 注册/登录，送注册积分
- `POST /api/user/get` — `{code}` 查余额
- `POST /api/task` — 提交任务（校验并扣积分）
- `GET  /api/task/<id>` / `GET /api/tasks` — 查状态/列表
- `GET  /files/outgoing/<name>` — 下载成片

**管理员**（body 带 `admin_token`）
- `POST /api/admin/recharge` — `{admin_token, code, pay}` 充值（按实付金额自动匹配赠送阶梯；`exact:true` 则直接定额到账）
- `POST /api/admin/users` — 用户列表
- `POST /api/admin/set-active` — `{admin_token, code, active}` 冻结/解冻

`POST /api/task` 示例：

```json
{
  "user_code": "U1a2b3c4d5",
  "keys": ["shop1.mp4", "shop2.mp4"],
  "shop": "街角咖啡", "sells": "手冲9.9", "tone": "温暖",
  "count": 3, "style": "经典白字", "mode": "single",
  "custom_text": "留空则服务端 AI 生成"
}
```

> 注意：请求里即使夹带 `api_key`/`llm` 也会被服务端忽略——Key 只认 `config.json`。

## 配置速查

| 字段 | 作用 |
|---|---|
| `llm.api_key/base_url/model` | 服务端大模型 Key（⚠️ 勿外泄，公网部署建议环境变量注入） |
| `credits.enabled` | 是否启用按元计费（关掉则免费） |
| `credits.price_per_clip` | 每条成片标价（元，默认 5） |
| `credits.register_gift` | 新用户注册赠送余额（元，默认 0） |
| `credits.recharge_tiers` | 充值赠送阶梯（min 门槛 / rate 赠送倍率 / label） |
| `credits.admin_token` | 管理员令牌（公网部署务必改随机强口令） |
| `auth.token` | 全站访问令牌（公网必设） |
