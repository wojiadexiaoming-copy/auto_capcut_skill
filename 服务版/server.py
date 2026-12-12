# -*- coding: utf-8 -*-
"""
混剪服务 HTTP 服务器（零新增依赖，只用 Python 标准库）
======================================================
启动：
    python server.py
浏览器打开 http://127.0.0.1:8765

权限模型（重要）：
  · 大模型 API Key 只在 config.json 由服务方配置，前端用户【看不到、改不了】
  · 终端用户凭「用户码 + 积分」使用服务，按成片条数扣积分
  · 管理员用 admin_token 建用户/充值/冻结/查询

API：
  GET  /                         前端页面
  GET  /api/config               公开配置（无 Key，仅样式/计费规则）
  GET  /api/incoming              待混剪素材列表
  POST /api/user/register        注册/获取用户码 {code?, name} -> 送注册积分
  POST /api/user/get             按用户码查余额 {code}
  POST /api/task                 提交任务（校验并扣积分）
  GET  /api/task/<id>            查任务状态
  GET  /api/tasks                任务列表
  ---- 以下需管理员 admin_token ----
  POST /api/admin/recharge       充值 {admin_token, code, amount}
  POST /api/admin/users          用户列表 {admin_token}
  POST /api/admin/set-active     冻结/解冻 {admin_token, code, active}
  GET  /files/outgoing/<name>    下载成片
"""
import os
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

BASE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.normpath(os.path.join(BASE, ".."))
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)   # 字幕样式.py 在上一层

import task_manager as tm
import credits as credits_mod
import 字幕样式 as ss


def _load_cfg():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


class Handler(BaseHTTPRequestHandler):
    manager = None

    def log_message(self, fmt, *args):
        print("[http]", self.address_string(), fmt % args)

    # ---------- 响应工具 ----------
    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, msg, status=400):
        self._json({"ok": False, "error": str(msg)}, status)

    def _check_auth(self):
        cfg = _load_cfg()
        token = cfg.get("auth", {}).get("token", "")
        if not token:
            return True
        q = parse_qs(urlparse(self.path).query)
        provided = (q.get("token", [None])[0] or self.headers.get("X-Token"))
        return provided == token

    def _body_json(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n).decode("utf-8")
        return json.loads(raw) if raw else {}

    # ========== GET ==========
    def do_GET(self):
        if not self._check_auth():
            return self._err("无效的 token", 403)
        u = urlparse(self.path)
        path = u.path

        if path == "/" or path == "/index.html":
            return self._serve_file(os.path.join(BASE, "web", "index.html"),
                                    "text/html; charset=utf-8")

        if path == "/api/config":
            cfg = _load_cfg()
            credits_cfg = cfg.get("credits", {})
            # ⚠️ 绝不返回 llm.api_key / base_url / model / presets
            store = credits_mod.get_store()
            return self._json({
                "ok": True,
                "billing": {
                    "enabled": bool(credits_cfg.get("enabled", False)),
                    "price_per_clip": store.price_per_clip,
                    "register_gift": store.register_gift,
                    "currency": store.currency,
                    "tiers": store.tier_table(),
                },
                "styles": list(ss.STYLE_PRESETS.keys()),
                "style_desc": {k: v.get("desc", "") for k, v in ss.STYLE_PRESETS.items()},
                "mix": cfg.get("mix", {}),
                "public_base_url": cfg.get("server", {}).get("public_base_url", ""),
            })

        if path == "/api/incoming":
            return self._json({"ok": True, "items": self.manager.list_incoming()})

        if path == "/api/tasks":
            q = parse_qs(u.query)
            limit = int(q.get("limit", [50])[0])
            return self._json({"ok": True, "tasks": self.manager.list(limit)})

        if path.startswith("/api/task/"):
            tid = path.split("/api/task/", 1)[1].strip("/")
            task = self.manager.get(tid)
            if not task:
                return self._err("任务不存在", 404)
            return self._json({"ok": True, "task": task})

        if path.startswith("/files/outgoing/"):
            name = os.path.basename(unquote(path.split("/files/outgoing/", 1)[1]))
            cfg = _load_cfg()
            od = cfg.get("storage", {}).get("local", {}).get("outgoing_dir", "storage/outgoing")
            if not os.path.isabs(od):
                od = os.path.join(BASE, od)
            fp = os.path.join(od, name)
            if not os.path.exists(fp):
                return self._err("文件不存在", 404)
            return self._serve_file(fp, "video/mp4", download=True)

        return self._err("Not Found", 404)

    # ========== POST ==========
    def do_POST(self):
        if not self._check_auth():
            return self._err("无效的 token", 403)
        u = urlparse(self.path)
        path = u.path
        store = credits_mod.get_store()

        # ---- 注册 / 获取用户码 ----
        if path == "/api/user/register":
            p = self._body_json()
            user = store.register(p.get("code", ""), p.get("name", ""))
            return self._json({"ok": True, "user": {
                "code": user["code"], "name": user["name"],
                "balance": user["balance"], "active": user["active"],
            }})

        # ---- 查余额 ----
        if path == "/api/user/get":
            p = self._body_json()
            user = store.get(p.get("code", ""))
            if not user:
                return self._err("用户码不存在，请先注册", 404)
            return self._json({"ok": True, "user": {
                "code": user["code"], "name": user["name"],
                "balance": user["balance"], "active": user["active"],
                "total_spent": user.get("total_spent", 0),
            }})

        # ---- 管理员：充值（按阶梯赠送）----
        if path == "/api/admin/recharge":
            p = self._body_json()
            pay = p.get("pay", p.get("amount", 0))  # pay=实付金额；amount 兼容旧字段
            exact = bool(p.get("exact", False))     # exact=true 则直接定额到账，不走阶梯
            fn = store.recharge_exact if exact else store.recharge
            ok, bal, msg = fn(p.get("code", ""), pay, p.get("admin_token", ""))
            if not ok:
                return self._err(msg, 403)
            return self._json({"ok": True, "balance": bal, "message": msg})

        # ---- 充值阶梯表（公开，给前端展示）----
        if path == "/api/pricing":
            return self._json({
                "ok": True,
                "price_per_clip": store.price_per_clip,
                "currency": store.currency,
                "tiers": store.tier_table(),
            })

        # ---- 管理员：用户列表 ----
        if path == "/api/admin/users":
            p = self._body_json()
            users = store.list_users(p.get("admin_token", ""))
            if users is None:
                return self._err("管理员令牌无效", 403)
            # 精简返回，不暴露 history 细节
            return self._json({"ok": True, "users": [{
                "code": x["code"], "name": x["name"], "balance": x["balance"],
                "active": x.get("active", True), "total_spent": x.get("total_spent", 0),
            } for x in users]})

        # ---- 管理员：冻结/解冻 ----
        if path == "/api/admin/set-active":
            p = self._body_json()
            ok = store.set_active(p.get("code", ""), bool(p.get("active", True)),
                                  p.get("admin_token", ""))
            if not ok:
                return self._err("操作失败（令牌无效或用户不存在）", 403)
            return self._json({"ok": True})

        # ---- 提交任务（校验并扣积分）----
        if path == "/api/task":
            try:
                p = self._body_json()
                keys = p.get("keys") or []
                if isinstance(keys, str):
                    keys = [keys]
                if not keys:
                    return self._err("请先选择素材")

                count = max(1, int(p.get("count", 1)))
                code = (p.get("user_code") or "").strip()
                cfg = _load_cfg()
                cred_cfg = cfg.get("credits", {})

                # 按元计费：每条标价 × 条数
                cost = round(count * store.price_per_clip, 2)
                if cred_cfg.get("enabled", False):
                    if not code:
                        return self._err("缺少用户码，请先注册")
                    ok, bal, msg = store.deduct(code, cost, f"提交任务（{count}条 × {store.price_per_clip:g}元）")
                    if not ok:
                        return self._err(msg, 402)  # 402 Payment Required
                    p["credits_cost"] = cost
                    p["user_code"] = code
                else:
                    p["credits_cost"] = 0
                p["currency"] = store.currency

                p["keys"] = keys
                task = self.manager.submit(p)
                return self._json({
                    "ok": True, "id": task["id"],
                    "credits_cost": cost,
                    "message": "任务已提交，等待处理",
                })
            except Exception as e:
                return self._err(e, 400)

        return self._err("Not Found", 404)

    def _serve_file(self, path, content_type, download=False):
        if not os.path.exists(path):
            return self._err("文件不存在", 404)
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Access-Control-Allow-Origin", "*")
        if download:
            self.send_header("Content-Disposition",
                             f'attachment; filename="{os.path.basename(path)}"')
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(64 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)


def main():
    cfg = _load_cfg()
    host = cfg.get("server", {}).get("host", "0.0.0.0")
    port = int(cfg.get("server", {}).get("port", 8765))
    Handler.manager = tm.get_manager()
    store = credits_mod.get_store()
    print(f"[billing] 计费系统{'启用' if store.enabled else '关闭'}，"
          f"{store.currency}标价 {store.price_per_clip:g} 元/条，注册送 {store.register_gift:g} 元，"
          f"充值档 {len(store.tiers)} 档")
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"\n✅ 混剪服务已启动: http://127.0.0.1:{port}")
    print(f"   局域网访问: http://<本机IP>:{port}")
    print("   按 Ctrl+C 停止\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        srv.shutdown()


if __name__ == "__main__":
    main()
