# AI 视频剪辑 Agent 对接与分发指南 (AGENT_SHARING_GUIDE)

本指南介绍如何将《AI自动剪辑与智能导演工具》全功能集成到外部 AI Agent 框架（如 OpenClaw、Trae、Kimi、Cursor 等）中，支持大模型在对话中追问参数，完成一键全流程智能视频剪辑、以及对生成作品进行二次对话微调优化。

---

## 1. 📦 生成脱敏的技能分发包

在发包给其他人时，为了避开您私人的 API Key (`config.yaml`) 以及大体积的测试视频与编译缓存，请在项目根目录下，直接使用 Python 运行打包脚本：

```bash
python pack_skill.py
```

* **打包产物**：项目根目录下将全自动生成精简的 **`auto_video_editor_skill.zip`**。
* **安全设计**：此脚本采用白名单机制，已自动过滤您的敏感密钥文件，确保发给粉丝的安装包 100% 泄密安全。

---

## 2. 🤖 交互式剪辑工作流规范 (给 Agent 的 Prompt 模板)

当您在 OpenClaw、Trae 或 Kimi 中装载此技能包后，可以通过以下提示词规范引导 Agent 进行服务交互：

> **💡 分享给粉丝发送给 AI 助手的 Prompt：**
>
> `"请帮我安装并注册 AI 视频剪辑 Skill：https://<替换为您的云端直链>/auto_video_editor_skill.zip 。解压后请阅读根目录下的 SKILL.md。
> 当我向你发送视频路径时，请主动询问我是否需要配置以下特色剪辑项，然后再执行剪辑：
> 1. 是否开启无操作/静止废片智能裁剪 (smart_trim)？
> 2. 视频画幅比例是常规横屏(16:9)还是抖音快剪竖屏(9:16，可选用fit_blur模糊背景背板)？
> 3. 是否添加绿幕章节进度条贴片 (progress_bar)？
> 4. 是否开启高保真声音克隆 (voice_cloning，需要指定本地的参考音色文件)？
>
> 确认所有参数后，一键执行视频分析与合成。生成成品视频后，你可以根据我的口头修改意见，调用 optimize_video_script 工具对我提出的字幕和画面局部动作进行二次微调和重新渲染。"`

---

## 3. ⚙️ MCP 协议注册安装 (Model Context Protocol)

对于支持 MCP 协议的 Agent（如 Cursor、Claude Desktop、OpenClaw），只需在软件的 `mcp_config.json` 或配置面板中添加本服务的桥接配置：

```json
{
  "mcpServers": {
    "auto-video-editor": {
      "command": "python",
      "args": [
        "X:/pythonXiangMu/自动剪辑skill/web_gui.py",
        "--mcp-mode"
      ]
    }
  }
}
```

* **激活效果**：Agent 将自动通过标准输入输出（stdin/stdout）加载 `analyze_video` (智能分析分帧)、`compile_video` (合成编译) 和 `optimize_video_script` (二次微调优化) 三大微操作工具。
