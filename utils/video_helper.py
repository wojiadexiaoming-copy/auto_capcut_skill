import os
import re
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg as gp
import subprocess

def format_frame_9_16(frame, target_w=1080, target_h=1920, layout_style="fit_blur"):
    h, w = frame.shape[:2]
    
    # 1. 前景按比例缩放，宽度贴合 target_w
    scale_fit = target_w / w
    nw_fit = target_w
    nh_fit = int(h * scale_fit)
    frame_fit = cv2.resize(frame, (nw_fit, nh_fit), interpolation=cv2.INTER_AREA)
    
    y_offset = (target_h - nh_fit) // 2
    
    if layout_style == "fill":
        # 2. 居中裁剪放大填充整个竖屏
        scale_fill = target_h / h
        nh_fill = target_h
        nw_fill = int(w * scale_fill)
        frame_fill = cv2.resize(frame, (nw_fill, nh_fill), interpolation=cv2.INTER_AREA)
        x_offset = (nw_fill - target_w) // 2
        return frame_fill[:, x_offset:x_offset+target_w]
        
    elif layout_style == "fit_blur":
        # 3. 虚化背景 + 前景居中
        scale_bg = target_h / h
        nh_bg = target_h
        nw_bg = int(w * scale_bg)
        frame_bg = cv2.resize(frame, (nw_bg, nh_bg), interpolation=cv2.INTER_AREA)
        x_offset = (nw_bg - target_w) // 2
        bg_cropped = frame_bg[:, x_offset:x_offset+target_w]
        bg_blurred = cv2.GaussianBlur(bg_cropped, (51, 51), 0)
        
        # 将前景贴在虚化背景中心
        bg_blurred[y_offset:y_offset+nh_fit, 0:target_w] = frame_fit
        return bg_blurred
        
    else: # fit_black
        canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
        canvas[y_offset:y_offset+nh_fit, 0:target_w] = frame_fit
        return canvas

def parse_time(time_str):
    """
    解析 SRT 中的时间戳 (格式: 00:00:01,234) 并返回秒数
    """
    h, m, s_ms = time_str.split(':')
    s, ms = s_ms.split(',')
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

def format_srt_time(secs):
    """
    将秒数格式化为 SRT 时间戳 (格式: HH:MM:SS,mmm)
    """
    h = int(secs // 3600)
    m = int((secs % 3600) // 60)
    s = int(secs % 60)
    ms = int(round((secs - int(secs)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def parse_srt(srt_path):
    """
    解析 SRT 字幕文件，返回字典列表
    """
    subtitles = []
    if not os.path.exists(srt_path):
        return subtitles
        
    with open(srt_path, "r", encoding="utf-8") as f:
        content = f.read().replace('\r\n', '\n').strip()
        
    blocks = re.split(r'\n\s*\n', content)
    for block in blocks:
        lines = block.strip().split('\n')
        if len(lines) >= 3:
            time_line = lines[1]
            text = " ".join(lines[2:])
            if " --> " in time_line:
                start_str, end_str = time_line.split(" --> ")
                try:
                    subtitles.append({
                        "start": parse_time(start_str.strip()),
                        "end": parse_time(end_str.strip()),
                        "text": text.strip()
                    })
                except Exception as e:
                    print(f"[Video Helper] 解析字幕块出错: {block}, 错误: {e}")
    return subtitles

def get_audio_duration(audio_path):
    """
    利用 FFmpeg 解析音频文件的时长
    """
    ffmpeg_exe = gp.get_ffmpeg_exe()
    cmd = [ffmpeg_exe, "-i", audio_path]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output = res.stderr.decode('utf-8', errors='ignore')
    
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", output)
    if match:
        h, m, s = match.groups()
        return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0

def get_system_font():
    """
    获取 Windows 系统自带的微软雅黑字体路径。
    """
    font_paths = [
        "C:\\Windows\\Fonts\\msyh.ttc",
        "C:\\Windows\\Fonts\\msyhbd.ttc",
        "C:\\Windows\\Fonts\\simhei.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ]
    for path in font_paths:
        if os.path.exists(path):
            return path
    return None

def get_system_bold_font():
    """
    获取 Windows 系统自带的微软雅黑粗体字体路径。
    """
    font_paths = [
        "C:\\Windows\\Fonts\\msyhbd.ttc",
        "C:\\Windows\\Fonts\\msyh.ttc",
        "C:\\Windows\\Fonts\\simhei.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ]
    for path in font_paths:
        if os.path.exists(path):
            return path
    return None


def remove_static_segments(input_video_path, output_video_path, smart_trim_config):
    """
    利用像素帧差法自动检测视频中长时间无操作的静止画面并裁剪剔除。
    (用于整片拉伸模式下的全局预处理)
    """
    cap = cv2.VideoCapture(input_video_path)
    if not cap.isOpened():
        print(f"[Smart Trim] 无法打开输入视频: {input_video_path}")
        return False
        
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    if fps <= 0:
        fps = 30.0
        
    min_duration = smart_trim_config.get("min_static_duration", 1.5)
    threshold = smart_trim_config.get("difference_threshold", 0.8)
    
    min_static_frames = int(min_duration * fps)
    max_keep_frames = int(0.5 * fps)
    
    print(f"[Smart Trim] 开始检测静止画面... (判定阈值: {threshold}, 触发裁剪时长: {min_duration}秒)")
    
    is_static = [False] * total_frames
    prev_gray = None
    
    for idx in range(total_frames):
        ret, frame = cap.read()
        if not ret:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = cv2.absdiff(prev_gray, gray)
            mean_diff = np.mean(diff)
            if mean_diff < threshold:
                is_static[idx] = True
        prev_gray = gray
        
    cap.release()
    
    discard_mask = [False] * total_frames
    start_static_idx = None
    for idx in range(total_frames):
        if is_static[idx]:
            if start_static_idx is None:
                start_static_idx = idx
        else:
            if start_static_idx is not None:
                static_len = idx - start_static_idx
                if static_len >= min_static_frames:
                    discard_start = start_static_idx + max_keep_frames
                    discard_end = idx
                    for d_idx in range(discard_start, discard_end):
                        discard_mask[d_idx] = True
                start_static_idx = None
                
    if start_static_idx is not None:
        static_len = total_frames - start_static_idx
        if static_len >= min_static_frames:
            discard_start = start_static_idx + max_keep_frames
            for d_idx in range(discard_start, total_frames):
                discard_mask[d_idx] = True
                
    discarded_count = sum(discard_mask)
    if discarded_count == 0:
        print("[Smart Trim] 未检测到符合裁剪条件的长时间静止画面。")
        return False
        
    keep_count = total_frames - discarded_count
    print(f"[Smart Trim] 粗剪完成：共 {total_frames} 帧，丢弃静止帧 {discarded_count} 帧，保留 {keep_count} 帧 (约缩短 {(discarded_count/fps):.2f} 秒)")
    
    cap = cv2.VideoCapture(input_video_path)
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(output_video_path, fourcc, fps, (width, height))
    
    for idx in range(total_frames):
        ret, frame = cap.read()
        if not ret:
            break
        if not discard_mask[idx]:
            writer.write(frame)
            
    cap.release()
    writer.release()
    return True

def trim_raw_frames(raw_frames, fps, smart_trim_config):
    """
    在内存中对给定的帧序列进行静止帧裁剪，返回过滤后的帧列表。
    """
    total_frames = len(raw_frames)
    if total_frames <= 1:
        return raw_frames
        
    min_duration = smart_trim_config.get("min_static_duration", 1.5)
    threshold = smart_trim_config.get("difference_threshold", 0.8)
    
    min_static_frames = int(min_duration * fps)
    max_keep_frames = int(0.5 * fps)
    
    is_static = [False] * total_frames
    prev_gray = None
    
    for idx, frame in enumerate(raw_frames):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = cv2.absdiff(prev_gray, gray)
            mean_diff = np.mean(diff)
            if mean_diff < threshold:
                is_static[idx] = True
        prev_gray = gray
        
    discard_mask = [False] * total_frames
    start_static_idx = None
    for idx in range(total_frames):
        if is_static[idx]:
            if start_static_idx is None:
                start_static_idx = idx
        else:
            if start_static_idx is not None:
                static_len = idx - start_static_idx
                if static_len >= min_static_frames:
                    discard_start = start_static_idx + max_keep_frames
                    discard_end = idx
                    for d_idx in range(discard_start, discard_end):
                        discard_mask[d_idx] = True
                start_static_idx = None
                
    if start_static_idx is not None:
        static_len = total_frames - start_static_idx
        if static_len >= min_static_frames:
            discard_start = start_static_idx + max_keep_frames
            for d_idx in range(discard_start, total_frames):
                discard_mask[d_idx] = True
                
    trimmed_frames = [frame for idx, frame in enumerate(raw_frames) if not discard_mask[idx]]
    if not trimmed_frames:
        return [raw_frames[0]]
    return trimmed_frames

def process_video_segment(input_video_path, start_time, end_time, srt_path, target_duration, config, output_video_path, freeze_duration=0.0, freeze_mode="freeze"):
    """
    裁剪并处理视频的单个片段，进行变速或对齐，并烧录对应的字幕。不绘制进度条。
    如果开启了智能粗剪，会对该子片段的原始帧序列进行内部的静止帧过滤。
    """
    cap = cv2.VideoCapture(input_video_path)
    if not cap.isOpened():
        raise IOError(f"[Video Helper] 无法打开输入视频: {input_video_path}")
        
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    if fps <= 0:
        fps = 30.0
        
    start_frame = int(start_time * fps)
    end_frame = int(end_time * fps)
    
    # 限制边界
    start_frame = max(0, min(start_frame, total_frames - 1))
    end_frame = max(start_frame + 1, min(end_frame, total_frames))
    
    total_input_frames = end_frame - start_frame
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    
    # 将此片段的原始帧读取到内存中
    raw_frames = []
    for _ in range(total_input_frames):
        ret, frame = cap.read()
        if not ret:
            break
        raw_frames.append(frame)
    cap.release()
    
    if not raw_frames:
        raw_frames = [np.zeros((height, width, 3), dtype=np.uint8)]
        
    # --- 【智能粗剪核心修复】：如果启用了 smart_trim，对该片段帧序列进行内部静止画面剔除 ---
    smart_trim_config = config.get("smart_trim", {})
    if smart_trim_config.get("enabled", False):
        orig_len = len(raw_frames)
        raw_frames = trim_raw_frames(raw_frames, fps, smart_trim_config)
        trimmed_len = len(raw_frames)
        if orig_len != trimmed_len:
            print(f"   [Smart Trim] 片段内粗剪：帧数从 {orig_len} 减少至 {trimmed_len} (剔成了 {(orig_len - trimmed_len)/fps:.2f} 秒无操作画面)")
            
    total_input_frames = len(raw_frames)
    
    # 解析该片段生成的字幕文件
    subtitles = parse_srt(srt_path)
    
    # 创建片段的视频写入器
    output_total_frames = int(target_duration * fps)
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(output_video_path, fourcc, fps, (width, height))
    
    sub_config = config.get("subtitle", {})
    font_size = sub_config.get("font_size", 26)
    bgr_font_color = sub_config.get("font_color", [255, 255, 255])
    rgb_font_color = (bgr_font_color[2], bgr_font_color[1], bgr_font_color[0])
    bgr_bg_color = sub_config.get("bg_color", [0, 0, 0, 120])
    rgba_bg_color = (bgr_bg_color[2], bgr_bg_color[1], bgr_bg_color[0], bgr_bg_color[3])
    bottom_margin = sub_config.get("bottom_margin", 60)
    
    font_path = get_system_font()
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    
    # 预加载口播肖像图 (等比例黑边适配)
    avatar_frame = None
    avatar_cfg = config.get("avatar", {}) if config else {}
    if freeze_duration > 0.0 and freeze_mode == "avatar":
        if avatar_cfg.get("enabled", False):
            avatar_path = avatar_cfg.get("path", "")
            if os.path.exists(avatar_path):
                try:
                    img = cv2.imdecode(np.fromfile(avatar_path, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        h_img, w_img = img.shape[:2]
                        scale = min(width / w_img, height / h_img)
                        nw = int(w_img * scale)
                        nh = int(h_img * scale)
                        img_resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
                        
                        avatar_frame = np.zeros((height, width, 3), dtype=np.uint8)
                        x_offset = (width - nw) // 2
                        y_offset = (height - nh) // 2
                        avatar_frame[y_offset:y_offset+nh, x_offset:x_offset+nw] = img_resized
                except Exception as e_img:
                    print(f"   [Video Helper] [警告] 读取或缩放占位图 {avatar_path} 失败: {e_img}")
                    
        if avatar_frame is None:
            fallback_img = Image.new("RGB", (width, height), (30, 30, 30))
            draw = ImageDraw.Draw(fallback_img)
            font_path = get_system_font()
            font_fallback = ImageFont.truetype(font_path, 40) if font_path else ImageFont.load_default()
            text_str = "主讲人口播占位"
            bbox = draw.textbbox((0, 0), text_str, font=font_fallback)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text(((width - tw) // 2, (height - th) // 2), text_str, font=font_fallback, fill=(200, 200, 200))
            avatar_frame = cv2.cvtColor(np.array(fallback_img), cv2.COLOR_RGB2BGR)

    # 计算画面动作帧输出数和定格帧输出数
    action_duration = max(0.1, target_duration - freeze_duration)
    action_output_frames = int(action_duration * fps)
    
    # 渲染每一帧
    for out_idx in range(output_total_frames):
        t = out_idx / fps
        
        # 变速与定格插值计算
        if out_idx < action_output_frames:
            target_input_idx = int(out_idx * (total_input_frames - 1) / (action_output_frames - 1)) if action_output_frames > 1 else 0
            target_input_idx = max(0, min(target_input_idx, total_input_frames - 1))
            frame_to_draw = raw_frames[target_input_idx].copy()
        else:
            if avatar_frame is not None:
                frame_to_draw = avatar_frame.copy()
            else:
                target_input_idx = total_input_frames - 1
                target_input_idx = max(0, min(target_input_idx, total_input_frames - 1))
                frame_to_draw = raw_frames[target_input_idx].copy()
        
        # 匹配该子时间段字幕
        active_subtitle = None
        for sub in subtitles:
            if sub["start"] <= t <= sub["end"]:
                active_subtitle = sub["text"]
                break
                
        if active_subtitle:
            pil_img = Image.fromarray(cv2.cvtColor(frame_to_draw, cv2.COLOR_BGR2RGB)).convert("RGBA")
            overlay = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
            draw_overlay = ImageDraw.Draw(overlay)
            
            text_bbox = draw_overlay.textbbox((0, 0), active_subtitle, font=font)
            tw = text_bbox[2] - text_bbox[0]
            th = text_bbox[3] - text_bbox[1]
            
            tx = (width - tw) // 2
            ty = height - 15 - bottom_margin - th # 给底部进度条留出位置
            
            pad_x, pad_y = 12, 6
            box_x1 = max(0, tx - pad_x)
            box_y1 = max(0, ty - pad_y)
            box_x2 = min(width, tx + tw + pad_x)
            box_y2 = min(height, ty + th + pad_y + 4)
            
            draw_overlay.rectangle([box_x1, box_y1, box_x2, box_y2], fill=rgba_bg_color)
            
            pil_img = Image.alpha_composite(pil_img, overlay)
            
            draw_text = ImageDraw.Draw(pil_img)
            draw_text.text((tx, ty - 2), active_subtitle, font=font, fill=rgb_font_color)
            
            frame_to_draw = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
            
        writer.write(frame_to_draw)
        
    writer.release()

def process_video_segment(input_video_path, start_time, end_time, srt_path, target_duration, config, output_video_path, freeze_duration=0.0, freeze_mode="freeze"):
    """
    裁剪并处理视频的单个片段，进行变速或对齐，并烧录对应的字幕。不绘制进度条。
    如果开启了智能粗剪，会对该子片段的原始帧序列进行内部的静止帧过滤。
    """
    cap = cv2.VideoCapture(input_video_path)
    if not cap.isOpened():
        raise IOError(f"[Video Helper] 无法打开输入视频: {input_video_path}")
        
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    if fps <= 0:
        fps = 30.0
        
    start_frame = int(start_time * fps)
    end_frame = int(end_time * fps)
    
    # 限制边界
    start_frame = max(0, min(start_frame, total_frames - 1))
    end_frame = max(start_frame + 1, min(end_frame, total_frames))
    
    total_input_frames = end_frame - start_frame
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    
    # 将此片段的原始帧读取到内存中
    raw_frames = []
    for _ in range(total_input_frames):
        ret, frame = cap.read()
        if not ret:
            break
        raw_frames.append(frame)
    cap.release()
    
    if not raw_frames:
        raw_frames = [np.zeros((height, width, 3), dtype=np.uint8)]
        
    # --- 【智能粗剪核心修复】：如果启用了 smart_trim，对该片段帧序列进行内部静止画面剔除 ---
    smart_trim_config = config.get("smart_trim", {})
    if smart_trim_config.get("enabled", False):
        orig_len = len(raw_frames)
        raw_frames = trim_raw_frames(raw_frames, fps, smart_trim_config)
        trimmed_len = len(raw_frames)
        if orig_len != trimmed_len:
            print(f"   [Smart Trim] 片段内粗剪：帧数从 {orig_len} 减少至 {trimmed_len} (剔成了 {(orig_len - trimmed_len)/fps:.2f} 秒无操作画面)")
            
    total_input_frames = len(raw_frames)
    
    # 解析该片段生成的字幕文件
    subtitles = parse_srt(srt_path)
    
    video_config = config.get("video", {}) if config else {}
    aspect_ratio = video_config.get("aspect_ratio", "16:9")
    layout_style = video_config.get("layout_style", "fit_blur")
    
    is_9_16 = (aspect_ratio == "9:16")
    out_w, out_h = (1080, 1920) if is_9_16 else (width, height)
    draw_w, draw_h = out_w, out_h
    
    # 创建片段的视频写入器
    output_total_frames = int(target_duration * fps)
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(output_video_path, fourcc, fps, (out_w, out_h))
    
    sub_config = config.get("subtitle", {})
    sub_style = sub_config.get("style", "stroke")
    font_size = sub_config.get("font_size", 26)
    bgr_font_color = sub_config.get("font_color", [255, 255, 255])
    rgb_font_color = (bgr_font_color[2], bgr_font_color[1], bgr_font_color[0])
    bgr_bg_color = sub_config.get("bg_color", [0, 0, 0, 120])
    rgba_bg_color = (bgr_bg_color[2], bgr_bg_color[1], bgr_bg_color[0], bgr_bg_color[3])
    bottom_margin = sub_config.get("bottom_margin", 60)
    
    font_path = get_system_font()
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    
    # 预加载口播肖像图 / 打字机背景 (等比例黑边适配)
    avatar_frame = None
    avatar_cfg = config.get("avatar", {}) if config else {}
    
    # 检查是否需要打字机或肖像背景
    if freeze_duration > 0.0 or freeze_mode == "typewriter":
        if freeze_mode == "avatar":
            if avatar_cfg.get("enabled", False):
                avatar_path = avatar_cfg.get("path", "")
                if os.path.exists(avatar_path):
                    try:
                        img = cv2.imdecode(np.fromfile(avatar_path, dtype=np.uint8), cv2.IMREAD_COLOR)
                        if img is not None:
                            h_img, w_img = img.shape[:2]
                            scale = min(out_w / w_img, out_h / h_img)
                            nw = int(w_img * scale)
                            nh = int(h_img * scale)
                            img_resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
                            
                            avatar_frame = np.zeros((out_h, out_w, 3), dtype=np.uint8)
                            x_offset = (out_w - nw) // 2
                            y_offset = (out_h - nh) // 2
                            avatar_frame[y_offset:y_offset+nh, x_offset:x_offset+nw] = img_resized
                    except Exception as e_img:
                        print(f"   [Video Helper] [警告] 读取或缩放占位图 {avatar_path} 失败: {e_img}")
                        
            if avatar_frame is None:
                fallback_img = Image.new("RGB", (out_w, out_h), (30, 30, 30))
                draw = ImageDraw.Draw(fallback_img)
                font_path = get_system_font()
                font_fallback = ImageFont.truetype(font_path, 40) if font_path else ImageFont.load_default()
                text_str = "主讲人口播占位"
                bbox = draw.textbbox((0, 0), text_str, font=font_fallback)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                draw.text(((out_w - tw) // 2, (out_h - th) // 2), text_str, font=font_fallback, fill=(200, 200, 200))
                avatar_frame = cv2.cvtColor(np.array(fallback_img), cv2.COLOR_RGB2BGR)
        elif freeze_mode == "typewriter":
            # 打字机模式使用高质感深色渐变背景
            fallback_img = Image.new("RGB", (out_w, out_h), (15, 18, 25))
            draw = ImageDraw.Draw(fallback_img)
            # 绘制极细的网格线增加科技感
            for x in range(0, out_w, 80):
                draw.line([(x, 0), (x, out_h)], fill=(25, 30, 42), width=1)
            for y in range(0, out_h, 80):
                draw.line([(0, y), (out_w, y)], fill=(25, 30, 42), width=1)
            avatar_frame = cv2.cvtColor(np.array(fallback_img), cv2.COLOR_RGB2BGR)

    # 计算画面动作帧输出数和定格帧输出数
    action_duration = max(0.1, target_duration - freeze_duration)
    action_output_frames = int(action_duration * fps)
    
    # 提取所有字幕的完整合并台词，供打字机模式逐字打出
    full_narration = " ".join([s["text"] for s in subtitles]).strip()
    
    # 渲染每一帧
    for out_idx in range(output_total_frames):
        t = out_idx / fps
        
        # 变速与定格插值计算
        if freeze_mode == "typewriter":
            # 打字机模式：全程使用渐变背景，内容动态渲染在背景上
            frame_to_draw = avatar_frame.copy()
        elif out_idx < action_output_frames:
            target_input_idx = int(out_idx * (total_input_frames - 1) / (action_output_frames - 1)) if action_output_frames > 1 else 0
            target_input_idx = max(0, min(target_input_idx, total_input_frames - 1))
            frame_to_draw = raw_frames[target_input_idx].copy()
        else:
            if avatar_frame is not None:
                frame_to_draw = avatar_frame.copy()
            else:
                target_input_idx = total_input_frames - 1
                target_input_idx = max(0, min(target_input_idx, total_input_frames - 1))
                frame_to_draw = raw_frames[target_input_idx].copy()
        
        # 如果是 9:16 且读取的是 16:9 横屏帧，则进行排版转换
        if is_9_16 and frame_to_draw.shape[1] != out_w:
            frame_to_draw = format_frame_9_16(frame_to_draw, out_w, out_h, layout_style)
            
        # 字幕与打字机效果处理
        if freeze_mode == "typewriter" and full_narration:
            # 渲染打字机动效
            pil_img = Image.fromarray(cv2.cvtColor(frame_to_draw, cv2.COLOR_BGR2RGB)).convert("RGBA")
            draw = ImageDraw.Draw(pil_img)
            
            # 计算当前打出的字数
            chars_to_show = int(len(full_narration) * (t / target_duration))
            chars_to_show = max(1, min(chars_to_show, len(full_narration)))
            current_text = full_narration[:chars_to_show]
            
            # 配合打字机机械击键，加上极客光标
            show_cursor = (int(t * 4) % 2 == 0)
            text_to_draw = current_text + ("|" if show_cursor else "")
            
            font_path = get_system_font()
            font_tw = ImageFont.truetype(font_path, 34) if font_path else ImageFont.load_default()
            
            # 在中心偏上以自适应折行绘制文本 (每行 22 字)
            lines_arr = []
            words_per_line = 22
            for i in range(0, len(text_to_draw), words_per_line):
                lines_arr.append(text_to_draw[i:i+words_per_line])
            
            start_y = draw_h // 3
            for line_idx, line_str in enumerate(lines_arr):
                bbox = draw.textbbox((0, 0), line_str, font=font_tw)
                tw = bbox[2] - bbox[0]
                tx = (draw_w - tw) // 2
                ty = start_y + line_idx * 55
                draw.text((tx, ty), line_str, font=font_tw, fill=(230, 240, 255))
                
            frame_to_draw = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
        else:
            # 匹配该子时间段普通字幕
            active_subtitle = None
            for sub in subtitles:
                if sub["start"] <= t <= sub["end"]:
                    active_subtitle = sub["text"]
                    break
                    
            if active_subtitle:
                pil_img = Image.fromarray(cv2.cvtColor(frame_to_draw, cv2.COLOR_BGR2RGB)).convert("RGBA")
                
                if sub_style == "stroke":
                    # 现代文字描边模式：无大矩形框，透气精致
                    draw = ImageDraw.Draw(pil_img)
                    text_bbox = draw.textbbox((0, 0), active_subtitle, font=font)
                    tw = text_bbox[2] - text_bbox[0]
                    th = text_bbox[3] - text_bbox[1]
                    tx = (draw_w - tw) // 2
                    ty = draw_h - 15 - bottom_margin - th
                    
                    bgr_stroke = sub_config.get("stroke_color", [0, 0, 0])
                    rgb_stroke = (bgr_stroke[2], bgr_stroke[1], bgr_stroke[0])
                    stroke_w = sub_config.get("stroke_width", 3)
                    
                    draw.text((tx, ty), active_subtitle, font=font, fill=rgb_font_color, stroke_width=stroke_w, stroke_fill=rgb_stroke)
                    frame_to_draw = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
                    
                elif sub_style == "capsule":
                    # 精致圆角胶囊底框模式
                    overlay = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
                    draw_overlay = ImageDraw.Draw(overlay)
                    
                    text_bbox = draw_overlay.textbbox((0, 0), active_subtitle, font=font)
                    tw = text_bbox[2] - text_bbox[0]
                    th = text_bbox[3] - text_bbox[1]
                    tx = (draw_w - tw) // 2
                    ty = draw_h - 15 - bottom_margin - th
                    
                    pad_x, pad_y = 16, 8
                    box_x1 = max(0, tx - pad_x)
                    box_y1 = max(0, ty - pad_y)
                    box_x2 = min(draw_w, tx + tw + pad_x)
                    box_y2 = min(draw_h, ty + th + pad_y + 4)
                    
                    # 绘制圆角胶囊
                    draw_overlay.rounded_rectangle([box_x1, box_y1, box_x2, box_y2], radius=15, fill=rgba_bg_color)
                    pil_img = Image.alpha_composite(pil_img, overlay)
                    
                    draw_text = ImageDraw.Draw(pil_img)
                    draw_text.text((tx, ty - 2), active_subtitle, font=font, fill=rgb_font_color)
                    frame_to_draw = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
                    
                else:
                    # 传统半透明长条背景模式
                    overlay = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
                    draw_overlay = ImageDraw.Draw(overlay)
                    
                    text_bbox = draw_overlay.textbbox((0, 0), active_subtitle, font=font)
                    tw = text_bbox[2] - text_bbox[0]
                    th = text_bbox[3] - text_bbox[1]
                    tx = (draw_w - tw) // 2
                    ty = draw_h - 15 - bottom_margin - th
                    
                    pad_x, pad_y = 12, 6
                    box_x1 = max(0, tx - pad_x)
                    box_y1 = max(0, ty - pad_y)
                    box_x2 = min(width, tx + tw + pad_x)
                    box_y2 = min(height, ty + th + pad_y + 4)
                    
                    draw_overlay.rectangle([box_x1, box_y1, box_x2, box_y2], fill=rgba_bg_color)
                    pil_img = Image.alpha_composite(pil_img, overlay)
                    
                    draw_text = ImageDraw.Draw(pil_img)
                    draw_text.text((tx, ty - 2), active_subtitle, font=font, fill=rgb_font_color)
                    frame_to_draw = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
        
        writer.write(frame_to_draw)
        
    writer.release()


def draw_global_progress_bar(input_path, output_path, config, segments=None, green_screen=False):
    """
    为合并后的完整视频统一绘制滑动进度条。支持复刻 serenawangCU 的 Chapter 默认实心进度条。
    当 green_screen=True 时，根据 overlay_bg 配置渲染为纯绿幕/纯黑背景视频，并支持 resolution_scale 分辨率放大。
    """
    pb_config = config.get("progress_bar", {})
    if not pb_config.get("enabled", True):
        import shutil
        shutil.copyfile(input_path, output_path)
        return
        
    cap = cv2.VideoCapture(input_path)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    if fps <= 0:
        fps = 30.0
        
    pb_type = pb_config.get("type", "chapter")
    position = pb_config.get("position", "top")
    bar_height = pb_config.get("height", 72)
    bar_opacity = pb_config.get("opacity", 0.82)
    overlay_bg = pb_config.get("overlay_bg", "green")
    
    # 获取分辨率缩放系数 (仅在绿幕贴片模式下应用)
    scale = float(pb_config.get("resolution_scale", 2.0)) if green_screen else 1.0
    
    width = int(width * scale)
    height = int(height * scale)
    bar_height = int(bar_height * scale)
    
    c_filled = pb_config.get("color", [112, 144, 192])
    c_unfilled = pb_config.get("bg_color", [212, 228, 237])
    c_divider = pb_config.get("divider_color", [168, 191, 203])
    c_text = pb_config.get("text_color", [32, 50, 74])
    
    rgb_filled = (c_filled[2], c_filled[1], c_filled[0])
    rgb_unfilled = (c_unfilled[2], c_unfilled[1], c_unfilled[0])
    rgb_divider = (c_divider[2], c_divider[1], c_divider[0])
    rgb_text = (c_text[2], c_text[1], c_text[0])
    
    # 绿幕模式下，背景条必须完全不透明，防止绿底渗透导致抠像后变透明或发绿
    effective_opacity = 1.0 if (green_screen and overlay_bg == "green") else bar_opacity
    alpha = int(255 * effective_opacity)
    
    font_path = get_system_bold_font()
    pb_font_size = int(pb_config.get("font_size", 20) * scale)
    font_pb = ImageFont.truetype(font_path, pb_font_size) if font_path else ImageFont.load_default()
    
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
    
    total_duration = total_frames / fps
    
    # 1. 经典滑动进度条模式 (无分段)
    if pb_type != "chapter" or not segments:
        print(f"[Video Helper] 正在为完整视频绘制普通滑动进度条 (缩放比例: {scale})...")
        for idx in range(total_frames):
            ret, frame = cap.read()
            if not ret:
                break
            
            if green_screen:
                frame = np.zeros((height, width, 3), dtype=np.uint8)
                if overlay_bg == "green":
                    frame[:] = [0, 255, 0] # 纯绿幕
                else:
                    frame[:] = [0, 0, 0]   # 纯黑幕
                    
            pil_img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
            overlay = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
            draw_overlay = ImageDraw.Draw(overlay)
            
            if position == "bottom":
                y1 = height - bar_height
                y2 = height
            else:
                y1 = 0
                y2 = bar_height
                
            progress_ratio = idx / (total_frames - 1) if total_frames > 1 else 0.0
            bar_width = int(width * progress_ratio)
            
            # 绘制底色条
            draw_overlay.rectangle([0, y1, width, y2], fill=(rgb_unfilled[0], rgb_unfilled[1], rgb_unfilled[2], alpha))
            # 绘制进度高亮条
            draw_overlay.rectangle([0, y1, bar_width, y2], fill=(rgb_filled[0], rgb_filled[1], rgb_filled[2], alpha))
            
            pil_img = Image.alpha_composite(pil_img, overlay)
            frame_drawn = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
            writer.write(frame_drawn)
            
        cap.release()
        writer.release()
        print("[Video Helper] 全局进度条绘制完毕。")
        return
        
    print(f"[Video Helper] 正在绘制默认 Chapter 实心章节进度条 ({len(segments)}个章节，缩放比例: {scale})...")
    
    # 2. 建立各分段累计物理时间区间
    segment_timelines = []
    cumulative_time = 0.0
    output_dir = os.path.dirname(output_path) or "."
    for idx, seg in enumerate(segments):
        seg_audio = os.path.join(output_dir, f"temp_audio_{idx}.mp3")
        dur = get_audio_duration(seg_audio) if os.path.exists(seg_audio) else (seg["end"] - seg["start"])
        segment_timelines.append({
            "title": seg.get("title", f"第 {idx+1} 节") or f"第 {idx+1} 节",
            "start_time": cumulative_time,
            "duration": dur,
            "end_time": cumulative_time + dur
        })
        cumulative_time += dur
        
    actual_total_duration = cumulative_time
    
    # 预计算章节在进度条上的 X 像素边界，保证无缝拼接
    x_coords = []
    x_coords.append(0)
    current_cum_dur = 0.0
    for seg_t in segment_timelines:
        current_cum_dur += seg_t["duration"]
        x_coords.append(int(width * (current_cum_dur / actual_total_duration)))
        
    for idx in range(total_frames):
        ret, frame = cap.read()
        if not ret:
            break
            
        t = idx / fps
        
        # 找到当前所处的活跃章节
        active_seg_idx = 0
        for s_idx, seg_t in enumerate(segment_timelines):
            if seg_t["start_time"] <= t <= seg_t["end_time"]:
                active_seg_idx = s_idx
                break
        else:
            if t > actual_total_duration:
                active_seg_idx = len(segment_timelines) - 1
                
        # 渲染底层背景
        if green_screen:
            if overlay_bg == "green":
                pil_img = Image.new("RGBA", (width, height), (0, 255, 0, 255))
            else:
                pil_img = Image.new("RGBA", (width, height), (0, 0, 0, 255))
        else:
            pil_img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
            
        overlay = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
        draw_overlay = ImageDraw.Draw(overlay)
        
        if position == "bottom":
            y1 = height - bar_height
            y2 = height
        else:
            y1 = 0
            y2 = bar_height
            
        for s_idx, seg_t in enumerate(segment_timelines):
            x1 = x_coords[s_idx]
            x2 = x_coords[s_idx + 1]
            
            is_completed = s_idx < active_seg_idx
            is_active = s_idx == active_seg_idx
            
            if is_completed:
                fill = 1.0
            elif is_active:
                fill = min(1.0, max(0.0, (t - seg_t["start_time"]) / seg_t["duration"]))
            else:
                fill = 0.0
                
            # 绘制未播放的底色条
            draw_overlay.rectangle([x1, y1, x2, y2], fill=(rgb_unfilled[0], rgb_unfilled[1], rgb_unfilled[2], alpha))
            
            # 绘制播放部分的白色/棕色高亮条
            if fill > 0.0:
                filled_x2 = x1 + int((x2 - x1) * fill)
                draw_overlay.rectangle([x1, y1, filled_x2, y2], fill=(rgb_filled[0], rgb_filled[1], rgb_filled[2], alpha))
                
            # 绘制分段线 (按比例缩放其粗细)
            if s_idx < len(segment_timelines) - 1:
                divider_thickness = max(2, int(2 * scale))
                draw_overlay.rectangle([x2 - divider_thickness, y1, x2, y2], fill=(rgb_divider[0], rgb_divider[1], rgb_divider[2], alpha))
                
            # 绘制文字（在每一格内部居中）
            title_text = seg_t["title"]
            bbox = draw_overlay.textbbox((0, 0), title_text, font=font_pb)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            
            # 水平和垂直居中
            tx = x1 + (x2 - x1 - tw) // 2
            ty = y1 + (bar_height - th) // 2 - int(2 * scale)
            
            draw_overlay.text((tx, ty), title_text, font=font_pb, fill=(rgb_text[0], rgb_text[1], rgb_text[2], alpha))
            
        # 绘制顶部/底部阴影渐变 (按比例缩放其高度)
        shadow_rgb = (60, 40, 20)
        shadow_base_opacity = 0.18
        shadow_height = int(8 * scale)
        if position == "bottom":
            for dy in range(shadow_height):
                y = y1 - shadow_height + dy
                opacity = shadow_base_opacity * (dy / shadow_height) * effective_opacity
                draw_overlay.rectangle([0, y, width, y + 1], fill=(shadow_rgb[0], shadow_rgb[1], shadow_rgb[2], int(255 * opacity)))
        else:
            for dy in range(shadow_height):
                y = y2 + dy
                opacity = shadow_base_opacity * (1.0 - dy / shadow_height) * effective_opacity
                draw_overlay.rectangle([0, y, width, y + 1], fill=(shadow_rgb[0], shadow_rgb[1], shadow_rgb[2], int(255 * opacity)))
                
        pil_img = Image.alpha_composite(pil_img, overlay)
        frame_drawn = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
        writer.write(frame_drawn)
        
    cap.release()
    writer.release()
    print("[Video Helper] 全局分段章节进度条绘制完毕。")



def merge_srt_files(srt_paths, durations, output_path):
    """
    将各个分段的子字幕文件合并为一个全局字幕文件，自动累加时间偏移量。
    """
    global_subs = []
    cumulative_time = 0.0
    
    for srt_path, duration in zip(srt_paths, durations):
        if os.path.exists(srt_path):
            subs = parse_srt(srt_path)
            for sub in subs:
                global_subs.append({
                    "start": sub["start"] + cumulative_time,
                    "end": sub["end"] + cumulative_time,
                    "text": sub["text"]
                })
        cumulative_time += duration
        
    with open(output_path, "w", encoding="utf-8") as f:
        for idx, sub in enumerate(global_subs, 1):
            f.write(f"{idx}\n")
            start_str = format_srt_time(sub["start"])
            end_str = format_srt_time(sub["end"])
            f.write(f"{start_str} --> {end_str}\n")
            f.write(f"{sub['text']}\n\n")

def process_video(input_video_path, srt_path, audio_path, config, output_video_path):
    """
    保留原有单段视频渲染的函数，以备降级或传统不分段的录屏使用。
    """
    target_duration = get_audio_duration(audio_path)
    if target_duration == 0.0:
        raise ValueError("[Video Helper] 无法读取配音音频时长。")
    
    cap = cv2.VideoCapture(input_video_path)
    if not cap.isOpened():
        raise IOError(f"[Video Helper] 无法打开输入视频: {input_video_path}")
        
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    if fps <= 0:
        fps = 30.0
        
    video_config = config.get("video", {}) if config else {}
    aspect_ratio = video_config.get("aspect_ratio", "16:9")
    layout_style = video_config.get("layout_style", "fit_blur")
    
    is_9_16 = (aspect_ratio == "9:16")
    out_w, out_h = (1080, 1920) if is_9_16 else (width, height)
    draw_w, draw_h = out_w, out_h
        
    output_total_frames = int(target_duration * fps)
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(output_video_path, fourcc, fps, (out_w, out_h))
    
    subtitles = parse_srt(srt_path)
    sub_config = config.get("subtitle", {})
    font_size = sub_config.get("font_size", 26)
    bgr_font_color = sub_config.get("font_color", [255, 255, 255])
    rgb_font_color = (bgr_font_color[2], bgr_font_color[1], bgr_font_color[0])
    bgr_bg_color = sub_config.get("bg_color", [0, 0, 0, 120])
    rgba_bg_color = (bgr_bg_color[2], bgr_bg_color[1], bgr_bg_color[0], bgr_bg_color[3])
    bottom_margin = sub_config.get("bottom_margin", 60)
    
    pb_config = config.get("progress_bar", {})
    pb_enabled = pb_config.get("enabled", True)
    pb_color = tuple(pb_config.get("color", [0, 0, 255]))
    pb_height = pb_config.get("height", 6)
    
    font_path = get_system_font()
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()

    current_input_frame_idx = -1
    last_read_frame = None
    
    for out_idx in range(output_total_frames):
        t = out_idx / fps
        target_input_idx = int(out_idx * (total_frames - 1) / (output_total_frames - 1)) if output_total_frames > 1 else 0
        
        while current_input_frame_idx < target_input_idx:
            ret, frame = cap.read()
            if not ret:
                break
            current_input_frame_idx += 1
            last_read_frame = frame
            
        if last_read_frame is None:
            last_read_frame = np.zeros((height, width, 3), dtype=np.uint8)
            
        frame_to_draw = last_read_frame.copy()
        
        # 如果是 9:16 且读取的是 16:9 横屏帧，则进行排版转换
        if is_9_16 and frame_to_draw.shape[1] != out_w:
            frame_to_draw = format_frame_9_16(frame_to_draw, out_w, out_h, layout_style)
            
        if pb_enabled:
            progress_ratio = min(t / target_duration, 1.0)
            bar_width = int(draw_w * progress_ratio)
            cv2.rectangle(frame_to_draw, (0, draw_h - pb_height), (bar_width, draw_h), pb_color, -1)
            
        active_subtitle = None
        for sub in subtitles:
            if sub["start"] <= t <= sub["end"]:
                active_subtitle = sub["text"]
                break
                
        if active_subtitle:
            pil_img = Image.fromarray(cv2.cvtColor(frame_to_draw, cv2.COLOR_BGR2RGB)).convert("RGBA")
            overlay = Image.new("RGBA", pil_img.size, (0, 0, 0, 0))
            draw_overlay = ImageDraw.Draw(overlay)
            
            text_bbox = draw_overlay.textbbox((0, 0), active_subtitle, font=font)
            tw = text_bbox[2] - text_bbox[0]
            th = text_bbox[3] - text_bbox[1]
            
            tx = (draw_w - tw) // 2
            ty = draw_h - pb_height - bottom_margin - th
            
            pad_x, pad_y = 12, 6
            box_x1 = max(0, tx - pad_x)
            box_y1 = max(0, ty - pad_y)
            box_x2 = min(draw_w, tx + tw + pad_x)
            box_y2 = min(draw_h, ty + th + pad_y + 4)
            
            draw_overlay.rectangle([box_x1, box_y1, box_x2, box_y2], fill=rgba_bg_color)
            pil_img = Image.alpha_composite(pil_img, overlay)
            
            draw_text = ImageDraw.Draw(pil_img)
            draw_text.text((tx, ty - 2), active_subtitle, font=font, fill=rgb_font_color)
            frame_to_draw = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGBA2BGR)
            
        writer.write(frame_to_draw)
        
    cap.release()
    writer.release()
