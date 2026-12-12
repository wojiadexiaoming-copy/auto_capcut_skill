# -*- coding: utf-8 -*-
"""
批量混剪：一次生成 N 条不同的竖屏探店成片
=========================================
思路：
  1) 预生成「片段池」——把每条素材按不同起点各裁一段统一规格的竖屏小片，
     之后所有成片都从这里取片段，避免每条都解码 4K 素材（这是提速关键）。
  2) 每条成片：随机文案 + 随机素材组合/顺序 + 随机音色语速 -> TTS 配音 + 字幕
     -> 一次编码完成 转场拼接 + 烧字幕 + 混音。

用法：
    python 批量混剪.py --count 100
    python 批量混剪.py --count 100 --jobs 2      # 两路并行
    python 批量混剪.py --count 10 --rebuild-pool # 重建片段池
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
import time

try:
    import edge_tts
except ImportError:
    sys.exit("缺少依赖：pip install edge-tts")

import 字幕样式 as ss

BASE = os.path.dirname(os.path.abspath(__file__))
ASCII_DIR = r"C:\temp\mixsub"      # 字幕滤镜对含 ~ 的短路径兼容差，统一放纯 ASCII 目录
W, H, FPS = 1080, 1920, 25
POOL_SEG = 4.6                     # 池片段长度（秒），需 >= 成片里每段的最大时长
VOICES = [
    "zh-CN-XiaoxiaoNeural", "zh-CN-XiaoyiNeural", "zh-CN-YunjianNeural",
    "zh-CN-YunxiNeural", "zh-CN-YunxiaNeural", "zh-CN-YunyangNeural",
    "zh-CN-liaoning-XiaobeiNeural", "zh-CN-shaanxi-XiaoniNeural",
]
TRANSITIONS = ["fade", "dissolve", "fadeblack", "wipeleft", "slideup",
               "circleopen", "smoothleft", "wipeup"]
# 部分素材自带原作者的烧制字幕，出片会和我们的字幕打架 -> 定向裁掉那条边
# 文件名前缀: ("top"|"bottom", 裁掉比例)
CLEAN = {
    "03_": ("bottom", 0.32),   # 底部有滚动原生字幕（位置偏高，需多裁）
    "05_": ("top", 0.24),      # 顶部有配方文字
}


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def ffprobe_dur(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path])
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


# ---------------- 片段池 ----------------
def build_pool(src_dir, pool_dir, step=1.2):
    os.makedirs(pool_dir, exist_ok=True)
    vids = []
    for e in ("mp4", "mov", "MP4", "MOV", "mkv", "avi"):
        vids += glob.glob(os.path.join(src_dir, f"*.{e}"))
    vids = sorted(set(vids))
    if not vids:
        sys.exit(f"素材目录为空：{src_dir}")

    tasks = []
    for vi, v in enumerate(vids):
        dur = ffprobe_dur(v)
        t = 0.0
        k = 0
        while t + POOL_SEG <= dur - 0.05:
            tasks.append((vi, v, t, k))
            t += step
            k += 1

    print(f"片段池：{len(vids)} 条素材 -> {len(tasks)} 个片段，开始生成…")
    meta = []
    for i, (vi, v, start, k) in enumerate(tasks, 1):
        dst = os.path.join(pool_dir, f"s{vi:02d}_{k:02d}.mp4")
        meta.append({"file": os.path.basename(dst), "src": os.path.basename(v), "src_idx": vi, "start": start})
        if os.path.exists(dst) and os.path.getsize(dst) > 20000:
            continue
        clean_vf = ""
        for pre, (side, ratio) in CLEAN.items():
            if os.path.basename(v).startswith(pre):
                if side == "bottom":
                    clean_vf = f"crop=iw:ih*{1-ratio:.3f}:0:0,"
                else:
                    clean_vf = f"crop=iw:ih*{1-ratio:.3f}:0:ih*{ratio:.3f},"
                break
        vf = (f"{clean_vf}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
              f"setsar=1,fps={FPS},format=yuv420p")
        r = run(["ffmpeg", "-y", "-ss", f"{start}", "-i", v, "-t", f"{POOL_SEG}",
                 "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "21", dst])
        if r.returncode != 0:
            print(f"  ! 片段失败 {os.path.basename(v)}@{start}s")
        if i % 10 == 0 or i == len(tasks):
            print(f"  片段 {i}/{len(tasks)}")
    with open(os.path.join(pool_dir, "pool.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    ok = len([m for m in meta if os.path.exists(os.path.join(pool_dir, m["file"]))])
    print(f"片段池就绪：{ok} 个可用片段\n")
    return meta


# ---------------- TTS ----------------
async def _tts_once(text, voice, rate, mp3, ass_path, style_key):
    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="SentenceBoundary")
    cues = []
    with open(mp3, "wb") as f:
        async for ch in comm.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "SentenceBoundary":
                cues.append(ch)
    if not cues:
        comm2 = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
        async for ch in comm2.stream():
            if ch["type"] == "WordBoundary":
                cues.append(ch)
    if not cues:
        raise RuntimeError("没有拿到时间戳")
    ss.build_ass(cues, style_key, ass_path)


def tts(text, voice, rate, mp3, ass_path, style_key, retry=3):
    last = None
    for i in range(retry):
        try:
            asyncio.run(_tts_once(text, voice, rate, mp3, ass_path, style_key))
            if os.path.getsize(mp3) > 1000:
                return True
            last = "音频为空"
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    print(f"  ! TTS 失败({last})，改用备用音色")
    return False


def _ts(ticks):
    ms = ticks / 10000.0
    h = int(ms // 3600000); ms %= 3600000
    m = int(ms // 60000); ms %= 60000
    s = int(ms // 1000); ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{int(ms):03d}"


def _format_cue(text, max_len=9):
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
    return text[:best] + "\n" + text[best:]


def sentence_cues_to_srt(cues, max_chars=9):
    out, idx, prev_end = [], 1, -1
    for c in cues:
        st, dur, txt = c["offset"], c["duration"], c["text"]
        if st < prev_end:
            st = prev_end
        subs = re.findall(r"[^，。！？；：、,.!?;:]+[，。！？；：、,.!?;:]*", txt)
        subs = [s for s in subs if s.strip()] or [txt]
        total = sum(len(s) for s in subs) or 1
        cur = st
        for s in subs:
            seg = dur * (len(s) / total)
            disp = s.strip() if len(s.strip()) <= max_chars else _format_cue(s, max_chars)
            out.append(f"{idx}\n{_ts(cur)} --> {_ts(cur + seg)}\n{disp}\n")
            idx += 1
            cur += seg
        prev_end = st + dur
    return "\n".join(out)


# ---------------- 单条成片 ----------------
def make_one(idx, text, pool, pool_dir, out_dir, tmp_dir, style_key="经典白字", nseg=5, trans=0.5):
    tag = f"b{idx:03d}"
    mp3 = os.path.join(tmp_dir, tag + ".mp3")
    ass_local = os.path.join(tmp_dir, tag + ".ass")

    voice = random.choice(VOICES)
    rate = random.choice(["+0%", "+2%", "+5%", "+8%"])
    if not tts(text, voice, rate, mp3, ass_local, style_key):
        voice = "zh-CN-XiaoxiaoNeural"
        if not tts(text, voice, "+10%", mp3, ass_local, style_key):
            raise RuntimeError("TTS 连续失败")

    adur = ffprobe_dur(mp3)
    if adur <= 0:
        raise RuntimeError("音频时长为 0")

    # 段数自适应：让每个镜头停留 2.6~3.3 秒，太快会显得碎
    nseg = min(6, max(4, round((adur + 2.0) / 3.3)))
    seg = max(1.8, (adur + (nseg - 1) * trans) / nseg)

    # 挑选片段：尽量来自不同素材、不同起点
    by_src = {}
    for m in pool:
        by_src.setdefault(m["src_idx"], []).append(m)
    src_keys = list(by_src.keys())
    if len(src_keys) >= nseg:
        chosen_src = random.sample(src_keys, nseg)
    else:
        chosen_src = random.choices(src_keys, k=nseg)
    clips, used = [], []
    for si in chosen_src:
        cands = [m for m in by_src[si] if m["file"] not in used]
        if not cands:
            cands = by_src[si]
        m = random.choice(cands)
        clips.append(os.path.join(pool_dir, m["file"]))
        used.append(m["file"])

    # 字幕拷到 ASCII 目录，规避短路径问题
    os.makedirs(ASCII_DIR, exist_ok=True)
    ass_ascii = os.path.join(ASCII_DIR, tag + ".ass")
    shutil.copy(ass_local, ass_ascii)
    sub_esc = ass_ascii.replace("\\", "/").replace(":", "\\:")

    inputs = []
    for c in clips:
        inputs += ["-i", c]
    inputs += ["-i", mp3]

    fc = []
    for i in range(nseg):
        fc.append(f"[{i}:v]format=yuv420p,settb=AVTB,trim=start=0:duration={seg:.3f},"
                  f"setpts=PTS-STARTPTS,fps={FPS},setsar=1[v{i}]")
    prev = "[v0]"
    accum = seg
    # 每段换一种转场，避免整条片子一个 fade 到底
    trs = [TRANSITIONS[i % len(TRANSITIONS)] for i in range(nseg - 1)]
    for i in range(1, nseg):
        T = max(0.15, min(trans, seg * 0.45))
        offset = max(0.01, accum - T)
        outl = f"[x{i}]"
        fc.append(f"{prev}[v{i}]xfade=transition={trs[i - 1]}:duration={T:.3f}:"
                  f"offset={offset:.3f}{outl}")
        prev = outl
        accum = accum + seg - T
    # 样式已写进 ASS 文件本身，直接用 ass 滤镜（不再 force_style）
    fc.append(f"{prev}ass='{sub_esc}'[vout]")
    # 音轨只有新配音：响度归一到平台标准，杜绝忽大忽小
    fc.append(f"[{nseg}:a]apad,atrim=0:{accum:.3f},asetpts=PTS-STARTPTS,"
              f"aresample=48000,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
              f"alimiter=limit=0.84:level=disabled[ao]")

    out_path = os.path.join(out_dir, f"{idx:03d}.mp4")
    cmd = (["ffmpeg", "-y"] + inputs +
           ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[ao]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-shortest", "-pix_fmt", "yuv420p",
            out_path])
    r = run(cmd, cwd=tmp_dir)
    if r.returncode != 0:
        raise RuntimeError("合成失败：" + r.stderr[-600:])

    rec = {
        "no": idx, "file": os.path.basename(out_path), "dur": round(accum, 2),
        "style": ",".join(trs), "voice": voice, "rate": rate,
        "clips": [os.path.basename(c) for c in clips], "text": text,
    }
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(BASE, "素材"))
    ap.add_argument("--pool", default=os.path.join(BASE, "片段池"))
    ap.add_argument("--copy", default=os.path.join(BASE, "文案100条.txt"))
    ap.add_argument("--out", default=os.path.join(BASE, "输出", "批量100条"))
    ap.add_argument("--count", type=int, default=100)
    ap.add_argument("--start", type=int, default=1, help="从第几条开始（断点续跑）")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--rebuild-pool", action="store_true")
    ap.add_argument("--style", default="random",
                    help="字幕样式名，或 random=每条随机。可选：" + "/".join(ss.STYLE_PRESETS))
    ap.add_argument("--draft", action="store_true",
                    help="同时导出可在剪映里二次精修的草稿工程（默认关）")
    ap.add_argument("--draft-dir", default=os.path.join(BASE, "输出", "剪映草稿"),
                    help="剪映草稿输出根目录")
    a = ap.parse_args()

    # 确定每条用的样式
    style_names = list(ss.STYLE_PRESETS.keys())
    if a.style == "random":
        style_seq = [random.choice(style_names) for _ in range(a.count)]
    elif a.style in style_names:
        style_seq = [a.style] * a.count
    else:
        sys.exit(f"未知样式 {a.style}。可选：{', '.join(style_names)} 或 random")
    print(f"字幕样式：{a.style}\n")

    os.makedirs(a.out, exist_ok=True)
    tmp_dir = os.path.join(BASE, ".tmp_batch")
    os.makedirs(tmp_dir, exist_ok=True)

    texts = [l.strip() for l in open(a.copy, encoding="utf-8") if l.strip()]

    pool_json = os.path.join(a.pool, "pool.json")
    if a.rebuild_pool or not os.path.exists(pool_json):
        pool = build_pool(a.src, a.pool)
    else:
        pool = json.load(open(pool_json, encoding="utf-8"))
        pool = [m for m in pool if os.path.exists(os.path.join(a.pool, m["file"]))]
        print(f"复用片段池：{len(pool)} 个片段\n")

    random.seed(20261211)
    plan = []
    for i in range(a.start, a.start + a.count):
        plan.append((i, texts[(i - 1) % len(texts)]))

    manifest_path = os.path.join(a.out, "manifest.json")
    done = []
    if os.path.exists(manifest_path):
        try:
            done = json.load(open(manifest_path, encoding="utf-8"))
        except Exception:
            done = []

    t0 = time.time()
    ok_n = 0
    for k, (no, text) in enumerate(plan, 1):
        out_path = os.path.join(a.out, f"{no:03d}.mp4")
        exists = os.path.exists(out_path) and os.path.getsize(out_path) > 100000
        if exists:
            print(f"[{k}/{len(plan)}] {no:03d} 已存在，跳过")
            ok_n += 1
            # 已存在的成片，若开了 --draft 且草稿缺失，补导草稿
            if a.draft and not any(no == d.get("no") and d.get("draft") and
                                   os.path.isdir(d["draft"]) for d in done):
                try:
                    rec = next(d for d in done if d.get("no") == no)
                    import 剪映草稿导出 as jy
                    dp = jy.export_draft(rec, a.pool, tmp_dir, a.draft_dir,
                                         style_key=rec.get("sub_style", "经典白字"))
                    rec["draft"] = dp
                    with open(manifest_path, "w", encoding="utf-8") as f:
                        json.dump(sorted(done, key=lambda x: x["no"]), f, ensure_ascii=False, indent=1)
                    print(f"      └ 剪映草稿已补导: {os.path.basename(dp)}")
                except Exception as e:
                    print(f"      └ 草稿补导失败: {e}")
            continue
        st = time.time()
        style_key = style_seq[k - 1]
        try:
            rec = make_one(no, text, pool, a.pool, a.out, tmp_dir, style_key=style_key)
            rec["sub_style"] = style_key
            # 同时导出剪映草稿
            if a.draft:
                try:
                    import 剪映草稿导出 as jy
                    rec["draft"] = jy.export_draft(
                        rec, a.pool, tmp_dir, a.draft_dir, style_key=style_key)
                except Exception as e:
                    print(f"      └ 草稿导出失败: {e}")
            ok_n += 1
            done = [d for d in done if d.get("no") != no] + [rec]
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(sorted(done, key=lambda x: x["no"]), f, ensure_ascii=False, indent=1)
            print(f"[{k}/{len(plan)}] {no:03d} ✓ {rec['dur']}s {rec['voice'].split('-')[2]:<18} "
                  f"{style_key:<6} {time.time()-st:.1f}s  {text[:18]}…")
        except Exception as e:
            print(f"[{k}/{len(plan)}] {no:03d} ✗ {e}")

    el = time.time() - t0
    print(f"\n完成 {ok_n}/{len(plan)} 条，用时 {el/60:.1f} 分钟，输出：{a.out}")


if __name__ == "__main__":
    main()
