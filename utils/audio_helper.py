import os
import subprocess
import urllib.request
import imageio_ffmpeg as gp

def download_bgm(url, output_path):
    """
    如果本地不存在 bgm.mp3，则自动从指定的 URL 下载。
    """
    if os.path.exists(output_path):
        print(f"[BGM] 背景音乐已存在: {output_path}")
        return True
        
    # 自愈式优化：如果根目录下已有 bgm.mp3，直接复制，避免重复下载 8.9MB
    if os.path.exists("bgm.mp3"):
        print(f"[BGM] 发现根目录下已缓存 bgm.mp3，直接复制到项目路径...")
        import shutil
        shutil.copyfile("bgm.mp3", output_path)
        return True
    
    print(f"[BGM] 正在下载免版权背景音乐: {url}...")
    try:
        # 使用自定义的 User-Agent 头部防止被服务器拦截
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=30) as response, open(output_path, 'wb') as out_file:
            out_file.write(response.read())
        print("[BGM] 背景音乐下载成功！")
        return True
    except Exception as e:
        print(f"[BGM] 背景音乐下载失败: {e}。您可以在当前目录下手动放置一个命名为 bgm.mp3 的背景音乐文件。")
        return False

def download_sound_effect(url, output_path, name="音效"):
    """
    如果本地不存在对应的音效文件，则自动从网络下载。
    """
    if os.path.exists(output_path):
        return True
    
    print(f"[Audio Helper] 正在下载{name}: {url}...")
    try:
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=30) as response, open(output_path, 'wb') as out_file:
            out_file.write(response.read())
        print(f"[Audio Helper] {name}下载成功！")
        return True
    except Exception as e:
        print(f"[Audio Helper] {name}下载失败: {e}。")
        return False

def mix_audio(voiceover_path, bgm_path, bgm_volume, output_path, typewriter_segments=None):
    """
    使用 FFmpeg 将配音、可选的背景音乐和可选的打字机音效混音。
    """
    ffmpeg_exe = gp.get_ffmpeg_exe()
    
    # 检查并自动获取打字机默认音效 (自愈式)
    typing_sound = "typing.mp3"
    if typewriter_segments:
        download_sound_effect(
            "https://assets.mixkit.co/active_storage/sfx/2568/2568-84.wav", # 极客打字机敲击声
            typing_sound,
            "打字击键音效"
        )
        if not os.path.exists(typing_sound):
            # 备用静音占位，防止 FFmpeg 报错
            cmd_create_silent = [ffmpeg_exe, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "5", typing_sound]
            subprocess.run(cmd_create_silent, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # 1. 如果没有背景音乐也没有打字机音效，直接复制配音
    has_bgm = bgm_path and os.path.exists(bgm_path)
    has_typing = typewriter_segments and os.path.exists(typing_sound)
    
    if not has_bgm and not has_typing:
        import shutil
        shutil.copyfile(voiceover_path, output_path)
        print("[Audio Mixer] 未配置背景音乐且无打字机音效，已直接复制配音文件。")
        return

    # 2. 构建混音输入
    inputs = [
        "-i", voiceover_path,
    ]
    filter_parts = [
        "[0:a]volume=1.0[vo]",
    ]
    mix_sources = ["[vo]"]
    
    input_offset = 1
    if has_bgm:
        inputs.extend([
            "-stream_loop", "-1",
            "-i", bgm_path
        ])
        filter_parts.append(f"[1:a]volume={bgm_volume}[bg]")
        mix_sources.append("[bg]")
        input_offset = 2
        
    if has_typing:
        input_idx = input_offset
        for start_sec, dur_sec in typewriter_segments:
            inputs.extend([
                "-ss", "0.0",
                "-t", f"{dur_sec:.2f}",
                "-stream_loop", "-1",
                "-i", typing_sound
            ])
            
            delay_ms = int(start_sec * 1000)
            filter_parts.append(
                f"[{input_idx}:a]volume=0.35,adelay={delay_ms}|{delay_ms}[type_{input_idx}]"
            )
            mix_sources.append(f"[type_{input_idx}]")
            input_idx += 1
            
    # 合并 amix 滤镜
    mix_count = len(mix_sources)
    mix_inputs_str = "".join(mix_sources)
    filter_parts.append(
        f"{mix_inputs_str}amix=inputs={mix_count}:duration=first[a]"
    )
    
    filter_complex_str = ";".join(filter_parts)
    
    cmd = [ffmpeg_exe, "-y"] + inputs + [
        "-filter_complex", filter_complex_str,
        "-map", "[a]",
        "-ac", "2",
        output_path
    ]
    
    print("[Audio Mixer] 正在进行音频多轨高级混音...")
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        error_msg = result.stderr.decode('utf-8', errors='ignore')
        print(f"[Audio Mixer] 混音失败: {error_msg}")
        raise RuntimeError(f"FFmpeg audio mixing failed: {error_msg}")
    print(f"[Audio Mixer] 音频合成成功: {output_path}")

