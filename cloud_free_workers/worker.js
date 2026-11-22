/**
 * Cloudflare Worker: Google Gemini API 反向代理
 * 适用端点: https://generativelanguage.googleapis.com
 *
 * 【部署说明】
 * 1. 登录 Cloudflare 控制台，点击 "Workers & Pages" -> "Create application"。
 * 2. 创建一个 Worker，将此代码黏贴覆盖进去。
 * 3. 部署后，将生成的域名（如 `https://xxx.workers.dev`）或者您绑定的自定义域名填入本地 config.yaml 中的 `api_base`。
 * 4. 设置本地 config.yaml 中的 `api_type: "gemini_proxy"`。
 */
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    
    // 1. 目标 API 地址定义
    const targetHost = "generativelanguage.googleapis.com";
    
    // 2. 构造新的目标 URL (保留路径和查询参数)
    const targetUrl = new URL(request.url);
    targetUrl.host = targetHost;
    targetUrl.protocol = "https:";

    // 3. 复制并调整请求的 Headers
    const newHeaders = new Headers(request.headers);
    newHeaders.set("Host", targetHost);
    newHeaders.set("Origin", `https://${targetHost}`);
    
    // 支持跨域请求 (CORS)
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

      // 5. 注入 CORS 头以允许本地浏览器/WebUI 直连，然后原样返回响应流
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
        headers: { 
          "Content-Type": "application/json",
          "Access-Control-Allow-Origin": "*"
        }
      });
    }
  }
};
