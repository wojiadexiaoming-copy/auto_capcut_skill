# -*- coding: utf-8 -*-
"""
任务管理 —— 接收任务、排队、后台执行完整链路
=============================================
链路：
  提交任务 -> 下载素材(云->本地) -> 生成文案(LLM/模板) -> 混剪 -> 上传成片(本地->云) -> 完成
每一步都更新任务状态，前端轮询 /api/task/<id> 看进度。

任务状态: queued -> downloading -> copying -> rendering -> uploading -> done / failed
"""
import os
import json
import time
import uuid
import threading
import queue
import traceback
import shutil

import storage as storage_mod
import llm as llm_mod
import engine as engine_mod
import credits as credits_mod

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "config.json")
TASKS_ROOT = os.path.join(BASE, "tasks")
STATE_PATH = os.path.join(BASE, "logs", "tasks_state.json")


def _load_cfg():
    with open(CFG_PATH, encoding="utf-8") as f:
        return json.load(f)


class TaskManager:
    def __init__(self):
        cfg = _load_cfg()
        self.cfg = cfg
        self.backend = storage_mod.build_backend(cfg.get("storage", {}))
        self.max_concurrent = max(1, int(cfg.get("mix", {}).get("max_concurrent", 1)))
        self.public_base = cfg.get("server", {}).get("public_base_url", "").rstrip("/")
        self.port = int(cfg.get("server", {}).get("port", 8765))
        self.q = queue.Queue()
        self.tasks = {}
        self.lock = threading.Lock()
        self._load_state()
        for _ in range(self.max_concurrent):
            t = threading.Thread(target=self._worker, daemon=True)
            t.start()
        print(f"[task] 任务队列就绪，{self.max_concurrent} 路并发；存储后端={type(self.backend).__name__}")

    # ---------- 状态持久化 ----------
    def _load_state(self):
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        if os.path.exists(STATE_PATH):
            try:
                with open(STATE_PATH, encoding="utf-8") as f:
                    data = json.load(f)
                for t in data:
                    if t.get("status") in ("queued", "downloading", "copying", "rendering", "uploading"):
                        t["status"] = "failed"
                        t["error"] = "服务重启导致任务中断，请重新提交"
                    self.tasks[t["id"]] = t
            except Exception:
                pass

    def _save_state(self):
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(list(self.tasks.values()), f, ensure_ascii=False, indent=1)

    def _update(self, task, status, progress=None, **kw):
        with self.lock:
            task["status"] = status
            if progress is not None:
                task["progress"] = progress
            task.update(kw)
            task["updated_at"] = int(time.time())
            self._save_state()

    # ---------- 提交 ----------
    def submit(self, params):
        """
        params:
          keys:       [云端素材 key 列表]  （local 后端下就是 incoming 目录的文件名）
          shop, sells, tone, count, style, rate, size, trans, mode
          user_code:  终端用户码（积分扣在这个用户上）
          credits_cost: 本次预扣金额（元，server.py 已校验并扣除）
          custom_text: 可选，指定文案(则跳过 LLM)
        ⚠️ 不再接受前端传入 llm/api_key —— Key 只能用服务端 config.json 的配置。
        """
        tid = uuid.uuid4().hex[:12]
        # 关键：把前端可能夹带的 llm 覆盖字段剔除，防止用户绕过服务端 Key
        clean = dict(params)
        clean.pop("llm", None)
        clean.pop("api_key", None)
        clean.pop("base_url", None)
        clean.pop("model", None)
        task = {
            "id": tid,
            "status": "queued",
            "progress": 0,
            "created_at": int(time.time()),
            "updated_at": int(time.time()),
            "params": clean,
            "user_code": params.get("user_code", ""),
            "credits_cost": float(params.get("credits_cost", 0)),
            "credits_refunded": False,
            "copy_source": None,
            "copy_texts": [],
            "copy_note": None,
            "result": [],
            "error": None,
        }
        with self.lock:
            self.tasks[tid] = task
            self._save_state()
        self.q.put(tid)
        return task

    def get(self, tid):
        return self.tasks.get(tid)

    def list(self, limit=50):
        ts = sorted(self.tasks.values(), key=lambda t: t.get("created_at", 0), reverse=True)
        return ts[:limit]

    def public_url(self, rel_or_url):
        """把存储后端返回的相对路径拼成对外可访问 URL。"""
        if not rel_or_url:
            return rel_or_url
        if rel_or_url.startswith("http://") or rel_or_url.startswith("https://"):
            return rel_or_url
        base = self.public_base or f"http://127.0.0.1:{self.port}"
        return base + (rel_or_url if rel_or_url.startswith("/") else "/" + rel_or_url)

    # ---------- 后台 worker ----------
    def _refund(self, t):
        """任务失败时把预扣积分退还给用户（只退一次）。"""
        if t.get("credits_refunded"):
            return
        cost = float(t.get("credits_cost", 0))
        code = t.get("user_code", "")
        if cost > 0 and code:
            try:
                ok, bal = credits_mod.get_store().refund(code, cost, f"任务 {t['id']} 失败")
                if ok:
                    t["credits_refunded"] = True
                    print(f"[task] {t['id']} 失败，已退还 {cost:g} 元给用户 {code}，余额 {bal:g}")
            except Exception as e:
                print("[task] 退款失败:", e)

    def _worker(self):
        while True:
            tid = self.q.get()
            try:
                self._run_task(self.tasks[tid])
            except Exception:
                t = self.tasks.get(tid)
                if t:
                    self._update(t, "failed", error=traceback.format_exc()[-1500:])
                    self._refund(t)
            finally:
                self.q.task_done()

    def _run_task(self, t):
        p = t["params"]
        work = os.path.join(TASKS_ROOT, t["id"])
        clips_dir = os.path.join(work, "clips")
        out_dir = os.path.join(work, "out")
        os.makedirs(clips_dir, exist_ok=True)
        os.makedirs(out_dir, exist_ok=True)

        # 1) 下载素材 云 -> 本地
        self._update(t, "downloading", 5, message="下载素材中...")
        keys = p.get("keys") or []
        if not keys:
            raise ValueError("没有选择任何素材（keys 为空）")
        for i, key in enumerate(keys):
            local = os.path.join(clips_dir, f"{i:02d}_" + os.path.basename(key))
            self.backend.download(key, local)
            self._update(t, "downloading", 5 + int(20 * (i + 1) / len(keys)),
                         message=f"下载素材 {i+1}/{len(keys)}")

        # 2) 文案：优先 custom_text，否则 LLM/模板
        self._update(t, "copying", 30, message="生成文案...")
        count = max(1, int(p.get("count", self.cfg.get("mix", {}).get("default_count", 1))))
        custom = (p.get("custom_text") or "").strip()
        if custom:
            texts = [s.strip() for s in custom.split("\n") if s.strip()]
            while len(texts) < count:
                texts.append(texts[len(texts) % len(texts)])
            texts = texts[:count]
            t["copy_source"] = "custom"
            t["copy_texts"] = texts
        else:
            # 不传 override —— 强制使用服务端 config.json 里服务方配的 Key
            texts, source, note = llm_mod.generate_copy(
                p.get("shop", "本店"), p.get("sells", ""), p.get("tone", "温暖"),
                count=count)
            t["copy_source"] = source
            t["copy_texts"] = texts
            t["copy_note"] = note
        self._update(t, "copying", 38, message=f"文案就绪（{t['copy_source']}）")

        # 3) 混剪
        self._update(t, "rendering", 40, message="混剪中，这一步最耗时...")
        opts = {
            "style": p.get("style", self.cfg.get("mix", {}).get("default_style", "经典白字")),
            "rate": p.get("rate", self.cfg.get("mix", {}).get("rate", "+8%")),
            "size": p.get("size", self.cfg.get("mix", {}).get("size", "1080x1920")),
            "trans": float(p.get("trans", self.cfg.get("mix", {}).get("trans", 0.5))),
            "mode": p.get("mode", "single"),
            # BGM / 响度只认服务端配置，终端用户不能改
            "bgm": self.cfg.get("mix", {}).get("bgm", ""),
            "bgm_vol": self.cfg.get("mix", {}).get("bgm_vol", 0.22),
            "no_duck": not self.cfg.get("mix", {}).get("duck", True),
            "lufs": self.cfg.get("mix", {}).get("lufs", -14.0),
            "trans_pool": self.cfg.get("mix", {}).get("trans_pool", ""),
        }
        made = engine_mod.render(clips_dir, texts, out_dir, opts)
        if not made:
            raise RuntimeError("混剪没有产出成片，请查看服务日志")
        self._update(t, "rendering", 80, message=f"混剪完成 {len(made)}/{count} 条")

        # 4) 上传成片 本地 -> 云
        self._update(t, "uploading", 85, message="上传成片到云存储...")
        results = []
        for i, mp4 in enumerate(made):
            key = f"{os.path.basename(work)}_{os.path.basename(mp4)}"
            url = self.backend.upload(mp4, key)
            results.append({
                "name": os.path.basename(mp4),
                "key": key,
                "url": self.public_url(url),
                "size": os.path.getsize(mp4),
                "local": mp4,
            })
        # 5) 结算：按实际产出条数计费，少出的条数退差价（TTS 抖动等导致）
        actual = len(results)
        charged = float(t.get("credits_cost", 0))
        if actual < count and charged > 0:
            price = float(self.cfg.get("credits", {}).get("price_per_clip", 5.0))
            refund_amt = round((count - actual) * price, 2)
            code = t.get("user_code", "")
            if refund_amt > 0 and code:
                try:
                    ok, bal = credits_mod.get_store().refund(
                        code, refund_amt, f"任务 {t['id']} 少出 {count-actual} 条退差")
                    if ok:
                        t["credits_cost"] = round(charged - refund_amt, 2)
                        t["credits_refund_note"] = f"实出 {actual}/{count} 条，退 {refund_amt:g} 元"
                        print(f"[task] {t['id']} 结算退差 {refund_amt:g} 元（实出 {actual}/{count}），余额 {bal:g}")
                except Exception as e:
                    print("[task] 结算退差失败:", e)

        self._update(t, "done", 100, result=results, message="完成",
                     count=len(results))
        print(f"[task] {t['id']} 完成，{len(results)} 条成片")

    # ---------- 素材列表透传 ----------
    def list_incoming(self):
        return self.backend.list_incoming()


_mananger_singleton = None


def get_manager():
    global _mananger_singleton
    if _mananger_singleton is None:
        _mananger_singleton = TaskManager()
    return _mananger_singleton
