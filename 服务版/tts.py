# -*- coding: utf-8 -*-
"""
配音层 —— fish.audio 云端克隆音色（首选）+ EdgeTTS（兜底）
=========================================================
为什么需要这一层：
  · EdgeTTS 免费但音色固定、无品牌辨识度；
  · fish.audio 用你自己的克隆音色（voice_id），门店号更有"人味"。
  · fish.audio 接口只返回音频、不返回逐句时间戳，
    所以这里提供 build_cues_by_chars()：按标点切句 + 按字数比例分摊时长，
    生成与 edge_tts 相同结构（offset/duration 单位 100ns）的 cues，
    直接喂给 字幕样式.cues_to_ass()，无需改字幕代码。

对外入口：
    synthesize(text, out_mp3, engine="fish"|"edge", fish_cfg={}, voice=..., rate=...)
        -> (cues, engine_used, note)

    fish_cfg 字段：api_key / voice_id(reference_id) / model / endpoint
"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

FISH_DEFAULT_ENDPOINT = "https://api.fish.audio/v1/tts"
FISH_DEFAULT_MODEL = "s3-pro-free"


# ---------------- 工具 ----------------
def probe_duration(path):
    """ffprobe 取音频时长（秒）"""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=30,
        )
        return float((out.stdout or "0").strip())
    except Exception:
        return 0.0


PUNCT = "。！？；，、,.!?;:"


def split_sentences(text, max_len=16):
    """按标点切成短句，过长再按逗号/对半拆，保证每句适合单行字幕。"""
    text = re.sub(r"\s+", "", text or "")
    if not text:
        return []
    parts, buf = [], ""
    for ch in text:
        buf += ch
        if ch in "。！？!?":
            parts.append(buf)
            buf = ""
    if buf:
        parts.append(buf)

    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        # 单句太长 -> 按逗号再拆
        if len(p) > max_len and any(c in p for c in "，、,；;"):
            seg, cur = [], ""
            for ch in p:
                cur += ch
                if ch in "，、,；;" and len(cur) >= 6:
                    seg.append(cur)
                    cur = ""
            if cur:
                seg.append(cur)
            for s in seg:
                s = s.strip()
                if len(s) > max_len * 2:      # 还是太长就硬切
                    for i in range(0, len(s), max_len):
                        out.append(s[i:i + max_len])
                elif s:
                    out.append(s)
        else:
            out.append(p)
    return [s for s in out if s]


def build_cues_by_chars(text, dur_sec, max_len=16):
    """无时间戳时：按句子字数占比分摊总时长，生成 ASS 需要的 cues。"""
    sents = split_sentences(text, max_len)
    if not sents or dur_sec <= 0:
        return []
    total_chars = sum(len(s) for s in sents) or 1
    cues, t = [], 0.0
    for i, s in enumerate(sents):
        if i == len(sents) - 1:
            seg = max(0.4, dur_sec - t)          # 末句吃掉剩余，避免累计误差
        else:
            seg = max(0.4, dur_sec * len(s) / total_chars)
        cues.append({
            "text": s,
            "offset": int(round(t * 1e7)),
            "duration": int(round(seg * 1e7)),
        })
        t += seg
    return cues


# ---------------- fish.audio ----------------
def fish_tts(text, out_mp3, api_key, reference_id="", model=FISH_DEFAULT_MODEL,
             endpoint=FISH_DEFAULT_ENDPOINT, timeout=180, retry=2):
    """
    调用 fish.audio REST 合成配音。
    返回 (ok: bool, err: str|None)
    说明：model 同时放 header 与 body —— 官方文档写在 header，部分中转只在 body 生效，
         多带一个字段服务端会忽略，兼容性更好。
    """
    if not api_key:
        return False, "未配置 fish.audio api_key"

    body = {
        "text": text,
        "format": "mp3",
        "mp3_bitrate": 128,
        "chunk_length": 200,
        "normalize": True,
        "latency": "normal",
        "model": model,
    }
    # 不填 reference_id 时用模型默认音色；填了就用你的克隆音色
    if reference_id:
        body["reference_id"] = reference_id
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "model": model,
    }
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")

    last = None
    for attempt in range(retry + 1):
        try:
            req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if len(data) > 1000:
                with open(out_mp3, "wb") as f:
                    f.write(data)
                return True, None
            last = f"返回音频过小({len(data)}字节)"
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
            last = f"HTTP {e.code} {detail}"
            # 4xx 是参数/鉴权问题，重试无意义（429 限流除外）
            if 400 <= e.code < 500 and e.code != 429:
                break
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
        if attempt < retry:
            time.sleep(1.5 * (attempt + 1))
    return False, last


# ---------------- EdgeTTS ----------------
def edge_tts_synth(text, out_mp3, voice="zh-CN-XiaoxiaoNeural", rate="+8%"):
    """EdgeTTS 合成，返回 (cues, err)"""
    import asyncio
    import edge_tts

    async def _run():
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="SentenceBoundary")
        cues = []
        with open(out_mp3, "wb") as f:
            async for ch in comm.stream():
                if ch["type"] == "audio":
                    f.write(ch["data"])
                elif ch["type"] == "SentenceBoundary":
                    cues.append({"text": ch["text"],
                                 "offset": ch["offset"],
                                 "duration": ch["duration"]})
        if not cues:
            comm2 = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
            async for ch in comm2.stream():
                if ch["type"] == "WordBoundary":
                    cues.append({"text": ch["text"],
                                 "offset": ch["offset"],
                                 "duration": ch["duration"]})
        return cues

    try:
        cues = asyncio.run(_run())
        if not cues:
            return [], "未拿到时间戳"
        return cues, None
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"


# ---------------- 统一入口 ----------------
def synthesize(text, out_mp3, engine="fish", fish_cfg=None, voice="zh-CN-XiaoxiaoNeural",
               rate="+8%", max_len=16):
    """
    返回 (cues, engine_used, note)
      engine: "fish" 优先克隆音色，失败自动降级 edge
      note  : 给人看的说明（成功/降级原因），CLI 会打印
    只有 3 次尝试都失败才抛异常。
    """
    fish_cfg = fish_cfg or {}
    notes = []

    if engine == "fish":
        ok, err = fish_tts(
            text, out_mp3,
            api_key=(fish_cfg.get("api_key") or "").strip(),
            reference_id=(fish_cfg.get("voice_id") or "").strip(),
            model=(fish_cfg.get("model") or FISH_DEFAULT_MODEL),
            endpoint=(fish_cfg.get("endpoint") or FISH_DEFAULT_ENDPOINT),
        )
        if ok:
            dur = probe_duration(out_mp3)
            if dur <= 0:
                notes.append("fish 音频时长读取失败")
            else:
                return build_cues_by_chars(text, dur, max_len), "fish", \
                    f"fish.audio 克隆音色，{dur:.1f}s"
        else:
            notes.append(f"fish 失败({err})")
        print(f"  ! {notes[-1]}，降级 EdgeTTS")

    last_err = None
    for v, r in ((voice, rate), ("zh-CN-XiaoxiaoNeural", "+10%")):
        cues, err = edge_tts_synth(text, out_mp3, v, r)
        if cues:
            note = "EdgeTTS" + (f"（{'；'.join(notes)}后降级）" if notes else "")
            return cues, "edge", f"{note}，音色 {v}"
        last_err = err
        time.sleep(1.0)
    raise RuntimeError(f"配音全部失败：{last_err}")
