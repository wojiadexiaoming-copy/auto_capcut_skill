# -*- coding: utf-8 -*-
"""
文案生成层 —— 可接入你自己的 API Key（OpenAI 兼容接口）
=====================================================
解决「额度不够、想换其他家大模型」的问题：
  · 支持任意 OpenAI 兼容 /v1/chat/completions 接口
    （DeepSeek / 通义千问 / Moonshot / 智谱 / OpenAI / 自建中转都行）
  · API Key 三个来源，优先级从高到低：
      1) 提交任务时前端临时传入（key/base_url/model）—— 最灵活，不落盘
      2) config.json 里的 llm.api_key
      3) 都没有 -> 本地模板文案兜底（不用任何 Key 也能出片）
  · 只依赖标准库 urllib，无需 pip install openai

对外唯一入口：
    generate_copy(shop, sells, tone, override=None, cfg=None) -> (text, source)
    source 取值: "llm:<provider>" / "template"，方便前端显示本次文案来源。
"""
import json
import re
import urllib.request
import urllib.error

BASE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))


def _load_config():
    with open(__import__("os").path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


# ---------- 本地模板兜底（无需任何 Key）----------
def template_copy(shop, sells, tone="温暖"):
    sells = [s.strip() for s in re.split(r"[,，、;；]", sells or "") if s.strip()]
    head = {
        "温暖": f"欢迎来到{shop}，",
        "热情": f"朋友们看过来，这里是{shop}！",
        "专业": f"{shop}，用心做好每一份出品。",
        "简洁": f"{shop}，",
    }.get(tone, f"欢迎来到{shop}，")
    parts = [head]
    if sells:
        parts.append("我们主打" + "、".join(sells[:3]) + "。")
    parts.append("环境舒适，服务贴心，附近的街坊都在回头。")
    parts.append("现在就过来，到店还有专属优惠，等你来打卡。")
    return "".join(parts)


def _build_prompt(shop, sells, tone, count):
    n_hint = f"请一次给出 {count} 条不同版本，用换行分隔，每行一条。" if count and count > 1 else ""
    return (
        "你是一名短视频口播文案写手。请为实体门店写竖屏短视频口播文案。"
        f"店名：{shop}。语气：{tone}。需要突出的卖点：{sells or '门店特色与氛围'}。"
        f"{n_hint}"
        "每条 15-25 秒口播长度（约 60-110 字），口语化、有画面感、开头抓人、结尾引导到店打卡。"
        "只输出正文，不要编号、不要标题、不要分镜、不要引号，每条之间用换行分隔。"
    )


def _chat_completions(prompt, api_key, base_url, model, timeout=90):
    """调用 OpenAI 兼容 /v1/chat/completions，返回 (正文, usage)。

    usage 结构（服务端返回什么就透传什么，缺失时补 0）：
        {"prompt_tokens": 12, "completion_tokens": 180, "total_tokens": 192, "model": "..."}
    """
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.85,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    text = data["choices"][0]["message"]["content"].strip()

    u = data.get("usage") or {}
    usage = {
        "prompt_tokens": int(u.get("prompt_tokens") or 0),
        "completion_tokens": int(u.get("completion_tokens") or 0),
        "total_tokens": int(u.get("total_tokens") or 0),
        "model": data.get("model") or model,
    }
    if not usage["total_tokens"]:
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    return text, usage


def parse_multi_copy(raw, count):
    """把大模型返回的多条文案拆成 list（按行 / 按中文序号都尽量兼容）。"""
    if not raw:
        return []
    lines = []
    for ln in raw.splitlines():
        s = ln.strip()
        # 去掉可能的 "1." "1、" "第一条：" 之类前缀
        s = re.sub(r"^\s*(?:第?\d+[.、)）]|[一二三四五六七八九十]+[.、：:])\s*", "", s)
        s = s.strip(" \"'“”‘’")
        if len(s) >= 8:
            lines.append(s)
    if not lines:
        lines = [raw.strip().strip('"“”')]
    if count:
        count = int(count)
        # 不足则循环补齐（count>1 时），多了则截断——保证条数严格等于 count
        while len(lines) < count:
            lines.append(lines[len(lines) % len(lines)])
        lines = lines[:count]
    return lines


def generate_copy(shop, sells="", tone="温暖", count=1, override=None, return_usage=False):
    """
    返回 (texts: list[str], source: str, error: str|None)
      override: 前端临时覆盖 {'api_key','base_url','model','provider'}，可选
      return_usage=True 时额外返回第 4 项 usage dict（token 消耗）
    """
    cfg = _load_config()
    llm_cfg = dict(cfg.get("llm", {}))
    if override and isinstance(override, dict):
        # 前端可临时指定预设名（如 qwen），自动套 base_url/model
        preset_name = override.get("provider")
        presets = llm_cfg.get("presets", {})
        if preset_name and preset_name in presets and not override.get("base_url"):
            llm_cfg["base_url"] = presets[preset_name].get("base_url", "")
            llm_cfg["model"] = presets[preset_name].get("model", "")
        for k in ("api_key", "base_url", "model"):
            if override.get(k):
                llm_cfg[k] = override[k]

    api_key = (llm_cfg.get("api_key") or "").strip()
    base_url = (llm_cfg.get("base_url") or "").strip()
    model = (llm_cfg.get("model") or "").strip()
    provider = (override or {}).get("provider") or llm_cfg.get("provider") or "custom"

    empty_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "model": model}

    def _ret(texts, source, err, usage=None):
        if return_usage:
            return texts, source, err, (usage or empty_usage)
        return texts, source, err

    # 没有 Key -> 模板兜底
    if not api_key or not base_url or not model:
        texts = [template_copy(shop, sells, tone) for _ in range(max(1, count))]
        return _ret(texts, "template", "未配置 API Key，使用本地模板文案（在网页填 Key 可换大模型）")

    try:
        prompt = _build_prompt(shop, sells, tone, count)
        raw, usage = _chat_completions(prompt, api_key, base_url, model)
        texts = parse_multi_copy(raw, count)
        if not texts:
            raise RuntimeError("大模型返回为空")
        return _ret(texts, f"llm:{provider}", None, usage)
    except Exception as e:
        texts = [template_copy(shop, sells, tone) for _ in range(max(1, count))]
        return _ret(texts, "template", f"大模型调用失败({str(e)[:120]})，已回退模板文案")


if __name__ == "__main__":
    print(generate_copy("街角咖啡", "手冲9.9,第二杯半价", "温暖", 2, return_usage=True))
