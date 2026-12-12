# -*- coding: utf-8 -*-
"""
固定素材复测 —— 每次改完混剪逻辑就跑这个，保证对比条件一致
=========================================================
固定素材：../测试素材/固定集（5 条，含 03_ 底部原生字幕、05_ 顶部原生文字两个裁切案例）
固定文案：一条通用卖点文案，不绑定单一产品
固定 3 组配置：标准白字 / 综艺黄字+BGM / 快节奏转场

用法：python 复测.py
输出：../输出/复测_MMDD_HHMM/ 下三组各一条 001.mp4
"""
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.normpath(os.path.join(BASE, "..", "测试素材", "固定集"))
TEXT = ("这家店真的值得专门来一趟，招牌菜一上桌香味就压不住，肉嫩汁浓，"
        "配菜新鲜，分量足还不贵，环境也舒服，朋友小聚家人吃饭都合适。")
BGM = r"C:\temp\bgm_chord.mp3"
OUT = os.path.normpath(os.path.join(
    BASE, "..", "输出", "复测_" + time.strftime("%m%d_%H%M")))

CASES = [
    ("01_标准白字", ["--style", "经典白字", "--trans", "0.5"]),
    ("02_黄字带BGM", ["--style", "综艺黄字", "--trans", "0.45",
                     "--bgm", BGM, "--bgm-vol", "0.3"]),
    ("03_快节奏", ["--style", "红字醒目", "--trans", "0.28",
                  "--trans-pool", "circleopen,slideleft,smoothup,pixelize,radial"]),
]


def main():
    if not os.path.isdir(SRC):
        sys.exit(f"固定素材集不存在：{SRC}")
    clips = [f for f in os.listdir(SRC) if f.lower().endswith(".mp4")]
    print(f"固定素材 {len(clips)} 条：{', '.join(sorted(clips))}")
    print(f"输出目录：{OUT}\n")

    for name, extra in CASES:
        if "--bgm" in extra and not os.path.exists(BGM):
            print(f"[跳过] {name}：BGM 文件不存在 {BGM}")
            continue
        print(f"===== {name} =====")
        cmd = [sys.executable, os.path.join(BASE, "cli.py"),
               "--src", SRC, "--count", "1", "--clips", str(len(clips)),
               "--text", TEXT, "--tts", "edge",
               "--out", os.path.join(OUT, name)] + extra
        r = subprocess.run(cmd, cwd=BASE)
        if r.returncode != 0:
            print(f"[失败] {name} rc={r.returncode}")
        print()

    print(f"复测完成：{OUT}")


if __name__ == "__main__":
    main()
