# -*- coding: utf-8 -*-
"""
门店视频一键混剪（全自动）
================================
把「素材/」文件夹里的几条门店视频，自动剪成一条竖屏成片：
    文案生成(AI/模板) -> EdgeTTS配音+字幕 -> 自动分配片段 -> 转场拼接 -> 烧字幕 -> 混音导出

用法（最简单）：
    python 门店混剪.py
    （默认读 ./素材，出片到 ./输出）

可选参数：
    --shop 街角咖啡            店名
    --sell "手冲9.9,第二杯半价"  卖点/优惠（逗号分隔）
    --tone 温暖                语气：温暖/热情/专业/简洁
    --prompt "自定义文案"       直接指定文案（跳过AI生成）
    --llm-key sk-xxx          填了就用大模型自动写文案
    --llm-url https://api.deepseek.com/v1
    --llm-model deepseek-chat
    --bgm 背景音乐.mp3          可选背景音乐
    --size 1080x1920          输出尺寸（默认竖屏）
    --rate +0%                语速
    --out 输出/门店成片.mp4     输出文件

依赖：pip install edge-tts   + 本机 ffmpeg
"""
import argparse
import asyncio
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

try:
    import edge_tts
except ImportError:
    sys.exit("缺少依赖，请先运行：pip install edge-tts")

import 字幕样式 as ss


# ============ 1. 文案生成 ============
def make_copy_template(shop, sells, tone):
    """没配大模型时的兜底文案模板（对门店足够自然）"""
    sells = [s.strip() for s in re.split(r"[,，、;；]", sells) if s.strip()]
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
    text = "".join(parts)
    # 限制在合理长度（约 15-25 秒口播）
    return text


def make_copy_llm(shop, sells, tone, api_key, base_url, model):
    """调用 OpenAI 兼容接口自动写文案"""
    import urllib.request

    prompt = (
        f"你是一名短视频口播文案写手。请为实体门店「{shop}」写一段 15-25 秒的"
        f"竖屏短视频口播文案，语气{tone}，突出卖点：{sells or '门店特色'}。"
        "要求：口语化、有画面感、结尾引导到店；只输出正文，不要标题、不要分镜、不要加引号。"
    )
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.8,
    }).encode("utf-8")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


# ============ 2. 配音 + 字幕 ============
def _ts(ticks):
    """100ns ticks -> SRT 时间戳"""
    ms = ticks / 10000.0
    h = int(ms // 3600000); ms %= 3600000
    m = int(ms // 60000); ms %= 60000
    s = int(ms // 1000); ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{int(ms):03d}"


def _words_to_srt(cues, max_chars=14):
    """把逐词时间戳合并成一行行字幕（按标点/长度断行）"""
    lines = []
    buf, buf_start, buf_end = "", None, None
    punct = "，。！？；：、,.!?;:"
    for w in cues:
        text, start, end = w["text"], w["offset"], w["offset"] + w["duration"]
        if buf_start is None:
            buf_start = start
        buf += text
        buf_end = end
        if len(buf) >= max_chars or (text and text[-1] in punct):
            lines.append((buf_start, buf_end, buf))
            buf, buf_start, buf_end = "", None, None
    if buf:
        lines.append((buf_start, buf_end, buf))

    out = []
    for i, (st, en, tx) in enumerate(lines, 1):
        out.append(f"{i}\n{_ts(st)} --> {_ts(en)}\n{tx.strip()}\n")
    return "\n".join(out)


def _split_sentence_by_punct(text, max_chars=13):
    """把一句长句按标点拆成适合一屏的子句，尽量每行不超过 max_chars，
    并避免标点出现在行首（中文排版规范）。"""
    import re as _re
    parts = _re.findall(r"[^，。！？；：、,.!?;:]+[，。！？；：、,.!?;:]?", text)
    parts = [p for p in parts if p.strip()]
    if not parts:
        return [text]
    lines, buf = [], ""
    for p in parts:
        if buf and len(buf) + len(p) > max_chars:
            # 若该片段以标点开头（标点前的内容在上一行），把标点并入上一行
            if p and p[0] in "，。！？；：、,.!?;:":
                lines.append(buf + p[0])
                buf = p[1:]
            else:
                lines.append(buf); buf = p
        else:
            buf += p
        while len(buf) > max_chars + 4:
            # 硬切时避免切点落在标点上：若切点前是普通字、切点上是标点，前移一位
            cut = max_chars
            if cut < len(buf) and buf[cut] in "，。！？；：、,.!?;:":
                cut += 1
            lines.append(buf[:cut]); buf = buf[cut:]
    if buf:
        lines.append(buf)
    # 清理：任何以标点开头的行，尝试合并到上一行
    fixed = []
    for l in lines:
        if fixed and l and l[0] in "，。！？；：、,.!?;:":
            fixed[-1] += l
        else:
            fixed.append(l)
    return [l for l in fixed if l.strip()]


def _format_cue(text, max_len=8):
    """把一句字幕排成最多两行、每行不超过 max_len 个字符，
    优先在标点处断，标点留行尾。SRT 用真实换行符（\\n）。"""
    text = text.strip()
    if len(text) <= max_len:
        return text
    punct = "，。！？；：、,.!?;:"
    mid = len(text) // 2
    best = None
    for off in range(0, max_len + 2):
        for idx in (mid - off, mid + off):
            if 1 <= idx < len(text) and text[idx - 1] in punct:
                best = idx; break
        if best is not None:
            break
    if best is None:
        best = min(max(mid, 1), max_len)
    line1, line2 = text[:best], text[best:]
    if len(line2) > max_len + 2:
        mid2 = len(line2) // 2
        b2 = None
        for off in range(0, max_len + 2):
            for idx in (mid2 - off, mid2 + off):
                if 1 <= idx < len(line2) and line2[idx - 1] in punct:
                    b2 = idx; break
            if b2 is not None:
                break
        if b2 is None:
            b2 = mid2
        return line1 + "\n" + line2[:b2] + "\n" + line2[b2:]
    return line1 + "\n" + line2


def _sentence_cues_to_srt(cues, max_chars=9):
    """每个句子按标点切成子句，每个子句单独一条字幕（过长的子句再折两行），
    时间按字数比例分摊，保证不重叠、每行不超宽。"""
    import re as _re
    out, idx = [], 1
    prev_end = -1
    for c in cues:
        st, dur, txt = c["offset"], c["duration"], c["text"]
        if st < prev_end:
            st = prev_end
        # 按标点切子句（保留标点）
        subs = _re.findall(r"[^，。！？；：、,.!?;:]+[，。！？；：、,.!?;:]*", txt)
        subs = [s for s in subs if s.strip()]
        if not subs:
            subs = [txt]
        total = sum(len(s) for s in subs) or 1
        cur = st
        for s in subs:
            seg = dur * (len(s) / total)
            display = s.strip() if len(s.strip()) <= max_chars else _format_cue(s, max_chars)
            out.append(f"{idx}\n{_ts(cur)} --> {_ts(cur + seg)}\n{display}\n")
            idx += 1
            cur += seg
        prev_end = st + dur
    return "\n".join(out)


async def tts_with_subtitle(text, voice, rate, mp3_path, sub_path, style_key="经典白字", width=1080, height=1920):
    # 优先用句子边界，断行更自然；拿不到再用词边界
    comm_s = edge_tts.Communicate(text, voice, rate=rate, boundary="SentenceBoundary")
    cues = []
    with open(mp3_path, "wb") as f:
        async for chunk in comm_s.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "SentenceBoundary":
                cues.append(chunk)

    if not cues:
        comm_w = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
        async for chunk in comm_w.stream():
            if chunk["type"] == "WordBoundary":
                cues.append(chunk)
    if not cues:
        raise RuntimeError("没有拿到字幕时间戳")

    # 生成 ASS，并让 PlayRes 跟随实际输出尺寸（避免坐标错位字幕跑出画面）
    ass_text = ss.cues_to_ass(cues, style_key)
    ass_text = ass_text.replace("PlayResX: 1080", f"PlayResX: {width}")
    ass_text = ass_text.replace("PlayResY: 1920", f"PlayResY: {height}")
    with open(sub_path, "w", encoding="utf-8") as f:
        f.write(ass_text)
    return mp3_path, sub_path


def audio_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True,
    )
    return float(out.stdout.strip())


# ============ 3. 逐段处理（统一规格+定长）============
def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height:format=duration",
         "-of", "json", path],
        capture_output=True, text=True,
    )
    d = json.loads(out.stdout)
    s = d["streams"][0]
    return int(s["width"]), int(s["height"]), float(d["format"]["duration"])


# 素材自带的原生字幕/配方文字会和新字幕打架 -> 按文件名前缀定向裁掉那条边
CLEAN = {
    "03_": ("bottom", 0.32),   # 底部有滚动原生字幕
    "05_": ("top", 0.24),      # 顶部有配方/标题文字
}


def _clean_vf(src):
    base = os.path.basename(src)
    for pre, (side, ratio) in CLEAN.items():
        if base.startswith(pre):
            if side == "bottom":
                return f"crop=iw:ih*{1 - ratio:.3f}:0:0,"
            return f"crop=iw:ih*{1 - ratio:.3f}:0:ih*{ratio:.3f},"
    return ""


SCENE_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "scene")


def _scene_cuts(path, threshold=0.3, width=240):
    """快速扫镜头切换点：先降到 8fps/240 宽再跑 scene 检测，1~3 秒出结果。
    结果按「路径+大小+修改时间」缓存，同一素材第二次直接读缓存。
    拿不到就返回空列表，调用方会退回普通取段。
    """
    try:
        st = os.stat(path)
        key = f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}"
        os.makedirs(SCENE_CACHE, exist_ok=True)
        cache_file = os.path.join(SCENE_CACHE, str(abs(hash(key))) + ".json")
        if os.path.exists(cache_file):
            with open(cache_file, encoding="utf-8") as f:
                return json.load(f)

        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", path,
             "-vf", f"fps=8,scale={width}:-2,select='gt(scene,{threshold})',showinfo",
             "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=90,
        )
        pts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", r.stderr)]
        cuts = sorted(set(round(t, 2) for t in pts if t > 0.2))
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(cuts, f)
        return cuts
    except Exception:
        return []


def _pick_window(sdur, take, path):
    """挑一个「完整镜头内部」的起点：
    先按镜头切换点切区间，只保留长度够 take 的镜头，再随机选一个；
    这样不会取到两个镜头交界的糊帧，也不容易整段落在店招/logo 上。
    """
    cuts = _scene_cuts(path)
    bounds = [0.0] + [c for c in cuts if c < sdur - 0.2] + [sdur]
    windows = [(a, b) for a, b in zip(bounds, bounds[1:]) if b - a >= take + 0.4]
    if windows:
        a, b = random.choice(windows)
        start = a + random.uniform(0.1, min(0.6, (b - a) - take - 0.1))
    else:
        # 没有可用镜头（素材太碎或没检测到切换）：跳过首尾 12% 再随机
        lo = min(0.12 * sdur, max(0.0, sdur - take))
        hi = max(lo, 0.88 * sdur - take)
        start = random.uniform(lo, hi) if hi > lo else 0.0
    return max(0.0, min(start, max(0.0, sdur - take - 0.05)))


def make_segment(src, dst, seg_dur, W, H, fps=25, return_meta=False):
    """从素材里挑一个完整镜头取段，缩放裁切到统一尺寸、定长、丢弃原音轨
    return_meta=True 时额外返回 {src, start, take}，方便记录「哪条素材的第几秒」
    """
    sw, sh, sdur = probe(src)
    take = min(seg_dur, max(0.5, sdur))
    start = _pick_window(sdur, take, src)
    # 等比放大铺满再居中裁切
    vf = (
        f"{_clean_vf(src)}"
        f"scale={W}:{H}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},setsar=1,fps={fps},settb=AVTB,"
        f"tpad=stop_mode=clone:stop_duration={seg_dur},"
        f"trim=duration={seg_dur},setpts=PTS-STARTPTS"
    )
    cmd = [
        "ffmpeg", "-y", "-ss", f"{start}", "-i", src,
        "-t", f"{take}", "-vf", vf, "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", dst,
    ]
    subprocess.run(cmd, capture_output=True)
    if return_meta:
        return dst, {"src": os.path.basename(src), "start": round(start, 2),
                     "take": round(take, 2)}
    return dst


# ============ 4. 拼接（xfade 转场）============
# 只在「同尺寸 + 同帧率 + 同时间基」下真正安全的转场类型
TRANS_POOL = ["fade", "dissolve", "fadeblack", "wipeleft", "slideup",
              "circleopen", "smoothleft", "wipeup"]
# 强节奏爽感转场（可选）
TRANS_PUNCH = ["circleopen", "slideleft", "smoothup", "pixelize", "radial"]


def _norm_chain(idx, fps):
    """每段先做像素格式 / 时间基 / 采样比 / 帧率归一化，xfade 才不会报 -22 不吐帧"""
    return (f"[{idx}:v]format=yuv420p,settb=AVTB,setsar=1,fps={fps},"
            f"setpts=PTS-STARTPTS[n{idx}]")


def build_xfade(clips, dst, trans_dur, transitions=None, fps=25):
    """多段 xfade 拼接。
    transitions: 长度 n-1 的转场名列表；None 则按 TRANS_POOL 轮换，避免全程同一个 fade。
    """
    n = len(clips)
    if n == 1:
        shutil.copy(clips[0], dst)
        return [clips[0]]  # 单段

    durs = [probe(c)[2] for c in clips]
    inputs = []
    for c in clips:
        inputs += ["-i", c]

    if transitions is None:
        transitions = [TRANS_POOL[i % len(TRANS_POOL)] for i in range(n - 1)]
    transitions = (list(transitions) + ["fade"] * n)[:n - 1]

    # 转场不能长于相邻任一段，否则 offset 变负直接炸
    filt = [_norm_chain(i, fps) for i in range(n)]
    prev = "[n0]"
    accum = durs[0]
    for i in range(1, n):
        T = max(0.15, min(trans_dur, durs[i - 1] * 0.45, durs[i] * 0.45))
        offset = max(0.01, accum - T)
        outlabel = f"[vx{i}]" if i < n - 1 else "[vout]"
        filt.append(
            f"{prev}[n{i}]xfade=transition={transitions[i - 1]}:"
            f"duration={T:.3f}:offset={offset:.3f}{outlabel}"
        )
        prev = outlabel
        accum = accum + durs[i] - T

    filter_complex = ";".join(filt)
    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", dst,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        # 兜底：转场类型不兼容时整条退回 fade，保证一定能出片
        print("[拼接] 转场合成失败，回退单一 fade 重试")
        filt = [_norm_chain(i, fps) for i in range(n)]
        prev, accum = "[n0]", durs[0]
        for i in range(1, n):
            T = max(0.15, min(trans_dur, durs[i - 1] * 0.45, durs[i] * 0.45))
            offset = max(0.01, accum - T)
            outlabel = f"[vx{i}]" if i < n - 1 else "[vout]"
            filt.append(f"{prev}[n{i}]xfade=transition=fade:duration={T:.3f}:"
                        f"offset={offset:.3f}{outlabel}")
            prev, accum = outlabel, accum + durs[i] - T
        cmd = ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", ";".join(filt), "-map", "[vout]", "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", dst,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("拼接失败：\n" + r.stderr[-1500:])
    return dst


# ============ 5. 混音 + 烧字幕 ============
def finish(video_only, voice, ass_abs, dst, bgm, workdir,
           bgm_vol=0.22, duck=True, lufs=-14.0):
    """成片音轨只由「新配音 + BGM」构成。
    video_only 由 make_segment -an 产出，本来就没有原素材人声，
    这里再显式 -map 0:v，杜绝任何原音轨被带进成片。
    """
    W, H, total = probe(video_only)
    inputs = ["-i", video_only, "-i", voice]
    if bgm:
        inputs += ["-stream_loop", "-1", "-i", bgm]

    # 配音：响度归一到平台标准(-14 LUFS) + 限幅，避免忽大忽小
    voc = f"aresample=48000,loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000,alimiter=limit=0.84:level=disabled"
    if bgm:
        fade_out_st = max(0.0, total - 2.0)
        bg_chain = (f"aresample=48000,volume={bgm_vol},"
                    f"afade=t=in:st=0:d=1.2,"
                    f"afade=t=out:st={fade_out_st:.2f}:d=2.0")
        if duck:
            # 配音一开口，BGM 自动下压（sidechain 压缩），人声永远清楚
            amix = (
                f"[1:a]{voc},asplit=2[voc][sc];"
                f"[2:a]{bg_chain}[bg];"
                f"[bg][sc]sidechaincompress=threshold=0.035:ratio=8:"
                f"attack=20:release=350[bgd];"
                f"[voc][bgd]amix=inputs=2:duration=first:dropout_transition=0:"
                f"normalize=0,alimiter=limit=0.84:level=disabled[aout]"
            )
        else:
            amix = (f"[1:a]{voc}[voc];"
                    f"[2:a]{bg_chain}[bg];"
                    f"[voc][bg]amix=inputs=2:duration=first:dropout_transition=0:"
                    f"normalize=0,alimiter=limit=0.84:level=disabled[aout]")
    else:
        amix = f"[1:a]{voc}[aout]"

    # 样式已写进 ASS 文件本身，直接用 ass 滤镜
    # 字幕滤镜对含 ~ 的短路径兼容差，复制到纯 ASCII 固定目录再引用
    ascii_dir = r"C:\temp\mixsub"
    os.makedirs(ascii_dir, exist_ok=True)
    ascii_ass = os.path.join(ascii_dir, "sub_single.ass")
    shutil.copy(ass_abs, ascii_ass)
    sub_escaped = ascii_ass.replace("\\", "/").replace(":", "\\:")
    vf = f"ass='{sub_escaped}'"

    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", amix,
        "-vf", vf,
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest", "-pix_fmt", "yuv420p", dst,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir)
    if r.returncode != 0:
        sys.exit("合成失败：\n" + r.stderr[-1500:])


# ============ 主流程 ============
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="素材")
    ap.add_argument("--out", default="输出/门店成片.mp4")
    ap.add_argument("--shop", default="本店")
    ap.add_argument("--sell", default="")
    ap.add_argument("--tone", default="温暖")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    ap.add_argument("--rate", default="+8%")
    ap.add_argument("--llm-key", default="")
    ap.add_argument("--llm-url", default="https://api.deepseek.com/v1")
    ap.add_argument("--llm-model", default="deepseek-chat")
    ap.add_argument("--bgm", default="")
    ap.add_argument("--bgm-vol", type=float, default=0.22, dest="bgm_vol",
                    help="BGM 音量 0~1，默认 0.22（有人声时会被自动下压）")
    ap.add_argument("--no-duck", action="store_true",
                    help="关闭 BGM 自动闪避（默认开启，配音说话时 BGM 自动变小）")
    ap.add_argument("--lufs", type=float, default=-14.0,
                    help="成片响度目标，默认 -14 LUFS（抖音/视频号标准）")
    ap.add_argument("--trans-pool", default=",".join(TRANS_POOL), dest="trans_pool",
                    help="转场类型池，逗号分隔，按段轮换")
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--trans", type=float, default=0.5)
    ap.add_argument("--style", default="经典白字",
                    help="字幕样式，可选：" + "/".join(ss.STYLE_PRESETS))
    a = ap.parse_args()
    if a.style not in ss.STYLE_PRESETS:
        sys.exit(f"未知样式 {a.style}。可选：{', '.join(ss.STYLE_PRESETS)}")

    W, H = [int(x) for x in a.size.lower().split("x")]

    if os.path.isabs(a.src):
        src_dir = a.src
    else:
        src_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), a.src)
    out_path = a.out if os.path.isabs(a.out) else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), a.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    vids = []
    for ext in ("mp4", "mov", "m4v", "avi", "mkv", "webm"):
        vids += glob.glob(os.path.join(src_dir, f"*.{ext}"))
        vids += glob.glob(os.path.join(src_dir, f"*.{ext.upper()}"))
    vids = sorted(set(vids))
    if not vids:
        sys.exit(f"素材文件夹里没有视频：{src_dir}")
    print(f"发现 {len(vids)} 条素材")

    # 1) 文案
    if a.prompt:
        text = a.prompt
        print("[文案] 使用指定文案")
    elif a.llm_key:
        print("[文案] 调用大模型生成…")
        try:
            text = make_copy_llm(a.shop, a.sell, a.tone, a.llm_key, a.llm_url, a.llm_model)
        except Exception as e:
            print(f"[文案] 大模型失败({e})，退回模板")
            text = make_copy_template(a.shop, a.sell, a.tone)
    else:
        text = make_copy_template(a.shop, a.sell, a.tone)
        print("[文案] 未配 Key，使用模板文案")
    print("  文案：", text)

    work = tempfile.mkdtemp(prefix="mix_")

    # 2) 配音 + 字幕
    print("[配音] EdgeTTS 合成…")
    mp3 = os.path.join(work, "voice.mp3")
    ass_abs = os.path.join(work, "sub.ass")
    asyncio.run(tts_with_subtitle(text, a.voice, a.rate, mp3, ass_abs, a.style, W, H))
    adur = audio_duration(mp3)
    print(f"  配音时长：{adur:.1f}s")

    # 3) 分配片段时长
    n = len(vids)
    trans_total = (n - 1) * a.trans
    seg_dur = max(1.2, (adur + trans_total) / n)
    print(f"[剪辑] {n} 段，每段 {seg_dur:.2f}s，转场 {a.trans}s")

    segs = []
    for i, v in enumerate(vids):
        dst = os.path.join(work, f"seg{i}.mp4")
        make_segment(v, dst, seg_dur, W, H)
        segs.append(dst)

    # 4) 拼接
    pool = [t.strip() for t in a.trans_pool.split(",") if t.strip()] or ["fade"]
    trans_list = [pool[i % len(pool)] for i in range(len(segs) - 1)]
    print(f"[拼接] 转场合成（{'/'.join(trans_list) or '无'}）…")
    joined = os.path.join(work, "joined.mp4")
    build_xfade(segs, joined, a.trans, transitions=trans_list)

    # 5) 混音 + 字幕
    print(f"[导出] 烧字幕（{a.style}）、混音（配音+BGM，原素材静音）…")
    finish(joined, mp3, ass_abs, out_path, a.bgm if a.bgm else None, work,
           bgm_vol=a.bgm_vol, duck=not a.no_duck, lufs=a.lufs)

    size_mb = os.path.getsize(out_path) / 1024 / 1024
    print(f"\n✅ 完成：{out_path}  ({size_mb:.1f} MB)")
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
