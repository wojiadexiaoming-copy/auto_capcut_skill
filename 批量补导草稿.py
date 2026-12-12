# -*- coding: utf-8 -*-
"""
给已生成的成片批量补导剪映草稿
================================
早期跑的 100 条只有 MP4、没有草稿，用这个脚本补。
读 manifest.json 里的片段组合 / 时长 / 文案，重新生成可精修的剪映工程。

用法：
  python 批量补导草稿.py                    # 默认样式补全部
  python 批量补导草稿.py --style random     # 每条随机样式
  python 批量补导草稿.py --style 综艺黄字    # 统一黄字
  python 批量补导草稿.py --limit 10         # 只补前 10 条
  python 批量补导草稿.py --manifest 输出/xxx/manifest.json --pool 片段池 --tmp .tmp_batch
"""
import os
import sys
import json
import random
import argparse

BASE = os.path.dirname(os.path.abspath(__file__))
import 剪映草稿导出 as jy
from 字幕样式 import STYLE_PRESETS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=os.path.join(BASE, "输出", "批量100条", "manifest.json"))
    ap.add_argument("--pool", default=os.path.join(BASE, "片段池"))
    ap.add_argument("--tmp", default=os.path.join(BASE, ".tmp_batch"),
                    help="含 b001.ass / b001.mp3 的临时目录")
    ap.add_argument("--out", default=os.path.join(BASE, "输出", "剪映草稿"))
    ap.add_argument("--style", default="经典白字",
                    help="样式名或 random。可选：" + "/".join(STYLE_PRESETS))
    ap.add_argument("--limit", type=int, default=0, help="只补前 N 条，0=全部")
    ap.add_argument("--skip-existing", action="store_true", help="已有草稿则跳过")
    a = ap.parse_args()

    recs = json.load(open(a.manifest, encoding="utf-8"))
    recs = sorted(recs, key=lambda x: x["no"])
    if a.limit:
        recs = recs[:a.limit]
    names = list(STYLE_PRESETS)
    print(f"待补导 {len(recs)} 条，样式：{a.style}\n")

    ok = 0
    for r in recs:
        no = r["no"]
        if a.skip_existing and r.get("draft") and os.path.isdir(r["draft"]):
            print(f"{no:03d} 已有草稿，跳过")
            continue
        # 早期记录没有 sub_style，按指定样式走
        style = r.get("sub_style") or (random.choice(names) if a.style == "random" else a.style)
        try:
            dp = jy.export_draft(r, a.pool, a.tmp, a.out, style_key=style)
            r["draft"] = dp
            r["sub_style"] = style
            ok += 1
            print(f"{no:03d} ✓ {style:<6} -> {os.path.basename(dp)}")
        except Exception as e:
            print(f"{no:03d} ✗ {e}")

    # 回写 manifest（保留原路径）
    with open(a.manifest, "w", encoding="utf-8") as f:
        json.dump(recs, f, ensure_ascii=False, indent=1)
    print(f"\n完成 {ok}/{len(recs)} 条，草稿目录：{a.out}")


if __name__ == "__main__":
    main()
