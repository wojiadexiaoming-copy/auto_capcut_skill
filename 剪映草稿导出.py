# -*- coding: utf-8 -*-
"""
剪映草稿导出 —— 把批量混剪的成片还原成「可在剪映里二次精修」的工程
====================================================================
取长补短：
  · 我们的 ffmpeg 成片 = 字幕烧死、批量快、直接能发
  · 剪映草稿工程     = 字幕/片段可编辑、能加花字转场特效、需剪映精修导出
  本模块生成后者，与 MP4 互补。

设计要点（针对 pyJianYingDraft 0.3.x 新版 API）：
  · 用 append_track(TrackSpec(...)) 而非旧版 add_track
  · 素材拷贝进草稿 assets 目录，100% 自包含，不会「素材丢失」
  · 字幕从 ASS 的 Dialogue 还原成可编辑 TextSegment，样式映射我们的 8 种预设
  · 不依赖 Gemini / Fish Audio，纯本地

对外接口：
  export_draft(rec, pool_dir, tmp_dir, drafts_root, style_key, trans=0.5)
      rec 来自批量脚本 make_one 的返回值
      返回草稿目录路径

  build_draft_from_clips(name, clips, voice_mp3, ass_path, out_root,
                         style_key, w, h, trans, seg_dur)
      更底层：直接给片段列表/配音/ASS 生成草稿
"""
import os
import re
import json
import shutil

try:
    import pyJianYingDraft as draft
except ImportError:
    raise SystemExit("缺少依赖：pip install pyJianYingDraft")

from 字幕样式 import STYLE_PRESETS

W, H = 1080, 1920
FPS = 30


def _sec(x):
    """新版 pyJianYingDraft 的 trange 传浮点会被取整成整秒，必须传 'x.xxxs' 字符串。"""
    return f"{float(x):.3f}s"


def _hex_rgb(s):
    """#RRGGBB -> (r,g,b) 0~1 浮点，剪映 TextStyle 用"""
    s = s.lstrip("#")
    if len(s) != 6:
        return (1.0, 1.0, 1.0)
    return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _ass_time_to_sec(t):
    """ASS H:MM:SS.cc -> 秒"""
    try:
        h, m, s = t.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        return 0.0


def parse_ass_dialogues(ass_path):
    """从 ASS 里读出 [(start_sec, end_sec, 干净文本), ...]
    去掉 {...} 动画标签，把 \\N 换成真实换行。"""
    out = []
    if not os.path.exists(ass_path):
        return out
    pat = re.compile(r"^Dialogue:\s*\d+,\s*([\d:.]+),\s*([\d:.]+),\s*([^,]*),.*?,,(.*)$")
    with open(ass_path, encoding="utf-8") as f:
        for line in f:
            if not line.startswith("Dialogue:"):
                continue
            m = pat.match(line.rstrip("\n"))
            if not m:
                continue
            st, en, _style, text = m.groups()
            text = re.sub(r"\{[^}]*\}", "", text)       # 去 {\fad...} 等标签
            text = text.replace(r"\N", "\n").replace("\\n", "\n")
            text = text.strip()
            if text:
                out.append((_ass_time_to_sec(st), _ass_time_to_sec(en), text))
    return out


def _style_from_preset(style_key):
    """把我们的 ASS 预设映射成剪映的 TextStyle / Border / Background / 位置 / 动画"""
    p = STYLE_PRESETS.get(style_key, STYLE_PRESETS["经典白字"])
    color = _hex_rgb(p["primary"])
    outline_rgb = _hex_rgb(p["outline"])

    # 剪映对齐：0 左 / 1 中 / 2 右；ASS 8=顶部 5=正中 2=底部
    align = 1
    transform_y = -0.78          # 底部安全区（负值越靠下）
    if p["align"] == 8:
        transform_y = 0.72       # 顶部
    elif p["align"] == 5:
        transform_y = 0.0        # 正中

    # 入场动画映射
    intro = None
    if p.get("anim") == "pop":
        intro = draft.TextIntro.向上弹入
    elif p.get("anim") == "rise":
        intro = draft.TextIntro.向上滑动
    elif p.get("anim") == "fade":
        intro = draft.TextIntro.向上露出   # 轻盈入场，接近淡入观感
    if p.get("effect") == "typewriter":
        intro = draft.TextIntro.打字机_I

    return {
        "style": draft.TextStyle(
            size=8.0 if p["size"] >= 50 else 7.0,
            bold=p["bold"], color=color, align=align,
            auto_wrapping=True, max_line_width=0.86,
        ),
        "border": draft.TextBorder(color=outline_rgb, width=max(20.0, p["outline_w"] * 8)),
        "background": (draft.TextBackground(color="#000000", alpha=0.35, round_radius=0.08)
                       if p.get("border") == 3 else None),
        "clip": draft.ClipSettings(transform_y=transform_y),
        "intro": intro,
    }


def _pick_transition(name=None):
    """把 ffmpeg 的 xfade 转场名 / 随意中文名映射到剪映 TransitionType。
    映射不到就退化为「叠化」，保证草稿一定能生成。"""
    tt = draft.TransitionType
    table = {
        "fade": "叠化", "fadeblack": "淡出黑场", "fadewhite": "闪白",
        "dissolve": "叠化", "slideleft": "向左滑动", "slideright": "向右滑动",
        "slideup": "向上滑动", "slidedown": "向下滑动",
        "wipeleft": "向左擦除", "wiperight": "向右擦除",
        "circleopen": "圆形扫描", "smoothleft": "向左缓入", "smoothright": "向右缓入",
    }
    cand = table.get((name or "").lower())
    if not cand:
        cand = "叠化"
    # 精确名
    if hasattr(tt, cand):
        return getattr(tt, cand)
    # 退化为第一个含关键字的
    for k in dir(tt):
        if k.startswith("_"):
            continue
        if cand in k or (cand == "叠化" and ("叠化" in k or "溶解" in k)):
            return getattr(tt, k)
    # 终极兜底
    for k in dir(tt):
        if not k.startswith("_"):
            return getattr(tt, k)
    return None


def build_draft_from_clips(name, clips, voice_mp3, ass_path, out_root,
                           style_key="经典白字", trans=0.5, seg_dur=None,
                           trans_name=None, width=W, height=H):
    """底层：用片段序列 + 配音 + ASS 字幕生成一个剪映草稿，返回草稿目录。"""
    os.makedirs(out_root, exist_ok=True)
    folder = draft.DraftFolder(out_root)
    # 名字做 ASCII 净化，避免个别版本对中文目录名兼容差
    safe = re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "draft"
    # 彻底清理同名旧草稿，避免 allow_replace 叠加导致 SegmentOverlap
    old = os.path.join(out_root, safe)
    if os.path.isdir(old):
        shutil.rmtree(old, ignore_errors=True)
    script = folder.create_draft(safe, width=width, height=height, fps=FPS, allow_replace=True)

    script.append_track(draft.TrackSpec(draft.TrackType.video, "VideoTrack"))
    script.append_track(draft.TrackSpec(draft.TrackType.audio, "VoiceoverTrack"))
    script.append_track(draft.TrackSpec(draft.TrackType.text, "SubtitleTrack"))

    # ---- 素材自包含：拷贝片段与配音到 assets ----
    draft_dir = os.path.join(out_root, safe)
    assets = os.path.join(draft_dir, "assets")
    os.makedirs(assets, exist_ok=True)

    voice_copy = None
    if voice_mp3 and os.path.exists(voice_mp3):
        voice_copy = os.path.join(assets, "voiceover.mp3")
        shutil.copyfile(voice_mp3, voice_copy)

    # ---- 视频轨：首尾相接铺满（草稿不支持 xfade 式重叠，转场用 add_transition）----
    t = 0.0
    segs = []
    for i, clip in enumerate(clips):
        if not os.path.exists(clip):
            continue
        dur = seg_dur if seg_dur else _probe_dur(clip)
        if dur <= 0:
            dur = 3.0
        base = os.path.basename(clip)
        dst = os.path.join(assets, f"clip_{i:02d}_{base}")
        if not os.path.exists(dst):
            shutil.copyfile(clip, dst)

        mat = draft.VideoMaterial(dst)
        seg = draft.VideoSegment(mat, draft.trange(_sec(t), _sec(dur)))
        # 注：剪映草稿的转场会让相邻段在边界处共享时间，直接叠加 add_transition
        # 会触发 SegmentOverlap。草稿的价值在「可精修字幕/片段」，转场留给 ffmpeg 成片，
        # 用户如需转场可在剪映里手动加。故这里不自动加转场，保证草稿稳定生成。
        script.add_segment(seg, "VideoTrack")
        segs.append(seg)
        t += dur

    total = max(t, 1.0)

    # ---- 配音轨 ----
    if voice_copy:
        vmat = draft.AudioMaterial(voice_copy)
        vdur = min(_probe_dur(voice_copy) or total, total)
        vseg = draft.AudioSegment(vmat, draft.trange(_sec(0), _sec(vdur)))
        script.add_segment(vseg, "VoiceoverTrack")

    # ---- 字幕轨：ASS 还原成可编辑文本段 ----
    dls = parse_ass_dialogues(ass_path)
    st = _style_from_preset(style_key)
    for (a, b, txt) in dls:
        a = max(0.0, a)
        if b <= a:
            b = a + 0.5
        # 防止重叠
        b = min(b, total)
        if b <= a:
            continue
        kwargs = dict(style=st["style"], border=st["border"], clip_settings=st["clip"])
        if st["background"]:
            kwargs["background"] = st["background"]
        try:
            tseg = draft.TextSegment(txt, draft.trange(_sec(a), _sec(b - a)), **kwargs)
            if st["intro"]:
                try:
                    tseg.add_animation(st["intro"], duration=0.4)
                except Exception:
                    pass
            script.add_segment(tseg, "SubtitleTrack")
        except Exception as e:
            print(f"  [草稿] 字幕写入失败({txt[:10]}): {e}")

    script.save()
    return draft_dir


def _probe_dur(path):
    import subprocess
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def export_draft(rec, pool_dir, tmp_dir, drafts_root, style_key="经典白字",
                 trans=0.5, seg_dur=None):
    """给批量脚本的一条成片补导剪映草稿。rec 为 make_one 返回值。
    tmp_dir 里应有 b{no:03d}.ass 和 b{no:03d}.mp3。"""
    idx = rec["no"]
    tag = f"b{idx:03d}"
    ass_path = os.path.join(tmp_dir, tag + ".ass")
    mp3_path = os.path.join(tmp_dir, tag + ".mp3")
    clips = [os.path.join(pool_dir, c) if not os.path.isabs(c) else c
             for c in rec["clips"]]
    name = f"{idx:03d}_{rec.get('text', '')[:12]}"
    # 从成片时长反推每段停留时长，保证草稿节奏与 MP4 一致
    if seg_dur is None and rec.get("dur") and clips:
        n = len(clips)
        seg_dur = (float(rec["dur"]) + (n - 1) * trans) / n
    return build_draft_from_clips(
        name, clips, mp3_path, ass_path, drafts_root,
        style_key=style_key, trans=trans, seg_dur=seg_dur,
        trans_name=rec.get("style"))


if __name__ == "__main__":
    import sys
    # 单独补导一条：python 剪映草稿导出.py <序号> <样式名>
    no = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    style = sys.argv[2] if len(sys.argv) > 2 else "经典白字"
    base = os.path.dirname(os.path.abspath(__file__))
    manifest = json.load(open(os.path.join(base, "输出", "批量100条", "manifest.json"), encoding="utf-8")) \
        if os.path.exists(os.path.join(base, "输出", "批量100条", "manifest.json")) else []
    rec = next((r for r in manifest if r["no"] == no), None)
    if not rec:
        raise SystemExit(f"manifest 里没有第 {no} 条")
    out = os.path.join(base, "输出", "剪映草稿")
    p = export_draft(rec, os.path.join(base, "片段池"), os.path.join(base, ".tmp_batch"),
                     out, style_key=style, trans=0.5)
    print("草稿已生成:", p)
