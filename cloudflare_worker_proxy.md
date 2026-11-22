# Cloudflare Worker Gemini 代理中转方案 (CF_WORKER_PROXY)

这个思路**完全可行，且是目前开发者群体中最优雅、成本最低（完全免费）的越障解决方案**！

通过在 Cloudflare Workers 上部署一个反向代理，国内用户不需要开启本地 VPN，即可直接流畅调用 Google Gemini 的视频分析与剧本大纲生成能力。而大算力的 **FFmpeg 画面裁剪、本地 TTS 配音合成、以及剪映草稿装配** 依然完完整整地运行在用户本地电脑上，保持高效率与隐私安全。

以下是完整的架构设计与部署指引方案。

---

## 1. 🌐 架构与工作流设计

```mermaid
graph TD
    UserLocal[用户本地电脑] -- 1. 调用本地 CLI/MCP --> OpenClaw[OpenClaw Agent]
    OpenClaw -- 2. 调度运行 --> LocalPython[本地 Python 剪辑引擎]
    LocalPython -- 3. HTTPS 请求 (带有 API Key) --> CFWorker[Cloudflare Workers 代理]
    CFWorker -- 4. 转发请求 --> GoogleGemini[Google Gemini API 官方端点]
    GoogleGemini -- 5. 返回 JSON --> CFWorker
    CFWorker -- 6. 传回数据 --> LocalPython
    LocalPython -- 7. 本地 FFmpeg / TTS / 剪映草稿装配 --> Finish[剪辑完成]
```

---

## 2. ⚡ Cloudflare Worker 代理端实现源码

我们在 Cloudflare Workers 部署以下标准的反向代理 JavaScript 脚本。该脚本支持**流式传输 (Streaming)**，能完整转发 Google Gemini 协议的各种接口及请求头，并且**不在 Worker 内部硬编码任何 API Key**（API Key 由本地 Python 程序发起时携带，保证 Worker 服务对于任何第三方都是通用、安全的）。

请在您的 Cloudflare 控制台中创建一个新的 Worker，并写入以下代码：

```javascript
/**
 * Cloudflare Worker: Google Gemini API 反向代理
 * 适用端点: https://generativelanguage.googleapis.com
 */
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    
    // 1. 目标 API 地址定义
    const targetHost = "generativelanguage.googleapis.com";
    
    // 2. 构造新的目标 URL
    const targetUrl = new URL(request.url);
    targetUrl.host = targetHost;
    targetUrl.protocol = "https:";

    // 3. 复制原始请求的 Headers，修改 Host 与 Origin
    const newHeaders = new Headers(request.headers);
    newHeaders.set("Host", targetHost);
    newHeaders.set("Origin", `https://${targetHost}`);
    
    // 跨域支持 (CORS)
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, POST, OPTIONS, PUT, DELETE",
          "Access-Control-Allow-Headers": "*",
          "Access-Control-Max-Age": "86400",
        }
      });
    }

    // 4. 发起中转请求
    try {
      const response = await fetch(targetUrl.toString(), {
        method: request.method,
        headers: newHeaders,
        body: request.body,
        redirect: "follow"
      });

      // 5. 复制响应体，并添加 CORS 跨域头传回本地客户端
      const responseHeaders = new Headers(response.headers);
      responseHeaders.set("Access-Control-Allow-Origin", "*");
      
      return new Response(response.body, {
        status: response.status,
        statusText: response.statusText,
        headers: responseHeaders
      });
      
    } catch (err) {
      return new Response(JSON.stringify({ error: err.message }), {
        status: 500,
        headers: { "Content-Type": "application/json" }
      });
    }
  }
};
```

---

## 3. ⚙️ 本地 Python 引擎配置对接 (`config.yaml`)

一旦您的 Cloudflare Worker 部署完成并获取到了中转 URL（例如 `https://your-gemini-proxy.workers.dev`），国内用户**不需要对 main.py 或 web_gui.py 做任何代码级别的修改**。

我们此前在 `1.0.1.05` 版本中精心预留的配置体系此时能完美排上用场！用户只需要在本地的 **`config.yaml`** 中进行如下三行配置：

```yaml
gemini:
  # 1. 填入您的私人 API Key (依然保存在用户本地，不上传 Worker)
  api_key: "AIzaSy..."
  # 2. 将代理通道类型声明为 gemini_proxy
  api_type: "gemini_proxy"
  # 3. 将接口地址指向您部署的 Cloudflare Worker URL
  api_base: "https://your-gemini-proxy.workers.dev"
```

* **运行效果**：本地 `utils/gemini_helper.py` 中的 `configure_genai` 在检测到 `gemini_proxy` 后，会全自动通过客户端参数把 Google 库底层的 API 主机（Host）地址路由到您的 Cloudflare Worker 域名上，国内用户即可实现免 VPN 无缝畅连！

---

## 4. ⚠️ 针对国内网络环境的重要优化建议

因为 Cloudflare Workers 默认提供的子域名后缀 `*.workers.dev` 在国内部分地区也可能会受到网络波动的干扰，为了达到 **100% 极速、稳定的直连效果**，建议粉丝或用户在 Cloudflare Worker 的配置面板中执行以下优化：

1. **绑定自定义域名 (Custom Domains)**：
   * 在 Cloudflare Workers 详情页的 **Triggers (触发器)** -> **Custom Domains** 面板中，添加一个您自己拥有的闲置域名（或二级域名，例如 `gemini.yourdomain.com`）。
   * 绑定后，Cloudflare 会自动为您解析并签发 SSL 证书。
2. **将本地 `api_base` 变更为自定义域名**：
   * 绑定自定义域名后，国内网络即可通过直连该二级域名以最快速度完成大模型请求，延迟极低，稳定性极高。

---

## 5. 🛠️ 分发与包管理器兼容
如果将这个方案推荐给粉丝：
* 将本指南的文档打包进分发包中。
* 粉丝只需要准备一个 Cloudflare 免费账号，点击“创建 Worker”，黏贴上面的 JS 源码并部署，然后把生成的网址填入 `config.yaml` 即可。
* 对 OpenClaw 用户而言，依然通过 MCP 或 CLI 指令调用本地，没有改变原本极简的交互逻辑。
