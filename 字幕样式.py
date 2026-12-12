# -*- coding: utf-8 -*-
"""
字幕样式库 —— 剪映风格的 ASS 字幕
====================================
为什么用 ASS 而不是 SRT：
  SRT 只能存纯文本，样式靠 ffmpeg force_style 统一套，做不出花字和动画；
  ASS 可以在文件里定义 字体/字号/主色/描边/阴影/背景块，还支持
  \\fad（淡入淡出）、\\t（缩放弹出）、\\move（位移）、\\kf（逐字）等动画标签。

对外接口：
    list_styles()                       列出所有预设样式（名称 + 说明）
    cues_to_ass(cues, style_key)        把 TTS 时间戳转成 ASS 文本
    build_ass(cues, style_key, path)    直接写 ASS 文件

cues 格式（来自 edge-tts 的 SentenceBoundary 事件）：
    [{"offset": 1000000, "duration": 2500000, "text": "文字"}, ...]
    单位是 100ns ticks（1 秒 = 10,000,000 ticks）
"""
import re


def ass_color(hex_color, alpha=0):
    """#RRGGBB -> ASS 的 &HAABBGGRR（注意 ASS 是 BGR 顺序）。alpha: 0=不透明, 255=全透明"""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "&H00FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


# ---------------------------------------------------------------------------
# 剪映常见字幕预设。改这里就能加样式，字段含义见下方注释。
#   primary    主文字色        outline   描边色       back      阴影/背景块色
#   outline_w  描边宽度(px)    shadow    阴影距离    bold      是否加粗
#   align      ASS 对齐：2=底部居中 8=顶部居中 5=正中 1/3=底部左右
#   margin_v   距底/顶边距(px) border    1=描边 3=不透明背景块
#   anim       none/fade/pop/rise         effect   normal/typewriter
# ---------------------------------------------------------------------------
STYLE_PRESETS = {
    "经典白字": dict(
        desc="白字黑描边，底部安全区，最百搭",
        font="Microsoft YaHei", size=56, primary="#FFFFFF", outline="#000000",
        back="#000000", bold=True, outline_w=4, shadow=1,
        align=2, margin_v=260, border=1, anim="fade", effect="normal"),

    "综艺黄字": dict(
        desc="亮黄粗字+黑边，弹出动画，抖音爆款感",
        font="Microsoft YaHei", size=64, primary="#FFD54A", outline="#1A1A1A",
        back="#000000", bold=True, outline_w=6, shadow=2,
        align=2, margin_v=260, border=1, anim="pop", effect="normal"),

    "红字醒目": dict(
        desc="红字白描边，促销/价格信息一眼看到",
        font="Microsoft YaHei", size=58, primary="#FF3B3B", outline="#FFFFFF",
        back="#000000", bold=True, outline_w=5, shadow=2,
        align=2, margin_v=260, border=1, anim="pop", effect="normal"),

    "底部色块": dict(
        desc="白字+半透明黑底条，画面复杂时最清晰",
        font="Microsoft YaHei", size=54, primary="#FFFFFF", outline="#000000",
        back="#000000", bold=True, outline_w=1, shadow=0,
        align=2, margin_v=250, border=3, anim="fade", effect="normal"),

    "顶部标题": dict(
        desc="顶部居中大字，适合做开场/门店名",
        font="Microsoft YaHei", size=52, primary="#FFFFFF", outline="#000000",
        back="#000000", bold=True, outline_w=5, shadow=2,
        align=8, margin_v=300, border=1, anim="fade", effect="normal"),

    "居中花字": dict(
        desc="正中粉字白边，情绪金句/强调",
        font="Microsoft YaHei", size=66, primary="#FF6FB5", outline="#FFFFFF",
        back="#000000", bold=True, outline_w=5, shadow=2,
        align=5, margin_v=0, border=1, anim="pop", effect="normal"),

    "青色清新": dict(
        desc="薄荷绿+深描边，清爽夏天感",
        font="Microsoft YaHei", size=56, primary="#5FF0D0", outline="#0A3B33",
        back="#000000", bold=True, outline_w=5, shadow=1,
        align=2, margin_v=260, border=1, anim="fade", effect="normal"),

    "打字机": dict(
        desc="逐字出现，适合悬念/清单式口播",
        font="Microsoft YaHei", size=56, primary="#FFFFFF", outline="#000000",
        back="#000000", bold=True, outline_w=4, shadow=1,
        align=2, margin_v=260, border=1, anim="fade", effect="typewriter"),
}


def list_styles():
    return {k: v["desc"] for k, v in STYLE_PRESETS.items()}


def ass_time(ticks):
    """100ns ticks -> ASS 时间戳  H:MM:SS.cc"""
    ms = ticks / 10000.0
    h = int(ms // 3600000); ms %= 3600000
    m = int(ms // 60000); ms %= 60000
    s = ms / 1000.0
    return f"{h}:{m:02d}:{s:05.2f}"


def _punct_split(text):
    """按中文标点切成短句（标点留在句尾）"""
    parts = re.findall(r"[^，。！？；：、,.!?;:]+[，。！？；：、,.!?;:]*", text)
    return [p for p in parts if p.strip()] or [text]


def _two_lines(text, max_chars=12):
    """把一句排成最多两行，优先在标点断；只比上限长一点就不硬断，避免把词切碎"""
    text = text.strip()
    if len(text) <= max_chars + 2:
        return text
    punct = "，。！？；：、,.!?;:"
    mid = len(text) // 2
    best = None
    for off in range(0, max_chars + 2):
        for idx in (mid - off, mid + off):
            if 1 <= idx < len(text) and text[idx - 1] in punct:
                best = idx
                break
        if best is not None:
            break
    if best is None:
        best = min(max(mid, 1), max_chars)
    return text[:best] + r"\N" + text[best:]


def _anim_tag(anim):
    """动画标签，放在每行文本最前面的 {} 里"""
    if anim == "fade":
        return r"{\fad(220,220)}"
    if anim == "pop":
        return r"{\fscx128\fscy128\t(0,300,\fscx100\fscy100)\fad(100,100)}"
    if anim == "rise":
        return r"{\move(0,26,0,0,0,320)\fad(120,120)}"
    return ""


def cues_to_ass(cues, style_key="经典白字"):
    """TTS 时间戳 -> ASS 文本。字幕按标点切短句，每行不超宽，时间不重叠。"""
    if style_key not in STYLE_PRESETS:
        raise KeyError(f"未知样式 {style_key}，可选：{', '.join(STYLE_PRESETS)}")
    st = STYLE_PRESETS[style_key]
    primary = ass_color(st["primary"])
    outline = ass_color(st["outline"])
    # 背景块样式：BackColour 用作不透明底框，给半透明值
    back = ass_color(st["back"], alpha=90 if st["border"] == 3 else 0)
    bold = "-1" if st["bold"] else "0"

    head = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: {style_key},{st['font']},{st['size']},{primary},{outline},{outline},{back},"
        f"{bold},0,0,0,100,100,0,0,{st['border']},{st['outline_w']},{st['shadow']},"
        f"{st['align']},40,40,{st['margin_v']},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    anim = _anim_tag(st["anim"])
    rows, prev_end = [], -1
    for cue in cues:
        st_t, dur, txt = cue["offset"], cue["duration"], cue["text"]
        if st_t < prev_end:
            st_t = prev_end
        subs = _punct_split(txt)
        total = sum(len(s) for s in subs) or 1
        cur = st_t
        for s in subs:
            seg = dur * (len(s) / total)
            disp = _two_lines(s)
            t0, t1 = cur, cur + seg
            if st["effect"] == "typewriter":
                # 逐字：按字符把这段时间切成 N 段，每段显示累计文本
                plain = disp.replace(r"\N", "")
                chars = list(plain)
                n = len(chars) or 1
                for j in range(1, n + 1):
                    a = t0 + seg * (j - 1) / n
                    b = t0 + seg * j / n
                    shown = "".join(chars[:j])
                    rows.append(
                        f"Dialogue: 0,{ass_time(a)},{ass_time(b)},{style_key},,0,0,0,,{shown}"
                    )
            else:
                rows.append(
                    f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},{style_key},,0,0,0,,{anim}{disp}"
                )
            cur = t1
        prev_end = st_t + dur
    return head + "\n".join(rows) + "\n"


def build_ass(cues, style_key, path):
    content = cues_to_ass(cues, style_key)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


if __name__ == "__main__":
    for k, v in list_styles().items():
        print(f"  {k:<8} {v}")
