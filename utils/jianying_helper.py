import os
import shutil
import cv2
import json
import pyJianYingDraft as draft
from utils.video_helper import parse_srt
from utils.resource_helper import resolve_transition, resolve_scene_effect

def get_jianying_drafts_dir():
    """
    获取本机剪映 Pro 的草稿目录。
    """
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        path = os.path.join(local_appdata, "JianyingPro", "User Data", "Projects", "com.lveditor.draft")
        if os.path.exists(path):
            return path
    return None

def replace_paths_in_draft(project_dir, config):
    """
    替换草稿 JSON 文件中的所有绝对路径为跨设备主剪辑机 (DESKTOP-IUP990F) 上的物理绝对路径。
    这彻底解决了由于异机运行导致的“素材丢失”报错问题。
    """
    if not config:
        return
        
    jy_config = config.get("jianying", {})
    mapping = jy_config.get("path_mapping", {})
    if not mapping:
        print("[Jianying Draft] config.yaml 中没有配置 path_mapping，跳过路径替换。")
        return
        
    print("[Jianying Draft] 正在对草稿中的素材绝对路径进行跨设备物理路径映射...")
    for root, dirs, files in os.walk(project_dir):
        for file in files:
            if file.endswith(".json"):
                file_path = os.path.join(root, file)
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    modified = False
                    # 按键的长度从长到短排序，防止子串替换时发生部分替换 Bug
                    sorted_mapping = sorted(mapping.items(), key=lambda x: len(x[0]), reverse=True)
                    for local_prefix, remote_prefix in sorted_mapping:
                        # 标准化斜杠表示
                        local_f = local_prefix.replace("\\", "/")
                        local_b = local_prefix.replace("/", "\\")
                        remote_f = remote_prefix.replace("\\", "/")
                        remote_b = remote_prefix.replace("/", "\\")
                        
                        # JSON 中的转义反斜杠表示 (\\\\)
                        local_escaped = local_b.replace("\\", "\\\\")
                        remote_escaped = remote_b.replace("\\", "\\\\")
                        
                        # 检测并进行替换
                        if local_escaped in content:
                            content = content.replace(local_escaped, remote_escaped)
                            modified = True
                        if local_f in content:
                            content = content.replace(local_f, remote_f)
                            modified = True
                        if local_b in content:
                            content = content.replace(local_b, remote_b)
                            modified = True
                            
                    if modified:
                        with open(file_path, "w", encoding="utf-8") as f:
                            f.write(content)
                        print(f"  [Jianying Draft] 已成功映射文件中的路径: {os.path.basename(file_path)}")
                except Exception as e:
                    print(f"  [Jianying Draft] [警告] 替换文件 {file_path} 时出错: {e}")
    print("[Jianying Draft] 跨设备物理路径映射处理完成。")

def apply_layout_style_to_segment(video_seg, aspect_ratio, layout_style):
    if aspect_ratio == "9:16":
        if layout_style == "fill":
            video_seg.clip_settings.scale_x = 3.16
            video_seg.clip_settings.scale_y = 3.16
        elif layout_style == "fit_blur":
            try:
                video_seg.add_background_filling(fill_type="blur", blur=0.375)
            except Exception as e_bg:
                print(f"  [Jianying Draft] [警告] 无法添加模糊背景填充: {e_bg}")

def create_jianying_project(segments, video_path, srt_path, bgm_path, bgm_volume, project_name="自动剪辑草稿", config=None, green_pb_path=None):
    """
    根据自动剪辑流程中的分段和素材，直接输出一个剪映专业版工程草稿。
    使用微秒(Microseconds)整型进行所有时间轴的计算，绝对避免浮点数精度与文件实际长度不符而报错的问题。
    """
    # 1. 决定保存的草稿根目录
    drafts_root = None
    if config:
        jy_config = config.get("jianying", {})
        drafts_root = jy_config.get("drafts_root")
        if drafts_root:
            drafts_root = os.path.abspath(drafts_root)
            
    if not drafts_root:
        drafts_root = get_jianying_drafts_dir()
        
    auto_imported = True
    if not drafts_root:
        # 写入本地 workspace
        drafts_root = os.path.abspath("jianying_drafts")
        auto_imported = False

    os.makedirs(drafts_root, exist_ok=True)
    
    # 读取视频比例及布局设置
    video_config = config.get("video", {}) if config else {}
    aspect_ratio = video_config.get("aspect_ratio", "16:9")
    layout_style = video_config.get("layout_style", "fit_blur")
    
    if aspect_ratio == "9:16":
        width, height = 1080, 1920
    else:
        width, height = 1920, 1080
    
    # 2. 准备草稿文件夹，通过临时重命名避开 pyJianYingDraft 的直接删除，并保留已有素材与成品文件
    project_dir = os.path.join(drafts_root, project_name)
    temp_backup_dir = project_dir + "_temp_backup"
    
    if os.path.exists(project_dir):
        if os.path.exists(temp_backup_dir):
            try:
                shutil.rmtree(temp_backup_dir)
            except Exception as e_rm:
                print(f"[Jianying Draft] 无法清理旧的临时备份文件夹: {e_rm}")
        try:
            os.rename(project_dir, temp_backup_dir)
        except Exception as e_rename:
            print(f"[Jianying Draft] 无法重命名备份项目文件夹: {e_rename}")
            
    # 3. 初始化 DraftFolder 并创建草稿 (设置 allow_replace=True 清理可能存在的残留文件夹)
    folder = draft.DraftFolder(drafts_root)
    script = folder.create_draft(project_name, width=width, height=height, allow_replace=True)
    
    # 3.2. 如果有备份，将旧文件移动回来，与新建的草稿文件进行无缝合并
    if os.path.exists(temp_backup_dir):
        print("[Jianying Draft] 正在还原并合并之前的成品视频与素材文件...")
        try:
            for item in os.listdir(temp_backup_dir):
                # 排除由 create_draft 新生成的草稿配置文件，防止覆盖新草稿
                if item in ["draft_content.json", "draft_meta_info.json", "assets", "voiceovers"]:
                    continue
                src_path = os.path.join(temp_backup_dir, item)
                dst_path = os.path.join(project_dir, item)
                shutil.move(src_path, dst_path)
            shutil.rmtree(temp_backup_dir)
            print("[Jianying Draft] 还原与合并完成。")
        except Exception as e_restore:
            print(f"[Jianying Draft] [警告] 还原合并旧文件失败: {e_restore}")
    
    # 3.5. 拷贝视频和 BGM 素材到 assets 子目录下，实现 100% 自包含并符合剪映工程规范
    print("[Jianying Draft] 正在复制视频素材到草稿 assets 文件夹...")
    assets_dir = os.path.join(project_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)
    
    copied_video_path = os.path.join(assets_dir, os.path.basename(video_path))
    shutil.copyfile(video_path, copied_video_path)
    video_abs_path = os.path.abspath(copied_video_path)
    
    copied_bgm_path = None
    if bgm_path and os.path.exists(bgm_path):
        print("[Jianying Draft] 正在复制背景音乐素材到草稿 assets 文件夹...")
        copied_bgm_path = os.path.join(assets_dir, os.path.basename(bgm_path))
        shutil.copyfile(bgm_path, copied_bgm_path)
    
    # 复制并加载绿幕进度条视频素材
    copied_green_pb_path = None
    green_pb_mat = None
    if green_pb_path and os.path.exists(green_pb_path):
        print("[Jianying Draft] 正在复制绿幕进度条素材到草稿 assets 文件夹...")
        copied_green_pb_path = os.path.join(assets_dir, os.path.basename(green_pb_path))
        shutil.copyfile(green_pb_path, copied_green_pb_path)
        try:
            green_pb_abs_path = os.path.abspath(copied_green_pb_path)
            green_pb_mat = draft.VideoMaterial(green_pb_abs_path)
        except Exception as e_pb:
            print(f"[Jianying Draft] [警告] 加载绿幕进度条素材失败: {e_pb}")
    
    # 复制并加载主讲形象占位素材
    copied_avatar_path = None
    avatar_mat = None
    avatar_cfg = config.get("avatar", {}) if config else {}
    if avatar_cfg.get("enabled", False):
        avatar_path = avatar_cfg.get("path", "")
        if os.path.exists(avatar_path):
            print("[Jianying Draft] 正在复制主讲形象占位素材到草稿 assets 文件夹...")
            copied_avatar_path = os.path.join(assets_dir, os.path.basename(avatar_path))
            shutil.copyfile(avatar_path, copied_avatar_path)
            try:
                avatar_abs_path = os.path.abspath(copied_avatar_path)
                avatar_mat = draft.VideoMaterial(avatar_abs_path)
            except Exception as e_mat:
                print(f"[Jianying Draft] [警告] 加载占位图素材失败: {e_mat}")

    # 4. 创建音视频和字幕轨道
    script.add_track(draft.TrackType.video, "VideoTrack")
    if green_pb_mat is not None:
        script.add_track(draft.TrackType.video, "ProgressBarTrack")
    script.add_track(draft.TrackType.audio, "VoiceoverTrack")
    script.add_track(draft.TrackType.audio, "BGMTrack")
    script.add_track(draft.TrackType.text, "SubtitleTrack")
    
    # 动态创建特效轨道
    has_any_effect = any(seg.get("effect") for seg in segments) if segments else False
    if has_any_effect:
        script.add_track(draft.TrackType.effect, "EffectTrack")
    
    # 5. 在草稿文件夹下新建 voiceovers/ 子目录，自包含存放音频
    voiceover_save_dir = os.path.join(project_dir, "voiceovers")
    os.makedirs(voiceover_save_dir, exist_ok=True)
    
    # 加载视频素材以获取其精确物理时长 (微秒) 并重用
    video_mat = draft.VideoMaterial(video_abs_path)
    video_dur_us = video_mat.duration
    
    # 6. 导入视频分段、配音分段 (使用微秒整型时间线)
    current_timeline_time_us = 0
    
    # 如果 segments 为空，代表是整片模式
    if not segments:
        # 获取视频总时长
        cap = cv2.VideoCapture(video_path)
        video_dur = 0.0
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS)
            total_frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            video_dur = total_frames / fps if fps > 0 else 0.0
            cap.release()
        
        segments = [{"start": 0.0, "end": video_dur}]

    for idx, seg in enumerate(segments):
        start = seg.get("start", 0.0)
        end = seg.get("end", 0.0)
        
        # 对应的音频路径：由于 main.py 已将输出目录统一到草稿目录下，音频文件直接位于 project_dir 内
        temp_audio_file = os.path.join(project_dir, f"temp_audio_{idx}.mp3")
        if not os.path.exists(temp_audio_file):
            fallback_voiceover = os.path.join(project_dir, "voiceover.mp3")
            if os.path.exists(fallback_voiceover):
                temp_audio_file = fallback_voiceover
            else:
                # 兜底原逻辑，检查当前工作目录
                cwd_temp_audio = f"temp_audio_{idx}.mp3"
                if os.path.exists(cwd_temp_audio):
                    temp_audio_file = cwd_temp_audio
                elif os.path.exists("voiceover.mp3"):
                    temp_audio_file = "voiceover.mp3"
                else:
                    print(f"[Jianying Draft] [警告] 找不到对应的音频文件，跳过分段 {idx}")
                    continue
            
        # 复制到草稿专用的 voiceovers 目录下
        permanent_audio_path = os.path.join(voiceover_save_dir, f"segment_{idx}.mp3")
        shutil.copyfile(temp_audio_file, permanent_audio_path)
        
        # 直接使用 pyJianYingDraft 加载音频素材，获取其精确的微秒时长
        audio_mat = draft.AudioMaterial(permanent_audio_path)
        target_dur_us = audio_mat.duration  # 微秒整型
        
        if target_dur_us <= 0:
            target_dur_us = int((end - start) * 1000000)  # 兜底
            
        start_us = int(start * 1000000)
        end_us = int(end * 1000000)
        
        # 限制切片范围在视频的真实物理时长内，防止 pyJianYingDraft 因超限抛出 ValueError
        if start_us >= video_dur_us:
            start_us = max(0, video_dur_us - 100000)  # 保证至少 100ms
        if end_us > video_dur_us:
            end_us = video_dur_us
            
        src_dur_us = end_us - start_us
        if src_dur_us <= 0:
            src_dur_us = target_dur_us
            
        freeze_sec = seg.get("freeze", 0.0)
        freeze_dur_us = int(freeze_sec * 1000000)
        if freeze_dur_us >= target_dur_us:
            freeze_dur_us = target_dur_us - 100000
        if freeze_dur_us < 0:
            freeze_dur_us = 0
            
        action_dur_us = target_dur_us - freeze_dur_us
        
        tr_target = draft.trange(current_timeline_time_us, target_dur_us)
        
        # A. 视频分段
        if freeze_dur_us > 0 and src_dur_us > 20000:
            # 拆分为 动作段 和 肖像图占位段/原定格段
            # 动作段
            speed_action = src_dur_us / action_dur_us
            tr_target_action = draft.trange(current_timeline_time_us, action_dur_us)
            tr_source_action = draft.trange(start_us, src_dur_us)
            
            video_seg_action = draft.VideoSegment(
                video_mat,  # 传入实例化的 VideoMaterial，保证 ID 链路完整，避免重复加载
                tr_target_action,
                source_timerange=tr_source_action,
                speed=speed_action
            )
            
            # 动态添加分段转场
            if idx > 0 and config:
                trans_cfg = config.get("jianying", {}).get("transition", {})
                if trans_cfg.get("enabled", True) or seg.get("transition"):
                    trans_name = seg.get("transition") or trans_cfg.get("type", "叠化")
                    trans_dur = trans_cfg.get("duration", 0.5)
                    try:
                        db_path = config.get("jianying", {}).get("sqlite_db_path")
                        trans_type = resolve_transition(trans_name, db_path)
                        if trans_type:
                            video_seg_action.add_transition(trans_type, duration=f"{trans_dur}s")
                            print(f"  [Jianying Draft] 已为分段 [{idx+1}] 添加转场: {trans_name} ({trans_dur}s)")
                    except Exception as e_trans:
                        print(f"  [Jianying Draft] [警告] 添加转场 '{trans_name}' 失败: {e_trans}")
                        
            apply_layout_style_to_segment(video_seg_action, aspect_ratio, layout_style)
            script.add_segment(video_seg_action, "VideoTrack")
            
            # 肖像占位段/定格段
            tr_target_freeze = draft.trange(current_timeline_time_us + action_dur_us, freeze_dur_us)
            if avatar_mat is not None and seg.get("mode", "freeze") == "avatar":
                video_seg_freeze = draft.VideoSegment(
                    avatar_mat,
                    tr_target_freeze,
                    source_timerange=draft.trange(0, freeze_dur_us),
                    speed=1.0
                )
                apply_layout_style_to_segment(video_seg_freeze, aspect_ratio, layout_style)
                script.add_segment(video_seg_freeze, "VideoTrack")
            else:
                offset_us = min(40000, src_dur_us // 2)
                speed_freeze = offset_us / freeze_dur_us
                tr_source_freeze = draft.trange(end_us - offset_us, offset_us)
                video_seg_freeze = draft.VideoSegment(
                    video_mat,
                    tr_target_freeze,
                    source_timerange=tr_source_freeze,
                    speed=speed_freeze
                )
                apply_layout_style_to_segment(video_seg_freeze, aspect_ratio, layout_style)
                script.add_segment(video_seg_freeze, "VideoTrack")
        else:
            # 正常拉伸
            speed = src_dur_us / target_dur_us
            tr_source = draft.trange(start_us, src_dur_us)
            
            video_seg = draft.VideoSegment(
                video_mat,  # 传入实例化的 VideoMaterial，保证 ID 链路完整，避免重复加载
                tr_target,
                source_timerange=tr_source,
                speed=speed
            )
            
            # 动态添加分段转场
            if idx > 0 and config:
                trans_cfg = config.get("jianying", {}).get("transition", {})
                if trans_cfg.get("enabled", True) or seg.get("transition"):
                    trans_name = seg.get("transition") or trans_cfg.get("type", "叠化")
                    trans_dur = trans_cfg.get("duration", 0.5)
                    try:
                        db_path = config.get("jianying", {}).get("sqlite_db_path")
                        trans_type = resolve_transition(trans_name, db_path)
                        if trans_type:
                            video_seg.add_transition(trans_type, duration=f"{trans_dur}s")
                            print(f"  [Jianying Draft] 已为分段 [{idx+1}] 添加转场: {trans_name} ({trans_dur}s)")
                    except Exception as e_trans:
                        print(f"  [Jianying Draft] [警告] 添加转场 '{trans_name}' 失败: {e_trans}")
                        
            apply_layout_style_to_segment(video_seg, aspect_ratio, layout_style)
            script.add_segment(video_seg, "VideoTrack")
            
        # A.1 动态添加分段画面特效
        if config and seg.get("effect"):
            eff_name = seg["effect"]
            db_path = config.get("jianying", {}).get("sqlite_db_path")
            resolved_eff = resolve_scene_effect(eff_name, db_path)
            if resolved_eff:
                try:
                    effect_seg = draft.EffectSegment(resolved_eff, tr_target)
                    script.add_segment(effect_seg, "EffectTrack")
                    print(f"  [Jianying Draft] 已为分段 [{idx+1}] 添加画面特效: {eff_name}")
                except Exception as e_eff:
                    print(f"  [Jianying Draft] [警告] 添加特效 '{eff_name}' 失败: {e_eff}")
        
        # B. 声音配音分段
        audio_seg = draft.AudioSegment(
            audio_mat,
            tr_target
        )
        script.add_segment(audio_seg, "VoiceoverTrack")
        
        current_timeline_time_us += target_dur_us

    # 6.5. 导入进度条轨道 (整段视频叠加，对齐至总时长)
    if green_pb_mat is not None and current_timeline_time_us > 0:
        try:
            actual_dur_us = green_pb_mat.duration
            if actual_dur_us > 0:
                speed = actual_dur_us / current_timeline_time_us
                pb_tr = draft.trange(0, current_timeline_time_us)
                src_tr = draft.trange(0, actual_dur_us)
                pb_seg = draft.VideoSegment(
                    green_pb_mat,
                    pb_tr,
                    source_timerange=src_tr,
                    speed=speed
                )
                
                # 如果是黑底模式，自动为该视频段设置“滤色”混合模式实现免抠像透明
                pb_config = config.get("progress_bar", {}) if config else {}
                overlay_bg = pb_config.get("overlay_bg", "green")
                if overlay_bg == "black":
                    from pyJianYingDraft.metadata.mix_mode_meta import MixModeType
                    pb_seg.set_mix_mode(MixModeType.滤色)
                    print("[Jianying Draft] 已自动为进度条素材设置 [滤色] 混合模式。")
                
                script.add_segment(pb_seg, "ProgressBarTrack")
                print("[Jianying Draft] 成功将进度条视频添加到上层轨道。")
            else:
                print("[Jianying Draft] [警告] 进度条视频实际物理时长为 0，跳过添加。")
        except Exception as e_pb_add:
            print(f"[Jianying Draft] [警告] 添加进度条段失败: {e_pb_add}")
        
    # C. 写入字幕轨道 (转换为微秒进行平差，并设置其居中及底部位置)
    if os.path.exists(srt_path):
        subtitles = parse_srt(srt_path)
        last_sub_end_us = 0
        
        # 从配置中读取字幕的个性化样式设置，若无则使用合理的默认值
        sub_cfg = {}
        if config:
            sub_cfg = config.get("jianying", {}).get("subtitle", {})
            
        sub_size = float(sub_cfg.get("size", 6.0))
        sub_align = int(sub_cfg.get("align", 1))
        sub_ty = float(sub_cfg.get("transform_y", -0.8))
        border_w = float(sub_cfg.get("border_width", 30.0))
        border_c = tuple(float(c) for c in sub_cfg.get("border_color", [0.0, 0.0, 0.0]))
        if len(border_c) != 3:
            border_c = (0.0, 0.0, 0.0)
            
        style = draft.TextStyle(size=sub_size, align=sub_align)
        clip_settings = draft.ClipSettings(transform_y=sub_ty)
        border = draft.TextBorder(color=border_c, alpha=1.0, width=border_w)
        
        for idx, sub in enumerate(subtitles):
            sub_start_us = int(sub["start"] * 1000000)
            sub_end_us = int(sub["end"] * 1000000)
            sub_text = sub["text"]
            
            # 强制防止时间戳重合导致 SegmentOverlap 异常
            if sub_start_us < last_sub_end_us:
                sub_start_us = last_sub_end_us + 20000  # 间隔 20ms
            if sub_end_us <= sub_start_us:
                sub_end_us = sub_start_us + 500000  # 默认 500ms
                
            sub_dur_us = sub_end_us - sub_start_us
            sub_tr = draft.trange(sub_start_us, sub_dur_us)
            
            try:
                text_seg = draft.TextSegment(
                    sub_text,
                    sub_tr,
                    style=style,
                    clip_settings=clip_settings,
                    border=border
                )
                script.add_segment(text_seg, "SubtitleTrack")
                last_sub_end_us = sub_end_us
            except Exception as e:
                print(f"[Jianying Draft] [警告] 写入字幕 '{sub_text}' 失败: {e}")
            
    # D. 导入背景音乐 BGM
    if copied_bgm_path and os.path.exists(copied_bgm_path):
        bgm_abs_path = os.path.abspath(copied_bgm_path)
        try:
            bgm_mat = draft.AudioMaterial(bgm_abs_path)
            bgm_dur_us = bgm_mat.duration
            if bgm_dur_us > 0:
                bgm_tr = draft.trange(0, min(current_timeline_time_us, bgm_dur_us))
                bgm_seg = draft.AudioSegment(bgm_mat, bgm_tr, volume=bgm_volume)
                
                # 动态读取并添加背景音乐片尾淡出
                bgm_fade_out = 2.0
                if config:
                    bgm_fade_out = float(config.get("jianying", {}).get("audio_fade", {}).get("bgm_fade_out", 2.0))
                if bgm_fade_out > 0:
                    bgm_seg.add_fade(0, f"{bgm_fade_out}s")
                    print(f"  [Jianying Draft] 已为背景音乐添加片尾淡出: {bgm_fade_out}s")
                    
                script.add_segment(bgm_seg, "BGMTrack")
                print("[Jianying Draft] 背景音乐添加完成。")
            else:
                print("[Jianying Draft] [警告] 背景音乐时长无效，跳过添加。")
        except Exception as e_bgm:
            print(f"[Jianying Draft] [警告] 添加背景音乐时出错: {e_bgm}")
        
    # 7. 保存草稿
    script.save()
    
    # 7.5. 更新 draft_meta_info.json 中的草稿名称与路径 (以便后续路径映射处理)
    meta_path = os.path.join(project_dir, "draft_meta_info.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta_data = json.load(f)
            
            meta_data["draft_name"] = project_name
            meta_data["draft_fold_path"] = os.path.abspath(project_dir).replace("\\", "/")
            meta_data["draft_root_path"] = os.path.abspath(drafts_root).replace("\\", "/")
            
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(meta_data, f, ensure_ascii=False, indent=4)
            print(f"[Jianying Draft] 已成功更新 draft_meta_info.json 中的路径: {meta_data['draft_fold_path']}")
        except Exception as e_meta:
            print(f"[Jianying Draft] [警告] 更新 draft_meta_info.json 失败: {e_meta}")
    
    # 8. 执行跨设备绝对路径映射替换
    replace_paths_in_draft(project_dir, config)
            
    print("="*60)
    print("[Jianying Draft] 成功生成剪映专业版工程草稿！")
    print(f"[Jianying Draft] 草稿路径: {project_dir}")
    if auto_imported:
        print("[Jianying Draft] 提示: 该草稿已自动导入您的剪映草稿列表中，您可以直接启动“剪映专业版”双击打开编辑！")
    else:
        print(f"[Jianying Draft] 提示: 本机未检测到剪映PC草稿文件夹。您可以手动将该文件夹拷贝到您剪映草稿目录下使用：")
        print(f"   路径参考: %LOCALAPPDATA%\\JianyingPro\\User Data\\Projects\\com.lveditor.draft\\")
    print("="*60)
    return project_dir
