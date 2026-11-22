# AI Video Editor 异步任务轮询 Skill (ASYNC_SKILL)

本技能专为集成在 **OpenClaw**、**Claude Desktop** 等现代 AI Agent 中设计。

由于音视频合并编译、AI配音克隆以及 FFmpeg 渲染非常消耗算力与时间（通常需要 20秒 到 3分钟），**为了防止 Agent 的工具调用接口发生 Timeout 超时中断**，本 Server 使用了“异步任务派发 + 状态轮询”架构。

---

## 1. 🤖 给 Agent 决策的系统提示词（System Prompt）

请在加载本 Skill 时，将以下动作指南注入给大模型的上下文：

> **💡 Agent 轮询执行铁律：**
> 1. 当用户要求剪辑或二次优化视频时，请不要期待同步返回结果。请首先调用相应的工具（`analyze_video`、`compile_video` 或 `optimize_video_script`）。
> 2. 这些接口在成功派发任务后，会立即返回一个状态为 `"queued"` 的 JSON 块以及一个 `task_id`（通常在 100ms 内返回）。
> 3. 获得 `task_id` 后，请立刻向用户反馈：*“我已经为您排队启动了剪辑任务（任务 ID: xxx），正在为您监视后台剪辑进度...”*。
> 4. **必须进入轮询自愈循环**：每隔 5 秒调用一次 `check_task_status` 工具，传入该 `task_id`。
> 5. 解析 `check_task_status` 返回的 JSON：
>    - 如果 `status` 为 `"running"` 或 `"queued"`，请读取其中的 `progress` (百分比) 和 `log` (当前控制台日志)，并在聊天中适时给用户打印进度更新（例如：*“视频生成进度：60%，正在生成 AI 配音...”*）。
>    - 如果 `status` 为 `"completed"`，轮询结束，向用户汇报编译已成功，并提供成品视频路径及剪映工程位置。
>    - 如果 `status` 为 `"failed"`，轮询结束，打印错误信息 `error` 以及详细执行日志协助用户排查。

---

## 2. 🛠️ 接口与轮询工具定义

MCP Server 自动为 Agent 挂载以下四个服务接口：

### 1. 🎬 `analyze_video` (异步视频分析抽帧)
* **描述**：首轮提取视频画面运动关键帧，生成大纲文件结构。
* **返回格式**：
  ```json
  {
    "status": "queued",
    "task_id": "task_abc123xyz",
    "message": "任务已在后台成功排队！由于剪辑耗时较长，请通过定时调用 check_task_status 轮询获取进度..."
  }
  ```

### 2. 🎬 `compile_video` (异步音画对齐合成)
* **描述**：传入剧本大纲，拉起本地配音合成与 FFmpeg 封装，并打包剪映草稿。
* **返回格式**：同上。

### 3. 🎬 `optimize_video_script` (异步二次优化改写)
* **描述**：对已生成项目进行多轮对话微调，修改完毕后自动拉起异步视频重编。
* **返回格式**：同上。

### 4. 🔍 `check_task_status` (状态轮询工具)
* **描述**：输入 `task_id`，查询后台当前该进程的状态、进度百分比、以及最后的进程日志。
* **参数**：`task_id` (string, 必填)
* **响应格式**：
  ```json
  {
    "status": "running", // queued, running, completed, failed
    "progress": 60,      // 进度百分比 0 - 100
    "log": "正在调用 Fish Audio 进行极速声音克隆配音合成...", // 当前进程实时日志
    "result": null,      // 完成后可能附带的元数据
    "error": null        // 失败时的报错堆栈
  }
  ```

---

## 3. 🔌 客户端接入配置 (Client Config)

如果您使用支持 MCP 的 Agent 客户端（例如 Claude Desktop），请在配置文件中注册异步版服务器路径：

```json
{
  "mcpServers": {
    "auto-video-editor-async": {
      "command": "python",
      "args": [
        "X:/pythonXiangMu/自动剪辑skill/cloud_free_workers/async_web_gui.py"
      ]
    }
  }
}
```

---

## 💬 4. 真实对话交互效果展示

**用户**：  
> “帮我把这个视频剪了：`D:/screencast.mp4`，要做成 9:16 竖版教程，背景做高斯模糊。”

**Agent (调用 analyze_video 并获得 task_id)**：  
> 🔍 *正在执行工具 analyze_video...*  
> 收到返回：`{ "status": "queued", "task_id": "task_9f1a2b" }`  
> “好的！我已经为您创建了视频分析任务（任务 ID: `task_9f1a2b`），正在为您分析视频分帧画面，请稍后...”

**Agent (后台每隔 5 秒调用 check_task_status)**：  
> ⏳ *[第 5 秒轮询]* 返回：`progress: 25`, `log: [Main] 提取运动关键帧完毕`  
> ⏳ *[第 10 秒轮询]* 返回：`progress: 35`, `log: 调用 Gemini 模型获取视频解说`  
> “分析进度已达 35%，AI 导演正在结合您的教程模板重新撰写解说词剧本...”

**Agent (检测到分析成功后，自动开始合成 compile_video)**：  
> 🔍 *正在执行工具 compile_video...*  
> 收到返回：`{ "status": "queued", "task_id": "task_4e5d6c" }`  
> “分析成功！已为您自动生成剧本，并在后台开启了本地音画同步合成任务（任务 ID: `task_4e5d6c`）...”

**Agent (持续轮询 compile_video 的状态)**：  
> ⏳ *[第 5 秒]* 返回：`progress: 60`, `log: [Main] 生成配音音频完毕`  
> ⏳ *[第 10 秒]* 返回：`progress: 85`, `log: [Main] FFmpeg 拼接音视频完毕`  
> ⏳ *[第 15 秒]* 返回：`progress: 100`, `log: 视频剪辑与草稿生成已全部完成！`

**Agent**：  
> “🎉 视频剪辑全部完成！成品视频和剪映草稿已成功输出。您可以随时对视频提出修改意见（如：‘把台词第2段改短’），我会为您进行二次微调重剪！”

---

## ❓ 5. 常见问题与自检 (FAQ)

#### Q1. 轮询时状态突然变为 `failed` 是什么原因？
* **自检**：可以在对应的项目草稿文件夹下（如 `X:/.../项目名/`）查看带有 `task_id` 后缀的 `.log` 文件，里面记录了主引擎的完整控制台报错。通常是由于本地配置了无效的 API Key，或者 FFmpeg 环境未配置正确。

#### Q2. 为什么进度一直卡在 35%？
* **自检**：这通常是在通过 Worker 代理向 Gemini 大模型发起网络请求。如果请求延迟高或网络发生波动，可能需要 10-20 秒的时间。请确保您的 Cloudflare Worker 域名（如 `autovideos.inodetree.com`）在国内解析及网络连接正常。
