# -*- coding: utf-8 -*-
"""
混剪引擎封装 —— 服务层只调度，真正的剪辑复用上一层写好的脚本
=============================================================
本文件不重复实现剪辑逻辑，只用 subprocess 调：
  · 门店混剪.py  -> 单条模式（对短视频片段更稳，默认用它）
  · 批量混剪.py  -> 片段池模式（条数多时更快，需片段够长）

对外：
  render(clips_dir, texts, out_dir, opts) -> [生成的 mp4 路径列表]
"""
import os
import subprocess
import glob

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "config.json")


def _load_cfg():
    import json
    with open(CFG_PATH, encoding="utf-8") as f:
        return json.load(f)


def _engine_paths():
    cfg = _load_cfg()
    edir = cfg.get("engine", {}).get("dir", "..")
    if not os.path.isabs(edir):
        edir = os.path.normpath(os.path.join(BASE, edir))
    py = cfg.get("engine", {}).get("python", "python")
    return edir, py


def _probe_dur(path):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def _list_videos(d):
    out = []
    for e in ("mp4", "mov", "m4v", "avi", "mkv", "webm"):
        out += glob.glob(os.path.join(d, f"*.{e}"))
        out += glob.glob(os.path.join(d, f"*.{e.upper()}"))
    return sorted(set(out))


def _prepare_pool_source(clips_dir, work_dir):
    """批量模式的片段池要求每条片段 >=4.6s。太短的先循环补齐，避免池为空。"""
    os.makedirs(work_dir, exist_ok=True)
    prepared = []
    for v in _list_videos(clips_dir):
        dur = _probe_dur(v)
        if dur >= 5.0:
            prepared.append(v)
        else:
            dst = os.path.join(work_dir, "pad_" + os.path.basename(v))
            subprocess.run(
                ["ffmpeg", "-y", "-stream_loop", "-1", "-i", v, "-t", "6",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                 "-pix_fmt", "yuv420p", "-an", dst],
                capture_output=True, timeout=120)
            if os.path.exists(dst):
                prepared.append(dst)
    return prepared


def _run(cmd, cwd=None, timeout=3600):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=timeout)
    return r


def _render_single_mode(clips_dir, texts, out_dir, opts):
    """逐条调用 门店混剪.py：每条文案用全部素材拼一条，稳定可靠。"""
    edir, py = _engine_paths()
    script = os.path.join(edir, "门店混剪.py")
    os.makedirs(out_dir, exist_ok=True)
    made = []
    for i, text in enumerate(texts, 1):
        out_path = os.path.join(out_dir, f"{i:03d}.mp4")
        cmd = [py, script,
               "--src", clips_dir,
               "--prompt", text,
               "--out", out_path,
               "--style", opts.get("style", "经典白字"),
               "--rate", opts.get("rate", "+8%"),
               "--size", opts.get("size", "1080x1920"),
               "--trans", str(opts.get("trans", 0.5)),
               "--lufs", str(opts.get("lufs", -14.0))]
        if opts.get("bgm"):
            cmd += ["--bgm", opts["bgm"], "--bgm-vol", str(opts.get("bgm_vol", 0.22))]
            if opts.get("no_duck"):
                cmd += ["--no-duck"]
        if opts.get("trans_pool"):
            cmd += ["--trans-pool", opts["trans_pool"]]
        r = _run(cmd, cwd=edir)
        print(f"[engine] 单条 {i}/{len(texts)} rc={r.returncode}")
        if r.returncode != 0:
            print("[engine] stderr:", r.stderr[-800:])
            continue
        if os.path.exists(out_path) and os.path.getsize(out_path) > 100000:
            made.append(out_path)
    return made


def _render_batch_mode(clips_dir, texts, out_dir, opts):
    """批量模式：写临时文案文件 + 片段池，一次出多条。"""
    import json
    edir, py = _engine_paths()
    script = os.path.join(edir, "批量混剪.py")
    os.makedirs(out_dir, exist_ok=True)
    work = os.path.join(out_dir, "_work")
    os.makedirs(work, exist_ok=True)
    copy_file = os.path.join(work, "copy.txt")
    with open(copy_file, "w", encoding="utf-8") as f:
        f.write("\n".join(texts))
    src_prepared = _prepare_pool_source(clips_dir, os.path.join(work, "prepared"))
    pool_dir = os.path.join(work, "pool")
    cmd = [py, script,
           "--src", clips_dir,
           "--pool", pool_dir,
           "--copy", copy_file,
           "--out", out_dir,
           "--count", str(len(texts)),
           "--rebuild-pool",
           "--style", opts.get("style", "random")]
    # 片段太短时用 prepared 目录替代 src
    if src_prepared and any(os.path.dirname(p) == os.path.join(work, "prepared") for p in src_prepared):
        pdir = os.path.join(work, "prepared")
        cmd[cmd.index("--src") + 1] = pdir
    r = _run(cmd, cwd=edir)
    print(f"[engine] 批量 rc={r.returncode}")
    if r.returncode != 0:
        print("[engine] stderr:", r.stderr[-800:])
    made = [p for p in glob.glob(os.path.join(out_dir, "*.mp4"))
            if os.path.getsize(p) > 100000]
    return sorted(made)


def render(clips_dir, texts, out_dir, opts=None):
    """
    clips_dir: 本地素材目录（已下载好）
    texts:     文案列表，长度 = 想生成的条数
    out_dir:   成片输出目录
    opts:      {style, rate, size, trans, mode:'single'|'batch'}
    返回 mp4 路径列表
    """
    opts = opts or {}
    mode = opts.get("mode", "single")
    if mode == "batch":
        return _render_batch_mode(clips_dir, texts, out_dir, opts)
    return _render_single_mode(clips_dir, texts, out_dir, opts)


if __name__ == "__main__":
    import sys
    d = sys.argv[1] if len(sys.argv) > 1 else "../素材"
    o = sys.argv[2] if len(sys.argv) > 2 else "_work/test_out"
    print(render(d, ["测试文案：这家店味道真的很不错，环境也好，欢迎大家来打卡。"], o))
