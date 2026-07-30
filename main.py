import os
import sys

def setup_system_proxy():
    import os
    import sys
    if os.environ.get("HTTP_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("http_proxy") or os.environ.get("https_proxy"):
        return
    if sys.platform != 'win32':
        return
    try:
        import winreg
        reg = winreg.ConnectRegistry(None, winreg.HKEY_CURRENT_USER)
        key = winreg.OpenKey(reg, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        proxy_enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
        if proxy_enable:
            proxy_server, _ = winreg.QueryValueEx(key, "ProxyServer")
            if proxy_server:
                proxy_url = proxy_server
                if not proxy_url.startswith("http://") and not proxy_url.startswith("https://"):
                    proxy_url = f"http://{proxy_url}"
                os.environ["HTTP_PROXY"] = proxy_url
                os.environ["HTTPS_PROXY"] = proxy_url
                print(f"[Proxy Auto-Config] 已自动检测并应用 Windows 系统代理: {proxy_url}")
    except Exception:
        pass

setup_system_proxy()
import yaml
import re
import subprocess
import argparse
import imageio_ffmpeg as gp
from utils.tts_helper import generate_tts
from utils.audio_helper import download_bgm, mix_audio
from utils.video_helper import (
    process_video,
    process_video_segment,
    draw_global_progress_bar,
    merge_srt_files,
    remove_static_segments,
    get_audio_duration
)
from utils.gemini_helper import generate_script_from_video

# 强制将标准输出编码设置为 UTF-8，防止 Windows 终端打印表情符号时发生 GBK 编码错误
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

def load_config(config_path="config.yaml"):
    """
    加载配置文件 config.yaml
    """
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"[Main] 配置文件 {config_path} 不存在！")
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def merge_video_audio(video_path, audio_path, output_path):
    """
    使用 FFmpeg 极速合并视频轨和混音后的音频轨。
    """
    ffmpeg_exe = gp.get_ffmpeg_exe()
    cmd = [
        ffmpeg_exe, "-y",
        "-i", video_path,
        "-i", audio_path,
        "-c:v", "copy",
        "-c:a", "aac",
        output_path
    ]
    print("[Main] 正在将画面与混音音频合并...")
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        error_msg = result.stderr.decode('utf-8', errors='ignore')
        print(f"[Main] 合并音视频失败: {error_msg}")
        raise RuntimeError(f"FFmpeg merging failed: {error_msg}")
    print(f"[Main] 视频音频合并成功: {output_path}")

def clean_temp_files(files):
    """
    清理临时缓存文件
    """
    for file in files:
        if os.path.exists(file):
            try:
                os.remove(file)
                print(f"[Main] 已清理临时文件: {file}")
            except Exception as e:
                print(f"[Main] 清理临时文件失败: {file}, 错误: {e}")

def parse_script_segments(script_path):
    """
    解析带有时间戳标记的剧本脚本文件。
    """
    segments = []
    if not os.path.exists(script_path):
        return segments
        
    with open(script_path, "r", encoding="utf-8") as f:
        content = f.read().strip()
        
    # 匹配 "[分钟:秒钟 - 分钟:秒钟 ...]" 格式，支持在此区间后跟随任意可选参数
    pattern = r'\[\s*(\d+):(\d+)\s*-\s*(\d+):(\d+)([^\]]*)\]'
    matches = list(re.finditer(pattern, content))
    
    if not matches:
        return segments # 未找到标签，返回空列表
        
    for idx, match in enumerate(matches):
        m1, s1, m2, s2 = int(match.group(1)), int(match.group(2)), int(match.group(3)), int(match.group(4))
        start_time = m1 * 60 + s1
        end_time = m2 * 60 + s2
        params_str = match.group(5).strip()
        
        # 默认参数值
        seg_data = {
            "start": start_time,
            "end": end_time,
            "freeze": 0.0,
            "mode": "freeze",
            "title": "",
            "transition": "",
            "effect": ""
        }
        
        # 使用正则匹配任意 key=value 键值对，兼容有无双引号、多空格等情况
        kv_pattern = r'(\w+)\s*=\s*(?:"([^"]*)"|([^,\s]*))'
        for kv_match in re.finditer(kv_pattern, params_str):
            k = kv_match.group(1).lower()
            v = kv_match.group(2) if kv_match.group(2) is not None else kv_match.group(3)
            if k == "freeze":
                try:
                    seg_data["freeze"] = float(v)
                except ValueError:
                    pass
            elif k in ["mode", "title", "transition", "effect"]:
                seg_data[k] = v
                
        # 提取当前标签与下一个标签之间的旁白文本
        start_pos = match.end()
        end_pos = matches[idx+1].start() if idx + 1 < len(matches) else len(content)
        text = content[start_pos:end_pos].strip()
        
        # 过滤杂乱换行符并保留单空格
        text = re.sub(r'\s+', ' ', text)
        seg_data["text"] = text
        
        segments.append(seg_data)
    return segments

def extract_project_name(script_path, default_name):
    """
    从剧本文件的头部提取元数据项目名称 (# name: XXX)
    """
    if not os.path.exists(script_path):
        return default_name
    with open(script_path, "r", encoding="utf-8") as f:
        for _ in range(10):  # 读取前10行
            line = f.readline()
            if not line:
                break
            if line.startswith("# name:") or line.startswith("# project_name:"):
                return line.split(":", 1)[1].strip()
    return default_name

def main():
    print("="*60)
    print("        AI 视频自动剪辑与配音工具 v2.0")
    print("="*60)
    
    # 解析命令行参数
    parser = argparse.ArgumentParser(description="AI 视频自动剪辑与配音工具 (可视化 & 归类强化版)")
    parser.add_argument("--video", type=str, default="recording.mp4", help="输入录屏视频路径")
    parser.add_argument("--bgm", type=str, default="", help="背景音乐路径")
    parser.add_argument("--avatar", type=str, default="", help="站位肖像图路径")
    parser.add_argument("--project-name", type=str, default="", help="指定项目工程名称")
    parser.add_argument("--config", type=str, default="config.yaml", help="配置文件路径")
    parser.add_argument("--script", type=str, default="", help="旁白剧本路径")
    parser.add_argument("--video-mode", type=str, default="", help="视频剪辑模式(long/short)")
    parser.add_argument("--aspect-ratio", type=str, default="", help="输出比例(16:9/9:16)")
    parser.add_argument("--layout-style", type=str, default="", help="竖屏填充样式(fit_blur/fill/fit_black)")
    parser.add_argument("--only-keyframes", action="store_true", help="仅执行运动检测抽帧并生成 script.txt 占位大纲，随后退出")
    
    # 智能废片裁剪
    parser.add_argument("--smart-trim", type=str, default=None, help="是否开启废片裁剪(true/false)")
    parser.add_argument("--smart-trim-duration", type=float, default=None, help="静止画面时长锁定阈值")
    parser.add_argument("--smart-trim-threshold", type=float, default=None, help="静止画面运动像素变化度阈值")
    
    # 章节进度条
    parser.add_argument("--progress-bar-enabled", type=str, default=None, help="是否开启章节进度条(true/false)")
    parser.add_argument("--progress-bar-type", type=str, default=None, help="进度条类型(chapter/classic)")
    parser.add_argument("--progress-bar-pos", type=str, default=None, help="进度条垂直位置(top/bottom)")
    
    # 声音克隆
    parser.add_argument("--voice-cloning-enabled", type=str, default=None, help="是否开启声音克隆(true/false)")
    parser.add_argument("--voice-cloning-provider", type=str, default=None, help="声音克隆提供商")
    parser.add_argument("--voice-cloning-key", type=str, default=None, help="声音克隆 API Key")
    parser.add_argument("--voice-cloning-id", type=str, default=None, help="声音克隆 Voice ID")
    parser.add_argument("--voice-cloning-ref", type=str, default=None, help="本地参考音频文件名或路径")
    
    # 字幕样式
    parser.add_argument("--subtitle-style", type=str, default=None, help="字幕类型(stroke/capsule/classic)")
    parser.add_argument("--subtitle-font-size", type=int, default=None, help="字幕字号")
    
    args = parser.parse_args()
    
    # 1. 检查录屏视频是否存在
    input_video = args.video
    if not os.path.exists(input_video):
        print(f"\n[错误] 未找到录屏视频文件 '{input_video}'！")
        return
        
    # 2. 读取配置文件
    try:
        config = load_config(args.config)
        print(f"[Main] 成功加载全局配置: {args.config}")
    except Exception as e:
        print(f"[Main] 加载配置失败: {e}")
        return
        
    # 命令行参数覆盖配置项
    if args.bgm:
        if "bgm" not in config:
            config["bgm"] = {}
        config["bgm"]["url"] = args.bgm
    if args.avatar:
        if "avatar" not in config:
            config["avatar"] = {}
        config["avatar"]["path"] = args.avatar
    if args.video_mode:
        if "video" not in config:
            config["video"] = {}
        config["video"]["mode"] = args.video_mode
    if args.aspect_ratio:
        if "video" not in config:
            config["video"] = {}
        config["video"]["aspect_ratio"] = args.aspect_ratio
    if args.layout_style:
        if "video" not in config:
            config["video"] = {}
        config["video"]["layout_style"] = args.layout_style

    # 智能废片裁剪参数覆盖
    if args.smart_trim is not None:
        if "smart_trim" not in config:
            config["smart_trim"] = {}
        config["smart_trim"]["enabled"] = (args.smart_trim.lower() == "true")
    if args.smart_trim_duration is not None:
        if "smart_trim" not in config:
            config["smart_trim"] = {}
        config["smart_trim"]["min_static_duration"] = args.smart_trim_duration
    if args.smart_trim_threshold is not None:
        if "smart_trim" not in config:
            config["smart_trim"] = {}
        config["smart_trim"]["difference_threshold"] = args.smart_trim_threshold

    # 章节进度条参数覆盖
    if args.progress_bar_enabled is not None:
        if "progress_bar" not in config:
            config["progress_bar"] = {}
        config["progress_bar"]["enabled"] = (args.progress_bar_enabled.lower() == "true")
    if args.progress_bar_type:
        if "progress_bar" not in config:
            config["progress_bar"] = {}
        config["progress_bar"]["type"] = args.progress_bar_type
    if args.progress_bar_pos:
        if "progress_bar" not in config:
            config["progress_bar"] = {}
        config["progress_bar"]["position"] = args.progress_bar_pos

    # 声音克隆参数覆盖
    if args.voice_cloning_enabled is not None:
        if "voice_cloning" not in config:
            config["voice_cloning"] = {}
        config["voice_cloning"]["enabled"] = (args.voice_cloning_enabled.lower() == "true")
    if args.voice_cloning_provider:
        if "voice_cloning" not in config:
            config["voice_cloning"] = {}
        config["voice_cloning"]["provider"] = args.voice_cloning_provider
    if args.voice_cloning_key:
        if "voice_cloning" not in config:
            config["voice_cloning"] = {}
        config["voice_cloning"]["api_key"] = args.voice_cloning_key
    if args.voice_cloning_id is not None:
        if "voice_cloning" not in config:
            config["voice_cloning"] = {}
        config["voice_cloning"]["voice_id"] = args.voice_cloning_id
    if args.voice_cloning_ref:
        if "voice_cloning" not in config:
            config["voice_cloning"] = {}
        config["voice_cloning"]["reference_audio"] = args.voice_cloning_ref

    # 字幕样式参数覆盖
    if args.subtitle_style:
        if "subtitle" not in config:
            config["subtitle"] = {}
        config["subtitle"]["style"] = args.subtitle_style
    if args.subtitle_font_size is not None:
        if "subtitle" not in config:
            config["subtitle"] = {}
        config["subtitle"]["font_size"] = args.subtitle_font_size


    # 2.5 确定剪映草稿存放根目录
    drafts_root = None
    if config:
        jy_config = config.get("jianying", {})
        drafts_root = jy_config.get("drafts_root")
        if drafts_root:
            drafts_root = os.path.abspath(drafts_root)
            
    if not drafts_root:
        from utils.jianying_helper import get_jianying_drafts_dir
        drafts_root = get_jianying_drafts_dir()
        
    if not drafts_root:
        drafts_root = os.path.abspath("jianying_drafts")

    import time
    timestamp = time.strftime("%Y%m%d_%H%M%S")

    # 3. 确定项目名称与归类目录
    project_name = args.project_name
    input_script = args.script
    project_dir = None
    
    # 3.1. 如果用户显式指定了外部剧本路径，直接使用该剧本所在目录作为项目目录
    if input_script:
        input_script = os.path.abspath(input_script)
        project_dir = os.path.dirname(input_script)
        if not project_name:
            project_name = os.path.basename(project_dir)
            
    # 3.2. 如果没有指定 project_dir，我们需要根据 project_name 或默认视频名生成，并附加可视化时间戳以进行版本隔离
    if not project_dir:
        if project_name:
            project_name = f"{project_name}_{timestamp}"
        else:
            video_base = os.path.splitext(os.path.basename(input_video))[0]
            project_name = f"{video_base}_自动剪辑_{timestamp}"
            
        project_dir = os.path.join(drafts_root, project_name)
        os.makedirs(project_dir, exist_ok=True)
        
    if not input_script:
        input_script = os.path.join(project_dir, "script.txt")
        
    # 4.2. 运行大模型导演生成剧本 (如果剧本不存在)
    cover_prompts = None
    social_media_prompts = None
    is_new_director_run = False
    
    if not os.path.exists(input_script):
        print(f"\n[Main] 未检测到旁白脚本文件 '{input_script}'。")
        gemini_api = os.environ.get("GEMINI_API_KEY") or config.get("gemini", {}).get("api_key")
        if gemini_api:
            print("[Main] 检测到已配置 Gemini API Key，正在启动云端大模型【双阶段音画闭环】理解视频并定位台词...")
            temp_script_path = os.path.join(project_dir, "temp_script.txt")
            success, gen_project_name, cover_prompts, social_media_prompts = generate_script_from_video(input_video, config, temp_script_path)
            if success:
                # 如果用户最初没有指定 project_name，则以大模型生成的项目名称重新定义更易读的目录名称
                if not args.project_name and gen_project_name:
                    new_project_name = f"{gen_project_name}_{timestamp}"
                    new_project_dir = os.path.join(drafts_root, new_project_name)
                    try:
                        if os.path.exists(new_project_dir):
                            import shutil
                            shutil.rmtree(new_project_dir)
                        os.rename(project_dir, new_project_dir)
                        project_name = new_project_name
                        project_dir = new_project_dir
                        input_script = os.path.join(project_dir, "script.txt")
                        temp_script_path = os.path.join(project_dir, "temp_script.txt")
                    except Exception as e_rename:
                        print(f"[Main] [警告] 重命名项目目录失败，将沿用默认项目目录: {e_rename}")
                        
                if os.path.exists(input_script):
                    os.remove(input_script)
                os.rename(temp_script_path, input_script)
                is_new_director_run = True
            else:
                print(f"[错误] 大模型脚本生成失败。请手动创建 '{input_script}' 写入解说词后再试。")
                if os.path.exists(temp_script_path):
                    os.remove(temp_script_path)
                return
            print(f"[错误] 未配置大模型 API 且 '{input_script}' 不存在。请参考说明配置 API 或手动提供该剧本。")
            return

    # 4.3. If --only-keyframes is specified, exit early.
    if args.only_keyframes:
        print("\n[Main] --only-keyframes parameter specified. Terminating early after frame extraction & script stub generation.")
        import json
        result = {
            "status": "success",
            "project_name": project_name,
            "project_dir": os.path.abspath(project_dir),
            "script_file": os.path.abspath(input_script)
        }
        # Output JSON to stdout so Agent can easily parse it
        print(f"__RESULT__:{json.dumps(result, ensure_ascii=False)}")
        return

    # 4.5. 检查并写入/补充封面提示词与社交发布建议
    prompts_path = os.path.join(project_dir, "cover_prompts.json")
    social_path = os.path.join(project_dir, "social_media_prompts.json")
    cover_cfg = config.get("cover", {})
    
    import json
    # 保存已生成的封面与文案建议
    from utils.gemini_helper import save_cover_prompts_txt, save_social_prompts_txt
    if cover_prompts:
        try:
            with open(prompts_path, "w", encoding="utf-8") as pf:
                json.dump(cover_prompts, pf, ensure_ascii=False, indent=2)
            print(f"[Main] 成功保存封面提示词 JSON: {prompts_path}")
            # 同步写入 TXT
            save_cover_prompts_txt(cover_prompts, os.path.join(project_dir, "cover_prompts.txt"))
        except Exception as e_pf:
            print(f"[Main] [警告] 保存封面提示词失败: {e_pf}")
            
    if social_media_prompts:
        try:
            with open(social_path, "w", encoding="utf-8") as sf:
                json.dump(social_media_prompts, sf, ensure_ascii=False, indent=2)
            print(f"[Main] 成功保存社交发布建议 JSON: {social_path}")
            # 同步写入 TXT
            save_social_prompts_txt(social_media_prompts, os.path.join(project_dir, "social_media_prompts.txt"))
        except Exception as e_sf:
            print(f"[Main] [警告] 保存社交发布建议失败: {e_sf}")

    # 编译模式下的补充提取逻辑
    if not os.path.exists(prompts_path) or not os.path.exists(social_path) or not os.path.exists(os.path.join(project_dir, "cover_prompts.txt")) or not os.path.exists(os.path.join(project_dir, "social_media_prompts.txt")):
        if os.path.exists(input_script):
            print("\n[Main] 检测到未完全生成封面或社交文案建议（JSON或TXT记事本缺失），正在请求 Gemini 自动提炼元数据...")
            try:
                with open(input_script, "r", encoding="utf-8") as sf:
                    script_content = sf.read()
                from utils.gemini_helper import generate_metadata_from_script
                comp_covers, comp_socials = generate_metadata_from_script(script_content, config)
                
                if comp_covers:
                    if not os.path.exists(prompts_path):
                        with open(prompts_path, "w", encoding="utf-8") as pf:
                            json.dump(comp_covers, pf, ensure_ascii=False, indent=2)
                        print(f"[Main] 成功补全封面提示词 JSON: {prompts_path}")
                    save_cover_prompts_txt(comp_covers, os.path.join(project_dir, "cover_prompts.txt"))
                    
                if comp_socials:
                    if not os.path.exists(social_path):
                        with open(social_path, "w", encoding="utf-8") as sf:
                            json.dump(comp_socials, sf, ensure_ascii=False, indent=2)
                        print(f"[Main] 成功补全社交发布建议 JSON: {social_path}")
                    save_social_prompts_txt(comp_socials, os.path.join(project_dir, "social_media_prompts.txt"))
            except Exception as e_comp_meta:
                print(f"[Main] [警告] 补全元数据失败: {e_comp_meta}")
        
    # 5. 定义项目专用文件生成路径 (统一归类，不污染根目录)
    voiceover_audio = f"{project_dir}/voiceover.mp3"
    subtitles_srt = f"{project_dir}/subtitles.srt"
    bgm_audio = f"{project_dir}/bgm.mp3"
    mixed_audio = f"{project_dir}/temp_mixed_audio.mp3"
    temp_rendered_video = f"{project_dir}/temp_rendered_video.mp4"
    temp_trimmed_video = f"{project_dir}/temp_trimmed_video.mp4"
    final_output = f"{project_dir}/{project_name}.mp4"
    
    # 5.5. 异步启动封面生成线程 (完全并发生图，不耽误本地渲染拼接效率)
    cover_thread = None
    if cover_cfg.get("enabled", True):
        import threading
        from utils.cover_helper import generate_covers_async
        cover_thread = threading.Thread(
            target=generate_covers_async,
            args=(project_dir, config, is_new_director_run),
            name="CoverGeneratorThread"
        )
        cover_thread.start()
        
    # 临时分段文件清理列表 (放入 project_dir 方便定位和清理)
    temp_segment_files = [temp_rendered_video, mixed_audio, temp_trimmed_video]
    typewriter_segs = []
    
    # 解析分段剧本
    print(f"\n[第一步] 正在从脚本 [{input_script}] 中解析解说分段...")
    segments = parse_script_segments(input_script)
    
    # 智能粗剪逻辑
    smart_trim_config = config.get("smart_trim", {})
    active_video = input_video
    
    if not segments and smart_trim_config.get("enabled", False):
        print("\n[预处理] 正在对完整录屏进行全局智能粗剪，过滤静止无操作片段...")
        try:
            trim_success = remove_static_segments(input_video, temp_trimmed_video, smart_trim_config)
            if trim_success:
                print(f"[Main] 全局粗剪预处理完成，将使用粗剪后的视频进行处理。")
                active_video = temp_trimmed_video
            else:
                print(f"[Main] 全局粗剪未生效，使用原始录屏进行处理。")
                active_video = input_video
        except Exception as e:
            print(f"[Main] 全局智能粗剪失败: {e}，将直接使用原始视频。")
            active_video = input_video
            
    voice = config.get("voice", "zh-CN-YunxiNeural")
    rate = config.get("rate", "+0%")
    pitch = config.get("pitch", "+0Hz")
    vc_config = config.get("voice_cloning", {})
    
    # 开始编译与音画合成
    if segments:
        print(f"[Main] 检测到脚本含有 {len(segments)} 个时间戳分段，进入【智能音画局部同步】模式。")
        segment_video_files = []
        segment_audio_files = []
        segment_srt_files = []
        segment_durations = []
        
        try:
            # A. 并行生成分段音频和字幕
            print("\n[Main] 正在并发请求生成所有分段的配音和字幕文件...")
            from concurrent.futures import ThreadPoolExecutor
            
            def run_gen_tts(idx, text, voice, rate, pitch, seg_audio, seg_srt, vc_config):
                print(f"   [TTS] 开始生成分段 [{idx+1}] 的音频和字幕...")
                generate_tts(text, voice, rate, pitch, seg_audio, seg_srt, vc_config=vc_config)
                print(f"   [TTS] 分段 [{idx+1}] 生成完成。")
                
            with ThreadPoolExecutor(max_workers=5) as executor:
                futures = []
                for idx, seg in enumerate(segments):
                    seg_audio = f"{project_dir}/temp_audio_{idx}.mp3"
                    seg_srt = f"{project_dir}/temp_sub_{idx}.srt"
                    seg_video = f"{project_dir}/temp_video_{idx}.mp4"
                    
                    temp_segment_files.extend([seg_audio, seg_srt, seg_video])
                    segment_audio_files.append(seg_audio)
                    segment_srt_files.append(seg_srt)
                    segment_video_files.append(seg_video)
                    
                    futures.append(executor.submit(
                        run_gen_tts, idx, seg["text"], voice, rate, pitch, seg_audio, seg_srt, vc_config
                    ))
                for fut in futures:
                    fut.result()
            print("[Main] 所有分段配音和字幕并发生成成功。开始进行音画定位与视频渲染...")
            
            # B. 依次对视频切片进行变速对齐与粗剪渲染
            for idx, seg in enumerate(segments):
                seg_audio = segment_audio_files[idx]
                seg_srt = segment_srt_files[idx]
                seg_video = segment_video_files[idx]
                
                print(f"\n>> 正在处理分段 [{idx+1}/{len(segments)}]: 原视频时间 {seg['start']}s -> {seg['end']}s")
                seg_duration = get_audio_duration(seg_audio)
                segment_durations.append(seg_duration)
                
                process_video_segment(active_video, seg["start"], seg["end"], seg_srt, seg_duration, config, seg_video, freeze_duration=seg.get("freeze", 0.0), freeze_mode=seg.get("mode", "freeze"))
                
            # D. 无缝拼接所有处理好的音视频分段
            print("\n[Main] 正在无缝拼接所有处理好的音视频分段...")
            ffmpeg_exe = gp.get_ffmpeg_exe()
            
            # 写入视频拼接文件列表
            video_list_txt = f"{project_dir}/temp_video_list.txt"
            temp_segment_files.append(video_list_txt)
            with open(video_list_txt, "w", encoding="utf-8") as f:
                for file in segment_video_files:
                    f.write(f"file '{os.path.basename(file)}'\n")
                    
            # 写入音频拼接文件列表
            audio_list_txt = f"{project_dir}/temp_audio_list.txt"
            temp_segment_files.append(audio_list_txt)
            with open(audio_list_txt, "w", encoding="utf-8") as f:
                for file in segment_audio_files:
                    f.write(f"file '{os.path.basename(file)}'\n")
                    
            # 合并视频段 (不含进度条)
            temp_combined_video = f"{project_dir}/temp_combined_video_no_pb.mp4"
            temp_segment_files.append(temp_combined_video)
            cmd_v = [ffmpeg_exe, "-y", "-f", "concat", "-safe", "0", "-i", "temp_video_list.txt", "-c", "copy", "temp_combined_video_no_pb.mp4"]
            subprocess.run(cmd_v, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, cwd=project_dir)
            
            # 合并配音音频段
            cmd_a = [ffmpeg_exe, "-y", "-f", "concat", "-safe", "0", "-i", "temp_audio_list.txt", "-c", "copy", "voiceover.mp3"]
            subprocess.run(cmd_a, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, cwd=project_dir)
            
            # E. 绘制全局进度条
            draw_global_progress_bar(temp_combined_video, temp_rendered_video, config, segments=segments)
            
            # E.1 绘制用于剪映工程轨道的进度条贴片视频 (黑底或绿底)
            temp_pb_overlay = f"{project_dir}/temp_progress_bar_overlay.mp4"
            temp_segment_files.append(temp_pb_overlay)
            draw_global_progress_bar(temp_combined_video, temp_pb_overlay, config, segments=segments, green_screen=True)
            
            # E.5 提取打字机分段时间轴
            curr_t = 0.0
            for idx, seg in enumerate(segments):
                dur = segment_durations[idx]
                if seg.get("mode") == "typewriter":
                    typewriter_segs.append((curr_t, dur))
                curr_t += dur
            
            # F. 合并字幕文件为全局 SRT
            merge_srt_files(segment_srt_files, segment_durations, subtitles_srt)
            
            audio_source = voiceover_audio
            print("[Main] 分段音视频拼接与渲染成功。")
            
        except Exception as e:
            print(f"[Main] [错误] 分段同步流水线执行失败: {e}")
            clean_temp_files(temp_segment_files)
            clean_temp_files([temp_trimmed_video])
            return
            
    else:
        print("[Main] 未检测到分段标签，进入【整片拉伸】常规模式。")
        try:
            with open(input_script, "r", encoding="utf-8") as f:
                script_text = f.read().strip()
            generate_tts(script_text, voice, rate, pitch, voiceover_audio, subtitles_srt, vc_config=vc_config)
            print(f"[Main] 配音生成成功: {voiceover_audio}")
            print(f"[Main] 字幕生成成功: {subtitles_srt}")
            process_video(active_video, subtitles_srt, voiceover_audio, config, temp_rendered_video)
            audio_source = voiceover_audio
        except Exception as e:
            print(f"[Main] 整片处理失败: {e}")
            clean_temp_files([temp_trimmed_video])
            return
            
    # 8. 配置与下载背景音乐 (BGM)
    print("\n[第二步] 正在配置背景音乐...")
    bgm_config = config.get("bgm", {})
    bgm_url = bgm_config.get("url", "")
    bgm_volume = bgm_config.get("volume", 0.12)
    
    if bgm_url:
        bgm_success = download_bgm(bgm_url, bgm_audio)
        if not bgm_success:
            print("[警告] 无法获取默认背景音乐，将跳过配乐步骤。")
            bgm_audio_active = None
        else:
            bgm_audio_active = bgm_audio
    else:
        bgm_audio_active = None
        print("[Main] 未配置背景音乐 URL，将不使用背景音乐。")
        
    # 9. 音频混音
    has_bgm = bgm_audio_active and os.path.exists(bgm_audio_active)
    has_typing = len(typewriter_segs) > 0
    
    if has_bgm or has_typing:
        try:
            bgm_path_to_mix = bgm_audio_active if has_bgm else None
            mix_audio(audio_source, bgm_path_to_mix, bgm_volume, mixed_audio, typewriter_segments=typewriter_segs)
            final_audio_source = mixed_audio
        except Exception as e:
            print(f"[Main] 音频混音失败: {e}，将仅使用配音。")
            final_audio_source = audio_source
    else:
        final_audio_source = audio_source
        
    # 10. 合并最终成品
    print("\n[第三步] 正在进行最终音视频封装...")
    try:
        merge_video_audio(temp_rendered_video, final_audio_source, final_output)
        print("="*60)
        print("🎉 恭喜！AI 视频自动剪辑合成成功！")
        print(f"👉 最终成品视频已输出至: {os.path.abspath(final_output)}")
        print(f"👉 生成的配音已保留在: {os.path.abspath(voiceover_audio)}")
        print(f"👉 生成的字幕已保留在: {os.path.abspath(subtitles_srt)}")
        print("="*60)
        
        # 10.5. 导出剪映工程草稿
        print("\n[第四步] 正在生成对应的剪映专业版草稿...")
        try:
            from utils.jianying_helper import create_jianying_project
            pb_overlay_file = temp_pb_overlay if os.path.exists(temp_pb_overlay) else None
            create_jianying_project(
                segments=segments,
                video_path=input_video,
                srt_path=subtitles_srt,
                bgm_path=bgm_audio_active,
                bgm_volume=bgm_volume,
                project_name=project_name,
                config=config,
                green_pb_path=pb_overlay_file
            )
        except Exception as e_draft:
            print(f"[Main] [警告] 生成剪映草稿失败: {e_draft}")
        
        # 10.6. 等待封面生图线程结束
        if cover_thread and cover_thread.is_alive():
            print("\n[Main] 正在等待后台封面生图线程结束...")
            cover_thread.join()
            print("[Main] 封面生图线程已合并。")
    except Exception as e:
        print(f"[Main] 封装视频合并失败: {e}")
    finally:
        # 11. 清理所有临时文件
        print("\n[第五步] 正在清理临时缓存...")
        clean_temp_files([temp_rendered_video, mixed_audio, temp_trimmed_video])
        clean_temp_files(temp_segment_files)

if __name__ == "__main__":
    main()
