# -*- coding: utf-8 -*-
"""
门店混剪 · 命令行工具（CLI）
================================
和网页版共用同一套配置与渲染逻辑，适合在服务器上批量跑、或接到别的系统里调用。

用法示例：
  # 用配置里的 cucloud 大模型写文案 + fish.audio 克隆音色，出 3 条
  python cli.py --src ../素材 --count 3 --shop "老街砂锅" --sells "砂锅虾球,柠檬冰茶" --style 综艺黄字

  # 只看文案和 token 消耗，不渲染
  python cli.py --src ../素材 --count 3 --shop "老街砂锅" --dry-run

  # 不用 fish，走 EdgeTTS
  python cli.py --src ../素材 --count 3 --tts edge

  # 自己给文案
  python cli.py --src ../素材 --text "这家店的虾球真的绝了…"

参数取值说明见 --help。
"""
import argparse
import importlib.util
import json
import os
import random
import shutil
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.abspath(__file__))       # 服务版/
PARENT = os.path.dirname(BASE)                          # 门店混剪/
sys.path.insert(0, BASE)
sys.path.insert(0, PARENT)

import llm            # noqa: E402
import tts as tts_mod  # noqa: E402


def _load_module(name, path):
    """按路径加载中文名模块（门店混剪.py 无法直接 import）。"""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_cfg():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def collect_videos(src_dir):
    exts = ("mp4", "mov", "m4v", "avi", "mkv", "webm")
    files = []
    for e in exts:
        files += [os.path.join(src_dir, f) for f in os.listdir(src_dir)
                  if f.lower().endswith("." + e)]
    return sorted(set(files))


def pick_style_keys():
    """从 字幕样式 模块取可用样式名（用于 --help 提示与校验）。"""
    try:
        ss = _load_module("mixing_ss", os.path.join(PARENT, "字幕样式.py"))
        return list(ss.STYLE_PRESETS.keys())
    except Exception:
        return []


def build_ass_file(mixing, cues, style_key, out_path, width, height):
    """生成 ASS 并让 PlayRes 跟随输出尺寸（否则字幕坐标会错位）。"""
    ass_text = mixing.ss.cues_to_ass(cues, style_key)
    ass_text = ass_text.replace("PlayResX: 1080", f"PlayResX: {width}")
    ass_text = ass_text.replace("PlayResY: 1920", f"PlayResY: {height}")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(ass_text)
    return out_path


def render_one(mixing, text, vids, out_path, style_key, W, H, trans, n_clips,
               engine, fish_cfg, voice, rate, bgm, idx, total,
               trans_pool=None, bgm_vol=0.22, duck=True, lufs=-14.0):
    """生成单条成片。返回 dict（配音引擎/时长/片段数）。"""
    work = tempfile.mkdtemp(prefix=f"cli{idx:03d}_")
    try:
        # 1) 配音 + 字幕
        mp3 = os.path.join(work, "voice.mp3")
        cues, used, note = tts_mod.synthesize(
            text, mp3, engine=engine, fish_cfg=fish_cfg, voice=voice, rate=rate,
        )
        adur = tts_mod.probe_duration(mp3)
        if adur <= 0:
            raise RuntimeError("配音时长为 0")
        print(f"  配音：{note} | {adur:.1f}s")

        ass = build_ass_file(mixing, cues, style_key,
                             os.path.join(work, "sub.ass"), W, H)

        # 2) 抽片段（同一条成片内不重复用同一素材）
        n = min(n_clips, len(vids))
        chosen = random.sample(vids, n)
        seg_dur = max(1.2, (adur + (n - 1) * trans) / n)

        segs, seg_meta = [], []
        for i, v in enumerate(chosen):
            dst = os.path.join(work, f"seg{i}.mp4")
            _, meta = mixing.make_segment(v, dst, seg_dur, W, H, return_meta=True)
            seg_meta.append(meta)
            if not os.path.exists(dst) or os.path.getsize(dst) < 1000:
                raise RuntimeError(f"片段切取失败：{os.path.basename(v)}")
            segs.append(dst)

        # 3) 转场拼接（每段换一种转场）
        joined = os.path.join(work, "joined.mp4")
        pool = trans_pool or ["fade", "dissolve", "fadeblack", "wipeleft",
                              "slideup", "circleopen", "smoothleft", "wipeup"]
        trans_list = [pool[i % len(pool)] for i in range(len(segs) - 1)]
        mixing.build_xfade(segs, joined, trans, transitions=trans_list)

        # 4) 混音 + 烧字幕：原素材音轨丢弃，只留新配音(+BGM)并归一到 -14 LUFS
        mixing.finish(joined, mp3, ass, out_path, bgm or None, work,
                      bgm_vol=bgm_vol, duck=duck, lufs=lufs)

        if not os.path.exists(out_path) or os.path.getsize(out_path) < 10000:
            raise RuntimeError("成片输出异常")

        return {
            "engine": used,
            "voice_note": note,
            "audio_dur": round(adur, 2),
            "clips": [os.path.basename(c) for c in chosen],
            "segments": seg_meta,
            "size_mb": round(os.path.getsize(out_path) / 1048576, 2),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    styles = pick_style_keys()
    ap = argparse.ArgumentParser(
        description="门店混剪命令行：本地素材 + 配置的大模型 + fish.audio 克隆配音",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：python cli.py --src ../素材 --count 3 --shop 老街砂锅 --sells 砂锅虾球,柠檬冰茶",
    )
    ap.add_argument("--src", default=os.path.join(PARENT, "素材"), help="本地素材目录")
    ap.add_argument("--out", default=os.path.join(PARENT, "输出", "CLI"), help="成片输出目录")
    ap.add_argument("--count", type=int, default=3, help="生成几条（默认 3）")
    ap.add_argument("--clips", type=int, default=4, help="每条用几段素材（默认 4）")
    ap.add_argument("--shop", default="本店", help="店名")
    ap.add_argument("--sells", default="", help="卖点，逗号分隔")
    ap.add_argument("--tone", default="热情", help="语气：温暖/热情/专业/简洁")
    ap.add_argument("--text", default="", help="直接指定文案（跳过 AI，只出 1 条）")
    ap.add_argument("--style", default="经典白字",
                    help="字幕样式，可选：" + "/".join(styles))
    ap.add_argument("--tts", default="fish", choices=["fish", "edge"],
                    help="配音引擎：fish=克隆音色(默认)，edge=EdgeTTS")
    ap.add_argument("--voice", default="zh-CN-XiaoxiaoNeural", help="EdgeTTS 音色")
    ap.add_argument("--rate", default="+8%", help="EdgeTTS 语速")
    ap.add_argument("--size", default="1080x1920", help="输出尺寸")
    ap.add_argument("--trans", type=float, default=0.5, help="转场时长（秒）")
    ap.add_argument("--bgm", default="", help="背景音乐路径（可选）")
    ap.add_argument("--bgm-vol", type=float, default=0.22, dest="bgm_vol",
                    help="BGM 音量 0~1（默认 0.22，人声一开口会自动下压）")
    ap.add_argument("--no-duck", action="store_true", help="关闭 BGM 自动闪避")
    ap.add_argument("--lufs", type=float, default=-14.0, help="成片响度目标（默认 -14 LUFS）")
    ap.add_argument("--trans-pool", default="", dest="trans_pool",
                    help="转场类型池，逗号分隔；留空用内置轮换")
    ap.add_argument("--seed", type=int, default=0, help="随机种子（片段选择可复现）")
    ap.add_argument("--dry-run", action="store_true", help="只生成文案和 token 统计，不渲染")
    a = ap.parse_args()

    if styles and a.style not in styles:
        sys.exit(f"未知样式 {a.style}。可选：{', '.join(styles)}")
    W, H = [int(x) for x in a.size.lower().split("x")]
    if a.seed:
        random.seed(a.seed)

    cfg = load_cfg()
    fish_cfg = dict(cfg.get("fish", {}))

    # ---------- 素材 ----------
    src = a.src if os.path.isabs(a.src) else os.path.join(os.getcwd(), a.src)
    if not os.path.isdir(src):
        sys.exit(f"素材目录不存在：{src}")
    vids = collect_videos(src)
    if not vids:
        sys.exit(f"素材目录里没有视频：{src}")
    print(f"[素材] {len(vids)} 条：{', '.join(os.path.basename(v) for v in vids[:8])}"
          + (" …" if len(vids) > 8 else ""))

    # ---------- 文案 ----------
    t0 = time.time()
    if a.text:
        texts = [a.text]
        source, note, usage = "custom", None, {"prompt_tokens": 0, "completion_tokens": 0,
                                              "total_tokens": 0, "model": "-"}
        print("[文案] 使用 --text 指定文案")
    else:
        print(f"[文案] 调用大模型（{cfg['llm']['provider']} / {cfg['llm']['model']}）…")
        texts, source, note, usage = llm.generate_copy(
            a.shop, a.sells, a.tone, count=a.count, return_usage=True)
        if note:
            print(f"[文案] ! {note}")

    print(f"[文案] 来源 {source}，{len(texts)} 条")
    for i, t in enumerate(texts, 1):
        print(f"  {i}. {t}")

    print(f"[Token] prompt={usage['prompt_tokens']}  completion={usage['completion_tokens']}  "
          f"total={usage['total_tokens']}  model={usage['model']}")

    if a.dry_run:
        print("\n[dry-run] 只输出文案与 token，不渲染。去掉 --dry-run 即可出片。")
        return

    # ---------- 渲染 ----------
    mixing = _load_module("mixing", os.path.join(PARENT, "门店混剪.py"))
    out_dir = a.out if os.path.isabs(a.out) else os.path.join(os.getcwd(), a.out)
    os.makedirs(out_dir, exist_ok=True)

    records = []
    ok = 0
    for i, text in enumerate(texts, 1):
        name = f"{i:03d}.mp4"
        dst = os.path.join(out_dir, name)
        print(f"\n[{i}/{len(texts)}] 渲染中…")
        try:
            r = render_one(mixing, text, vids, dst, a.style, W, H, a.trans, a.clips,
                           a.tts, fish_cfg, a.voice, a.rate, a.bgm, i, len(texts),
                           trans_pool=[t.strip() for t in a.trans_pool.split(",") if t.strip()] or None,
                           bgm_vol=a.bgm_vol, duck=not a.no_duck, lufs=a.lufs)
            r.update({"no": i, "file": name, "text": text})
            records.append(r)
            ok += 1
            print(f"  ✅ {name}  {r['size_mb']} MB  "
                  f"（{r['engine']}，{r['audio_dur']}s，{len(r['clips'])} 段）")
        except Exception as e:
            print(f"  ❌ 第 {i} 条失败：{e}")

    # ---------- 汇总 ----------
    elapsed = time.time() - t0
    manifest = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "shop": a.shop, "sells": a.sells, "tone": a.tone,
        "style": a.style, "size": a.size, "tts": a.tts,
        "copy_source": source, "usage": usage,
        "requested": len(texts), "produced": ok,
        "elapsed_sec": round(elapsed, 1),
        "items": records,
    }
    with open(os.path.join(out_dir, "_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"\n{'=' * 46}")
    print(f"完成 {ok}/{len(texts)} 条  →  {out_dir}")
    print(f"Token 消耗：total={usage['total_tokens']} "
          f"(prompt {usage['prompt_tokens']} + completion {usage['completion_tokens']})")
    print(f"耗时 {elapsed:.0f}s，清单：_manifest.json")


if __name__ == "__main__":
    main()
