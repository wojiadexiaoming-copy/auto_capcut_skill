# -*- coding: utf-8 -*-
"""
生成字幕样式预览图：用一段真实素材做背景，把每种预设样式烧上去拼成对比图。
运行：python 字幕样式预览.py
输出：输出/字幕样式预览.jpg
"""
import os
import subprocess

from PIL import Image, ImageDraw

import 字幕样式 as ss

BASE = os.path.dirname(os.path.abspath(__file__))
ASCII_DIR = r"C:\temp\mixsub"
OUT = os.path.join(BASE, "输出", "字幕样式预览.jpg")
BG_FRAME = os.path.join(ASCII_DIR, "preview_bg.jpg")
SAMPLE_TEXT = "这几家店真的值得专门跑一趟"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("ffmpeg 错误:", r.stderr[-500:])
    return r


def make_bg():
    """用素材第1条的第4秒抽一帧当背景"""
    os.makedirs(ASCII_DIR, exist_ok=True)
    src = os.path.join(BASE, "素材", "01_砂锅虾球.mp4")
    if not os.path.exists(src):
        vids = [f for f in os.listdir(os.path.join(BASE, "素材")) if f.lower().endswith(".mp4")]
        src = os.path.join(BASE, "素材", vids[0]) if vids else None
    if not src:
        raise SystemExit("素材目录没有视频")
    # 背景必须与 ASS 的 PlayRes(1080x1920) 一致，否则 libass 坐标错位字幕跑到画面外
    run(["ffmpeg", "-y", "-ss", "3", "-i", src, "-frames:v", "1",
         "-vf", "scale=1080:1920", BG_FRAME])
    return BG_FRAME


def render(style_key, idx):
    cues = [{"offset": 0, "duration": 3_000_0000, "text": SAMPLE_TEXT}]
    ass_path = os.path.join(ASCII_DIR, f"prev_{idx}.ass")
    ss.build_ass(cues, style_key, ass_path)
    png = os.path.join(ASCII_DIR, f"prev_{idx}.png")
    ass_esc = ass_path.replace("\\", "/").replace(":", "\\:")
    # 用真实画面生成 2 秒视频流，取 1 秒处的帧，避开 fad 淡入动画的首帧透明
    mp4 = os.path.join(ASCII_DIR, f"prev_{idx}.mp4")
    run(["ffmpeg", "-y", "-loop", "1", "-i", BG_FRAME, "-t", "2",
         "-vf", f"ass='{ass_esc}'", "-c:v", "libx264", "-pix_fmt", "yuv420p", mp4])
    run(["ffmpeg", "-y", "-ss", "1", "-i", mp4, "-frames:v", "1", png])
    return png


def main():
    make_bg()
    styles = list(ss.STYLE_PRESETS.items())
    tw, th = 260, 470
    cols = 4
    rows = (len(styles) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * (tw + 12) + 12, rows * (th + 46) + 12), "#1e1e1e")
    draw = ImageDraw.Draw(canvas)

    for i, (name, cfg) in enumerate(styles):
        png = render(name, i)
        if not os.path.exists(png):
            print(f"  {name} 渲染失败")
            continue
        im = Image.open(png).convert("RGB").resize((tw, th))
        x = 12 + (i % cols) * (tw + 12)
        y = 12 + (i // cols) * (th + 46)
        canvas.paste(im, (x, y))
        draw.text((x + 4, y + th + 4), name, fill="white")
        draw.text((x + 4, y + th + 22), cfg["desc"][:18], fill="#aaaaaa")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    canvas.save(OUT, quality=90)
    print(f"预览图已生成：{OUT}")
    print(f"共 {len(styles)} 种样式")


if __name__ == "__main__":
    main()
