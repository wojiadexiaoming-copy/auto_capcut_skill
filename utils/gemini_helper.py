import os
import sys
import time
import json
import google.generativeai as genai
import google.generativeai.client as client_mod
import googleapiclient.http
import googleapiclient.discovery
import httplib2

# 兼容性补丁：由于 Google AI Studio 新生成的 API Key 格式为 AQ. 开头，
# 传统的 Google Discovery 服务会因为 URL 中带有该 Key 而报错 (API_KEY_INVALID)。
# 这里通过 monkey patch 允许在没有 Key 的情况下获取公开的 API 描述文档，从而正常进行文件上传。
def _patched_setup_discovery_api(self, metadata=()):
    api_key = self._client_options.api_key
    if api_key is None:
        raise ValueError(
            "Invalid operation: Uploading to the File API requires an API key. Please provide a valid API key."
        )

    # 在请求 API 描述文档时不传递 API key (该文档为公开内容)
    uri = f"{client_mod.GENAI_API_DISCOVERY_URL}?version=v1beta"
    request = googleapiclient.http.HttpRequest(
        http=httplib2.Http(),
        postproc=lambda resp, content: (resp, content),
        uri=uri,
        headers=dict(metadata),
    )
    response, content = request.execute()
    request.http.close()

    if response.status != 200:
        raise RuntimeError(f"Failed to fetch discovery doc: {response.status} - {content.decode('utf-8')}")

    discovery_doc = content.decode("utf-8")
    self._local.discovery_api = googleapiclient.discovery.build_from_document(
        discovery_doc, developerKey=api_key
    )

# 应用补丁
client_mod.FileServiceClient._setup_discovery_api = _patched_setup_discovery_api

# Custom wrapper session and classes to support OpenAI compatible aggregate APIs
class MockMessagePart:
    def __init__(self, text):
        self.text = text

class MockMessage:
    def __init__(self, role, text):
        self.role = role
        self.parts = [MockMessagePart(text)]

class OpenAIChatSession:
    def __init__(self, config=None, history=None):
        self.config = config or {}
        self.history = history or [] # list of MockMessage objects

    def send_message(self, content, generation_config=None):
        self.history.append(MockMessage("user", content))
        
        import openai
        gemini_cfg = self.config.get("gemini", {})
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or gemini_cfg.get("api_key", "").strip()
        api_base = gemini_cfg.get("api_base", "").strip()
        model_name = gemini_cfg.get("model", "gemini-flash-lite-latest")
        
        messages = []
        for msg in self.history:
            role = "user" if msg.role == "user" else "assistant"
            text = msg.parts[0].text
            messages.append({"role": role, "content": text})
            
        client = openai.OpenAI(api_key=api_key, base_url=api_base)
        
        response_format = None
        if generation_config and generation_config.get("response_mime_type") == "application/json":
            response_format = {"type": "json_object"}
            
        response = client.chat.completions.create(
            model=model_name,
            messages=messages,
            response_format=response_format
        )
        
        assistant_text = response.choices[0].message.content
        self.history.append(MockMessage("model", assistant_text))
        
        class MockResponse:
            def __init__(self, text):
                self.text = text
        return MockResponse(assistant_text)

def configure_genai(config):
    import google.generativeai as genai
    import os
    gemini_cfg = config.get("gemini", {}) if config else {}
    api_key = os.environ.get("GEMINI_API_KEY", "").strip() or gemini_cfg.get("api_key", "").strip()
    api_base = gemini_cfg.get("api_base", "").strip()
    api_type = gemini_cfg.get("api_type", "gemini")
    
    if api_type == "gemini_proxy" and api_base:
        host = api_base
        if "://" in host:
            host = host.split("://")[1]
        host = host.split("/")[0] # keep only host name
        genai.configure(api_key=api_key, client_options={"api_endpoint": host})
        print(f"[Gemini Helper] 已通过代理端点 {host} 初始化 Gemini SDK。")
    else:
        genai.configure(api_key=api_key)
        print("[Gemini Helper] 已通过官方端点初始化 Gemini SDK。")

def extract_video_frames_base64(video_path, target_size=(768, 432), max_frames=100):
    import cv2
    import numpy as np
    import base64
    
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"[Video Extractor] [错误] 无法打开视频: {video_path}")
        return []
        
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total_frames / fps if fps > 0 else 0.0
    
    # 限制视频最长为 5 分钟 (300秒)
    if duration > 300:
        print(f"[Video Extractor] [警告] 视频时长 ({duration:.1f}s) 超过 5 分钟限制！为防止数据传输失败，将强制只截取前 5 分钟画面。")
        duration = 300
        total_frames = int(duration * fps)
        
    # 1. 快速读取视频做像素差分运动分析
    prev_gray = None
    frame_diffs = []
    
    # 为了提升分析速度，每隔几帧采样（如每 0.5 秒采样一次）
    sample_rate = max(1, int(fps * 0.5))
    
    for idx in range(0, total_frames, sample_rate):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ret, frame = cap.read()
        if not ret or frame is None:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = cv2.absdiff(prev_gray, gray)
            mean_diff = np.mean(diff)
            frame_diffs.append((idx, mean_diff))
        prev_gray = gray
        
    # 2. 对每一秒标记为 MOTION 或 STATIC
    seconds = int(np.ceil(duration))
    sec_states = []
    threshold = 0.1
    for s in range(seconds):
        start_frame = int(s * fps)
        end_frame = int((s + 1) * fps)
        diffs_in_sec = [d[1] for d in frame_diffs if start_frame <= d[0] < end_frame]
        avg_diff = np.mean(diffs_in_sec) if diffs_in_sec else 0.0
        state = "MOTION" if avg_diff > threshold else "STATIC"
        sec_states.append(state)
        
    # 3. 划分区间
    intervals = []
    if sec_states:
        current_state = sec_states[0]
        start_sec = 0
        for s in range(1, len(sec_states)):
            if sec_states[s] != current_state:
                intervals.append({
                    "start": start_sec,
                    "end": s,
                    "state": current_state
                })
                start_sec = s
                current_state = sec_states[s]
        intervals.append({
            "start": start_sec,
            "end": len(sec_states),
            "state": current_state
        })
        
    # 4. 从每个区间中提取关键帧
    frame_timestamps = [] # float seconds
    
    for interval in intervals:
        start = interval["start"]
        end = interval["end"]
        length = end - start
        
        # 对于每个区间，默认提取正中间的 1 张图
        mid = start + length / 2.0
        frame_timestamps.append(mid)
        
        # 长区间微调：如果区间过长（例如超过 5 秒），每隔 3 秒多提 1 张
        if length > 5:
            current = start + 3.0
            while current < end - 1.0:
                frame_timestamps.append(current)
                current += 3.0
                
    # 去重并排序时间戳
    frame_timestamps = sorted(list(set(frame_timestamps)))
    
    # 强制做上限截断（最多 max_frames 张）
    if len(frame_timestamps) > max_frames:
        print(f"[Video Extractor] 关键帧提取数量 ({len(frame_timestamps)}) 超过最大限制 ({max_frames})，进行均匀截断...")
        indices = [int(i * (len(frame_timestamps) - 1) / (max_frames - 1)) for i in range(max_frames)]
        frame_timestamps = [frame_timestamps[idx] for idx in indices]
        
    # 5. 读取对应时间戳的帧并转为 Base64
    frames_b64 = []
    for ts in frame_timestamps:
        frame_idx = int(ts * fps)
        if frame_idx >= total_frames:
            frame_idx = total_frames - 1
            
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if not ret or frame is None:
            continue
            
        h, w = frame.shape[:2]
        scale = min(target_size[0] / w, target_size[1] / h)
        nw = int(w * scale)
        nh = int(h * scale)
        frame_resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
        
        success, encoded_img = cv2.imencode('.jpg', frame_resized, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if success:
            b64_str = base64.b64encode(encoded_img).decode('utf-8')
            frames_b64.append(b64_str)
            
    cap.release()
    print(f"[Video Extractor] 内容自适应抽帧完成：从 {len(intervals)} 个动作区间中共提取了 {len(frames_b64)} 张高保真连贯关键帧图片。")
    return frames_b64


def send_message_with_retry(chat, content, generation_config=None, max_retries=6, initial_delay=10):
    import time
    delay = initial_delay
    for attempt in range(max_retries):
        try:
            if generation_config:
                return chat.send_message(content, generation_config=generation_config)
            else:
                return chat.send_message(content)
        except Exception as e:
            is_rate_limit = "429" in str(e) or "resourceexhausted" in str(e).lower() or "quota" in str(e).lower()
            if is_rate_limit and attempt < max_retries - 1:
                print(f"   [Gemini Helper] 触发 API 限流 (429/ResourceExhausted)，将在 {delay} 秒后重试 (尝试 {attempt+1}/{max_retries})...")
                time.sleep(delay)
                delay *= 2  # 指数退避
            else:
                raise e


def detect_motion_intervals(video_path, threshold=0.1):
    import cv2
    import numpy as np
    
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return "无法打开视频进行活动分析", 0.0
        
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total_frames / fps if fps > 0 else 0.0
    
    prev_gray = None
    frame_diffs = []
    
    for idx in range(total_frames):
        ret, frame = cap.read()
        if not ret:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = cv2.absdiff(prev_gray, gray)
            mean_diff = np.mean(diff)
            frame_diffs.append((idx, mean_diff))
        prev_gray = gray
        
    cap.release()
    
    seconds = int(np.ceil(duration))
    sec_states = []
    for s in range(seconds):
        start_frame = int(s * fps)
        end_frame = int((s + 1) * fps)
        diffs_in_sec = [d[1] for d in frame_diffs if start_frame <= d[0] < end_frame]
        avg_diff = np.mean(diffs_in_sec) if diffs_in_sec else 0.0
        state = "MOTION" if avg_diff > threshold else "STATIC"
        sec_states.append(state)
        
    intervals = []
    if not sec_states:
        return "视频没有内容", duration
        
    current_state = sec_states[0]
    start_sec = 0
    
    def format_time(sec):
        m = sec // 60
        s = sec % 60
        return f"{m}:{s:02d}"
        
    for s in range(1, len(sec_states)):
        if sec_states[s] != current_state:
            intervals.append({
                "start": start_sec,
                "end": s,
                "state": current_state
            })
            start_sec = s
            current_state = sec_states[s]
            
    intervals.append({
        "start": start_sec,
        "end": len(sec_states),
        "state": current_state
    })
    
    result = []
    for interval in intervals:
        start_str = format_time(interval["start"])
        end_str = format_time(interval["end"])
        state_str = "画面有操作/运动" if interval["state"] == "MOTION" else "画面静止/悬停"
        result.append(f"- {start_str} - {end_str}: {state_str}")
        
    return "\n".join(result), duration


def generate_script_from_video(video_path, config, output_script_path="script.txt"):
    """
    双阶段 AI 导演 (Double-Pass AI Director) 闭环流程：
    1. 上传视频给 Gemini, 让其 grease视频核心操作动作，并写出通俗易懂的台词草稿；
    2. 本地调用 TTS 接口生成配音，测量得到每一句台词的精确朗读时长；
    3. 将配音时长反馈给同一会话的 Gemini，Gemini 作为导演微调并重构视频的时间轴区间，确保画面动作与声音完全对齐；
    4. 写入本地 script.txt，供后续工程渲染。
    """
    # 局部导入，防止循环依赖
    from utils.tts_helper import generate_tts
    from utils.video_helper import get_audio_duration

    # 0. 运行本地计算机视觉检测，分析视频物理时长与活动时间轴
    print("\n[Gemini Director] 正在进行本地计算机视觉预分析，检测画面运动与静止时间轴...")
    try:
        intervals_str, video_duration = detect_motion_intervals(video_path)
        print(f"[Gemini Director] 本地分析完成。视频物理时长: {video_duration:.2f}秒")
        print("[Gemini Director] 画面活动时间轴:\n" + intervals_str)
    except Exception as e_cv:
        print(f"[Gemini Director] [警告] 本地 CV 分析失败: {e_cv}，将直接进行云端分析。")
        intervals_str = "（本地检测失败，请直接通过你的多模态能力自行识别时间轴）"
        video_duration = 0.0

    # 1. 优先获取环境变量，其次获取 YAML 配置
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        gemini_config = config.get("gemini", {})
        api_key = gemini_config.get("api_key", "").strip()
        
    if not api_key:
        print("[Gemini Director] [错误] 未检测到 GEMINI_API_KEY 环境变量，也未在 config.yaml 中配置 API Key！")
        return False
        
    # 初始化 Gemini
    configure_genai(config)
    
    gemini_cfg = config.get("gemini", {})
    api_type = gemini_cfg.get("api_type", "gemini")
    api_base = gemini_cfg.get("api_base", "").strip()
    model_name = gemini_cfg.get("model", "gemini-flash-lite-latest")
    
    if api_type == "openai_proxy":
        print(f"\n[Gemini Director] 检测为 OpenAI 兼容中转通道，正在对视频 '{video_path}' 进行本地分帧截取与压缩...")
        frames_b64 = extract_video_frames_base64(video_path)
        if not frames_b64:
            print("[Gemini Director] [错误] 本地视频分帧提取失败！")
            return False, None, None, None
            
        chat = OpenAIChatSession(config=config)
        
        # 3.1 Classifier Step
        print("[Gemini Director] 正在通过前置 Classifier Agent 分析视频类型...")
        classify_prompt = """
        请仔细分析这个视频的内容和画面特征。识别它最符合以下哪一种视频类型，并只返回对应的英文标签：
        - "TUTORIAL": 实操教程类视频。特征是包含大量的电脑软件操作界面、网页交互、打字输入、鼠标点击等实操过程。
        - "TALKING_HEAD": 真人口播/Vlog类视频。特征是包含人物出镜说话、快速场景切换或个人叙事。
        - "PRESENTATION": 幻灯片展示类视频。特征是包含较长时间静止的PPT演示、学术报告或文稿讲解。

        请严格以 JSON 格式返回，只包含 `video_type` 字段，不要有任何 Markdown 或其他说明：
        {
          "video_type": "TUTORIAL"
        }
        """
        
        content_classify = [{"type": "text", "text": classify_prompt}]
        for b64 in frames_b64:
            content_classify.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
            
        import openai
        client = openai.OpenAI(api_key=api_key, base_url=api_base)
        try:
            resp_class = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": content_classify}],
                response_format={"type": "json_object"}
            )
            classify_text = resp_class.choices[0].message.content
            classify_obj = json.loads(classify_text.strip())
            video_type = classify_obj.get("video_type", "TUTORIAL").upper()
        except Exception as e_class:
            print(f"[Gemini Director] [警告] 视频分类识别失败: {e_class}，默认使用 TUTORIAL 策略。")
            video_type = "TUTORIAL"
            
        print(f"[Gemini Director] AI 识别该视频属于: {video_type}")
        
        special_rules = ""
        if video_type == "TUTORIAL":
            special_rules = """
            【实操教程专属剪辑准则（最高优先级执行）】：
            - 鼠标点击、下拉菜单弹出、打字输入等“交互发生的关键帧”，视频分段必须完整保留 100% 速度，严禁在此类操作中快速跳过，确保新手用户能看清每一步点击位置和输入细节。
            - 遇到网页正在加载或转圈时，设置为 freeze（定格）或 3x 快速播放，绝对不准直接裁剪删除，让观众对操作的响应时间有清晰的心理预期。
            - 台词文案多使用“第一步、第二步、双击这里、输入网址”等强引导和教学性词汇，口语必须清晰明了，并在每个大动作完成后推荐多预留 1.5 - 3.0 秒的画面定格（requires_freeze=true）以供用户跟做。
            """
        elif video_type == "TALKING_HEAD":
            special_rules = """
            【真人口播/Vlog专属剪辑准则（最高优先级执行）】：
            - 追求极高信息密度与剪辑节奏。当检测到说话有超过 0.2 秒的语气停顿或无声区，在分段时予以裁剪压缩（Jump Cut）。
            - 画面模式 mode 优先使用 "avatar"。根据说话段落的主次，在相邻的分段间可以微调画面裁剪比例以制造虚假的“多机位/推拉镜头”效果。
            - 视频节奏要紧凑、流畅，配音文字作为绝对的剪辑核心。
            """
        elif video_type == "PRESENTATION":
            special_rules = """
            【幻灯片展示专属剪辑准则（最高优先级执行）】：
            - 画面静止率高，所以只要 PPT 内容不发生切换，画面请使用定格（requires_freeze=true，mode="freeze"）与配音精准对齐，防止频繁剪辑和跳动对观众视线造成干扰。
            - 章节标题 (visual_event_title) 必须对应 PPT 的章节或标题名称。
            - 在 PPT 切换页面的帧附近设置分段边界，并可在相邻分段设置转场。
            """
            
        # Build Stage 1 prompts
        video_mode = config.get("video", {}).get("mode", "long")
        if video_mode == "short":
            prompt_pass1 = f"""
            【短视频极速剪辑任务（核心目标：20秒以内吸睛短视频，适用于抖音/竖屏）】
            请分析上述视频，提取出能够引起用户极大兴趣的关键亮点与最终结果。
            
            【特别指示 - 极速短视频剪辑规则（最高优先级执行）】：
            1. 不要详细介绍任何步骤或具体的配置实现过程（即剔除点击、输入、等待等过程细节）。
            2. 剧本结构必须为：[前3秒：Hook吸睛引导说出痛点/目标] -> [中间10-12秒：直接展示最终成功的成品/结果高光画面] -> [后3秒：引导说明与结尾]。
            3. 所有片段的台词时长（实际朗读时长）加起来**绝对不能超过 15 秒**（台词总字数限制在 60-70 个字以内）。
            4. 只能将视频分成最多 2-3 个分段：
               - 第一段：开头，用于说 Hook（展示开始画面，通常使用 mode="avatar" 或 "freeze"）。
               - 第二段：结尾，用于说 Result（直接切片展示原视频最后成功的那几秒高光画面，使用 mode="freeze" 或 "typewriter"）。
               - 第三段（可选）：简短过渡或效果展示。
            5. 不要输出任何没有动作的过程分段。
            
            【视频物理属性与活动时间轴参考】
            - 视频总时长: {video_duration:.2f} 秒
            - 画面活动时间轴:
            {intervals_str}
            
            请严格以 JSON 数组格式返回结果，禁止输出任何其他 Markdown 标签或多余话语。JSON 数组每一项必须包含以下字段：
            - visual_event_title: 章节简短标题 (3-6个汉字)
            - visual_event_description: 画面动作说明
            - start_time: 开始时间
            - end_time: 结束时间
            - action_duration_seconds: 动作持续秒数
            - script_draft: 解说词草稿
            - requires_freeze: 是否需要在动作结束后定格画面以留出讲解时间 (boolean)
            - mode: 展示模式 ("avatar"、"freeze" 或 "typewriter")
            
            示例输出格式：
            [
              {{
                "visual_event_title": "吸睛痛点",
                "visual_event_description": "展示痛点或操作意图",
                "start_time": "0:00",
                "end_time": "0:03",
                "action_duration_seconds": 3,
                "script_draft": "你还在为手工剪视频发愁吗？今天我教你一秒自动出片！",
                "requires_freeze": false,
                "mode": "avatar"
              }},
              {{
                "visual_event_title": "效果展示",
                "visual_event_description": "直接跳转展示最终生成的精彩短片画面",
                "start_time": "0:15",
                "end_time": "0:25",
                "action_duration_seconds": 10,
                "script_draft": "看，这就是一键自动剪好的效果，精美的模糊背景和字幕全部自动对齐！赶快试试吧！",
                "requires_freeze": false,
                "mode": "freeze"
              }}
            ]
            """
        else:
            prompt_pass1 = f"""
            请根据上面上传的视频，识别其中每一个核心操作步骤。
            
            {special_rules}
            
            【视频物理属性与活动时间轴参考（由本地计算机视觉算法检测提供）】
            - 视频总时长: {video_duration:.2f} 秒
            - 画面活动时间轴:
            {intervals_str}
            
            请结合上述物理活动时间轴以及你对视频的语义理解，将视频划分为几个逻辑上独立的连续分段。
            在划分时，请生成：
            1. 一个简短的章节标题 (visual_event_title)，必须极其简短精炼 (3-6个汉字，如“福利介绍”、“表单填写”、“资格说明”)，用于在底部的章节进度条上展示。
            2. 一个画面动作详细说明 (visual_event_description)，说明这一段画面里用户具体在操作什么（如“展示项目优势”、“开始输入名字”、“点击提交按钮”）。
            3. 该片段在视频中精确的起止时间戳 (start_time 和 end_time，格式为 "分:秒" 或 "分分:秒秒")。时间戳必须极其精准，不要包含下一项操作。
               - 重要提示：请尽量将分段边界（start_time 和 end_time）贴合上述物理活动时间轴中的“画面有操作/运动”与“画面静止/悬停”区间边界，不要跨越完全不相关的运动区。
            4. 计算该动作在视频中的实际时长 (action_duration_seconds)。
            5. 针对该片段写一段通俗易懂、口语化的解说配音台词草稿 (script_draft)。
               - 重要限制：台词字数必须与动作的实际时长匹配！普通人说话速度大约为每秒 4.5 个汉字。
               - 例如，若动作时长为 5 秒，则台词应在 20 到 25 字之间。
               - 如果有重要信息需要多花时间讲解（台词字数超出），请让台词字数保持合适，并说明在动作结束后需要“定格画面/停留查看”。
            6. 定格展示模式 (mode)，包含以下三种选项之一：
               - "avatar" (头像占位模式)：适用于纯口播引入、总结或口头描述段。
               - "typewriter" (打字机模式)：适用于纯理论概念、开发背景讲解等需要像打字机一样逐字显示文字以突出重点的非实操画面段。
               - "freeze" (网页定格模式)：适用于演示网页实操、表单输入、菜单详情等需要观众阅读屏幕细节的实操场景。
               - 避频原则：严禁在相邻分段频繁跳切人像与网页，人像通常仅在视频首尾使用。
               - 原视频静止原则：若该片段在录屏中本身就是静止的，使用 freeze。

            请严格以 JSON 数组格式返回结果，禁止输出任何其他 Markdown 标签或多余话语。JSON 数组每一项必须包含以下字段：
            - visual_event_title: 章节简短标题 (3-6个汉字)
            - visual_event_description: 画面动作说明
            - start_time: 开始时间
            - end_time: 结束时间
            - action_duration_seconds: 动作持续秒数
            - script_draft: 解说词草稿
            - requires_freeze: 是否需要在动作结束后定格画面以留出讲解时间 (boolean)
            - mode: 展示模式 ("avatar"、"freeze" 或 "typewriter")

            示例输出格式：
            [
              {{
                "visual_event_title": "福利介绍",
                "visual_event_description": "展示Codex项目首页及ChatGPT免费福利",
                "start_time": "0:00",
                "end_time": "0:08",
                "action_duration_seconds": 8,
                "script_draft": "大家看这里，如果你正在维护开源项目，OpenAI 给你准备了一个超级大礼包！",
                "requires_freeze": false,
                "mode": "freeze"
              }}
            ]
            """
            
        print("[Gemini Director] 开始第一阶段分析（写台词草稿）...")
        content_pass1 = [{"type": "text", "text": prompt_pass1}]
        for b64 in frames_b64:
            content_pass1.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
            
        try:
            resp_pass1 = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": content_pass1}],
                response_format={"type": "json_object"}
            )
            response1_text = resp_pass1.choices[0].message.content
        except Exception as e_pass1:
            print(f"[Gemini Director] [错误] 第一阶段分析失败: {e_pass1}")
            return False, None, None, None
            
        chat.history.append(MockMessage("user", f"[System uploaded video '{os.path.basename(video_path)}' with classified type {video_type}]\n\n{prompt_pass1}"))
        chat.history.append(MockMessage("model", response1_text))
        
        draft_data = json.loads(response1_text.strip())
        print(f"[Gemini Director] 第一阶段完成！成功拆解为 {len(draft_data)} 个事件分段。")
        
        # 4. 在本地为每个分段生成临时音频，测量精确的朗读时长
        print("\n[Gemini Director] 正在并发生成临时配音以获取精确物理时长...")
        from concurrent.futures import ThreadPoolExecutor
        
        voice = config.get("voice", "zh-CN-YunxiNeural")
        rate = config.get("rate", "+0%")
        pitch = config.get("pitch", "+0Hz")
        vc_config = config.get("voice_cloning", {})
        
        durations_list = [None] * len(draft_data)
        
        def run_duration_test(idx, item):
            draft_text = item.get("script_draft", "").strip()
            temp_audio_file = f"temp_dur_audio_{idx}.mp3"
            temp_srt_file = f"temp_dur_sub_{idx}.srt"
            try:
                generate_tts(draft_text, voice, rate, pitch, temp_audio_file, temp_srt_file, vc_config=vc_config)
                actual_duration = get_audio_duration(temp_audio_file)
                durations_list[idx] = {
                    "visual_event_title": item.get("visual_event_title"),
                    "visual_event_description": item.get("visual_event_description"),
                    "script_draft": draft_text,
                    "actual_duration_seconds": round(actual_duration, 2)
                }
                print(f"   - 分段 {idx+1}: 台词长度 {len(draft_text)} 字 -> 实际朗读时长: {actual_duration:.2f} 秒")
            except Exception as e_dur:
                print(f"   - [错误] 分段 {idx+1} 生成临时配音失败: {e_dur}")
                durations_list[idx] = {
                    "visual_event_title": item.get("visual_event_title"),
                    "visual_event_description": item.get("visual_event_description"),
                    "script_draft": draft_text,
                    "actual_duration_seconds": 10.0
                }
            finally:
                for f in (temp_audio_file, temp_srt_file):
                    if os.path.exists(f):
                        try:
                            os.remove(f)
                        except Exception:
                            pass
                            
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [
                executor.submit(run_duration_test, idx, item)
                for idx, item in enumerate(draft_data)
            ]
            for fut in futures:
                fut.result()
                
        # 5. [Pass 2] feedback
        print("\n[Gemini Director] [Pass 2] 正在反馈配音时长，请求 OpenAI 接口计算最佳定格时间并推荐项目名...")
        prompt_pass2 = f"""
        我们已经为上述各个片段的台词生成了实际的音频，测量得到了精确的音频时长与每个片段的实际语速：
        {json.dumps(durations_list, ensure_ascii=False, indent=2)}

        作为金牌导演，你的任务是：
        1. 严谨地重新评估视频剪辑区间，并精确计算是否需要在每个片段的“动作结束后定格画面”来匹配音视频时长。
        你必须保证：
           - 确保当配音在朗读时，画面中展示的操作正是 `visual_event_description` 中描述的操作。
           - 如果实际配音时长 (actual_duration_seconds) 大于动作的时长：
             - 请将 `end_time` 固定在原动作的结束点。
             - 并计算需要的定格时长 `freeze_last_frame_seconds`，使得 `(end_time - start_time) + freeze_last_frame_seconds = actual_duration_seconds`。
           - 如果配音时长小于或等于原动作的时长，则不需要定格（即 `freeze_last_frame_seconds` 为 0），直接微调 `end_time` 使得画面时长等于音频时长。
           - 确定每个片段的最佳定格展示模式 `mode` (值为 "avatar"、"freeze" 或 "typewriter")。
           - 章节标题 `title`：从传入的 `visual_event_title` 中完全保留或微调为一个 3-6 汉字的精简章节名称。
           - 重要铁律：你必须在最终的 `narration` 字段中完全复制 `durations_list` 中该片段对应的 `script_draft` 配音文本，绝对不许修改、添加或删除任何文字。
        2. 拟定项目名称：根据视频的内容以及台词主题，起一个简短且描述性的项目名称 `project_name`。要求 3-12 个汉字，不含空格或任何特殊字符。
        3. 自媒体封面设计专家 (V3.0 三版本输出模式)：
           根据视频脚本和解说词的主题，设计出三套面向自媒体（如B站/抖音/小红书）的高转化率封面设计提示词（cover_prompts），分别包含 version_1, version_2, version_3 三个字段。
           每个版本内容必须以“版本一：”、“版本二：”、“版本三：”开头。
        
        你必须返回一个包含 `project_name`、`segments` 和 `cover_prompts` 的 JSON 对象。
        另外，你的返回JSON中必须同时包含 `cover_prompts` 和以上的 `social_media_prompts` 两个字典。
        """
        
        try:
            response2 = chat.send_message(prompt_pass2, generation_config={"response_mime_type": "application/json"})
            response2_text = response2.text
            res_obj = json.loads(response2_text.strip())
        except Exception as e_pass2:
            print(f"[Gemini Director] [错误] 第二阶段分析失败: {e_pass2}")
            return False, None, None, None
            
        project_name = res_obj.get("project_name", "自动剪辑项目").strip()
        final_data = res_obj.get("segments", [])
        cover_prompts = res_obj.get("cover_prompts", {})
        social_media_prompts = res_obj.get("social_media_prompts", {})
        
        project_name = re.sub(r'[\\/:*?"<>|]', '', project_name)
        project_name = project_name.replace(" ", "_")
        if not project_name:
            project_name = "自动剪辑项目"
            
        os.makedirs(os.path.dirname(output_script_path), exist_ok=True)
        with open(output_script_path, "w", encoding="utf-8") as f:
            f.write(f"# name: {project_name}\n\n")
            for item in final_data:
                start = item.get("start_time", "0:00")
                end = item.get("end_time", "0:00")
                freeze = float(item.get("freeze_last_frame_seconds", 0.0))
                mode = item.get("mode", "freeze").strip()
                title = item.get("title", "").strip()
                narration = item.get("narration", "").strip()
                
                if freeze > 0.0:
                    f.write(f"[{start} - {end}, freeze={freeze:.2f}, mode={mode}, title=\"{title}\"]\n")
                else:
                    f.write(f"[{start} - {end}, mode={mode}, title=\"{title}\"]\n")
                f.write(f"{narration}\n\n")
                
        print(f"[Gemini Director] 【双阶段音画闭环】大获成功！项目名: {project_name}，脚本已写入: {output_script_path}")
        save_chat_history(os.path.dirname(output_script_path), chat)
        return True, project_name, cover_prompts, social_media_prompts

    # 2. 上传视频文件至 Google API
    print(f"\n[Gemini Director] [Pass 1] 正在上传视频 '{video_path}' 进行多模态动作拆解...")
    try:
        import io
        import mimetypes
        
        class ProgressFileWrapper(io.IOBase):
            def __init__(self, filepath):
                self.file = open(filepath, 'rb')
                self.total_size = os.path.getsize(filepath)
                self.bytes_read = 0
                self.last_reported_pct = -1

            def read(self, size=-1):
                data = self.file.read(size)
                if data:
                    self.bytes_read += len(data)
                    pct = int((self.bytes_read / self.total_size) * 100)
                    report_pct = (pct // 10) * 10
                    if report_pct > self.last_reported_pct:
                        self.last_reported_pct = report_pct
                        print(f"[Gemini Director] 视频已上传 {report_pct}%...")
                        sys.stdout.flush()
                return data

            def seek(self, offset, whence=0):
                res = self.file.seek(offset, whence)
                if whence == 0:
                    self.bytes_read = offset
                elif whence == 1:
                    self.bytes_read += offset
                elif whence == 2:
                    self.bytes_read = self.total_size + offset
                return res

            def tell(self):
                return self.file.tell()

            def close(self):
                self.file.close()

            def readable(self):
                return True

            def seekable(self):
                return True

        mime_type, _ = mimetypes.guess_type(video_path)
        if not mime_type:
            mime_type = "video/mp4"

        wrapper = ProgressFileWrapper(video_path)
        try:
            video_file = genai.upload_file(path=wrapper, mime_type=mime_type)
        finally:
            wrapper.close()

        print(f"\n[Gemini Director] 视频已上传，等待 Google 服务器处理 (File ID: {video_file.name})...")
        
        # 轮询状态
        while video_file.state.name == "PROCESSING":
            time.sleep(4)
            video_file = genai.get_file(name=video_file.name)
            print(f"[Gemini Director] 服务器处理中，当前状态: {video_file.state.name}...")
            
        if video_file.state.name == "FAILED":
            print("[Gemini Director] [错误] 视频解析失败，Google 返回 FAILED。")
            return False
            
        print("[Gemini Director] 视频上传完成。开始第一阶段分析（写台词草稿）...")
        
        # 3. 开启 Gemini 聊天会话，保持上下文
        model_name = config.get("gemini", {}).get("model", "gemini-1.5-flash")
        model = genai.GenerativeModel(model_name=model_name)
        chat = model.start_chat()
        
        # 3.1 视频分类意图识别 Agent (方案一)
        print("[Gemini Director] 正在通过前置 Classifier Agent 分析视频类型以加载定制剪辑 Skill...")
        classify_prompt = """
        请仔细分析这个视频的内容和画面特征。识别它最符合以下哪一种视频类型，并只返回对应的英文标签：
        - "TUTORIAL": 实操教程类视频。特征是包含大量的电脑软件操作界面、网页交互、打字输入、鼠标点击等实操过程。
        - "TALKING_HEAD": 真人口播/Vlog类视频。特征是包含人物出镜说话、快速场景切换或个人叙事。
        - "PRESENTATION": 幻灯片展示类视频。特征是包含较长时间静止的PPT演示、学术报告或文稿讲解。

        请严格以 JSON 格式返回，只包含 `video_type` 字段，不要有任何 Markdown 或其他说明：
        {
          "video_type": "TUTORIAL"
        }
        """
        try:
            classify_resp = send_message_with_retry(
                chat,
                [video_file, classify_prompt],
                generation_config={"response_mime_type": "application/json"}
            )
            classify_obj = json.loads(classify_resp.text.strip())
            video_type = classify_obj.get("video_type", "TUTORIAL").upper()
        except Exception as e_class:
            print(f"[Gemini Director] [警告] 视频分类识别失败: {e_class}，默认使用 TUTORIAL 策略。")
            video_type = "TUTORIAL"
        
        print(f"[Gemini Director] AI 识别该视频属于: {video_type}")
        
        # 3.2 拼接定制化剪辑提示词 (方案二)
        special_rules = ""
        if video_type == "TUTORIAL":
            special_rules = """
            【实操教程专属剪辑准则（最高优先级执行）】：
            - 鼠标点击、下拉菜单弹出、打字输入等“交互发生的关键帧”，视频分段必须完整保留 100% 速度，严禁在此类操作中快速跳过，确保新手用户能看清每一步点击位置和输入细节。
            - 遇到网页正在加载或转圈时，设置为 freeze（定格）或 3x 快速播放，绝对不准直接裁剪删除，让观众对操作的响应时间有清晰的心理预期。
            - 台词文案多使用“第一步、第二步、双击这里、输入网址”等强引导和教学性词汇，口语必须清晰明了，并在每个大动作完成后推荐多预留 1.5 - 3.0 秒 of 画面定格（requires_freeze=true）以供用户跟做。
            """
        elif video_type == "TALKING_HEAD":
            special_rules = """
            【真人口播/Vlog专属剪辑准则（最高优先级执行）】：
            - 追求极高信息密度与剪辑节奏。当检测到说话有超过 0.2 秒的语气停顿或无声区，在分段时予以裁剪压缩（Jump Cut）。
            - 画面模式 mode 优先使用 "avatar"。根据说话段落的主次，在相邻的分段间可以微调画面裁剪比例以制造虚假的“多机位/推拉镜头”效果。
            - 视频节奏要紧凑、流畅，配音文字作为绝对的剪辑核心。
            """
        elif video_type == "PRESENTATION":
            special_rules = """
            【幻灯片展示专属剪辑准则（最高优先级执行）】：
            - 画面静止率高，所以只要 PPT 内容不发生切换，画面请使用定格（requires_freeze=true，mode="freeze"）与配音精准对齐，防止频繁剪辑和跳动对观众视线造成干扰。
            - 章节标题 (visual_event_title) 必须对应 PPT 的章节或标题名称。
            - 在 PPT 切换页面的帧附近设置分段边界，并可在相邻分段设置转场。
            """
            
        print("[Gemini Director] 开始第一阶段分析（写台词草稿）...")
        
        # 第一阶段 Prompt (语速与定格规划)
        video_mode = config.get("video", {}).get("mode", "long")
        if video_mode == "short":
            prompt_pass1 = f"""
            【短视频极速剪辑任务（核心目标：20秒以内吸睛短视频，适用于抖音/竖屏）】
            请分析上述视频，提取出能够引起用户极大兴趣的关键亮点与最终结果。
            
            【特别指示 - 极速短视频剪辑规则（最高优先级执行）】：
            1. 不要详细介绍任何步骤或具体的配置实现过程（即剔除点击、输入、等待等过程细节）。
            2. 剧本结构必须为：[前3秒：Hook吸睛引导说出痛点/目标] -> [中间10-12秒：直接展示最终成功的成品/结果高光画面] -> [后3秒：引导说明与结尾]。
            3. 所有片段的台词时长（实际朗读时长）加起来**绝对不能超过 15 秒**（台词总字数限制在 60-70 个字以内）。
            4. 只能将视频分成最多 2-3 个分段：
               - 第一段：开头，用于说 Hook（展示开始画面，通常使用 mode="avatar" 或 "freeze"）。
               - 第二段：结尾，用于说 Result（直接切片展示原视频最后成功的那几秒高光画面，使用 mode="freeze" 或 "typewriter"）。
               - 第三段（可选）：简短过渡或效果展示。
            5. 不要输出任何没有动作的过程分段。
            
            【视频物理属性与活动时间轴参考】
            - 视频总时长: {video_duration:.2f} 秒
            - 画面活动时间轴:
            {intervals_str}
            
            请严格以 JSON 数组格式返回结果，禁止输出任何其他 Markdown 标签或多余话语。JSON 数组每一项必须包含以下字段：
            - visual_event_title: 章节简短标题 (3-6个汉字)
            - visual_event_description: 画面动作说明
            - start_time: 开始时间
            - end_time: 结束时间
            - action_duration_seconds: 动作持续秒数
            - script_draft: 解说词草稿
            - requires_freeze: 是否需要在动作结束后定格画面以留出讲解时间 (boolean)
            - mode: 展示模式 ("avatar"、"freeze" 或 "typewriter")
            
            示例输出格式：
            [
              {{
                "visual_event_title": "吸睛痛点",
                "visual_event_description": "展示痛点或操作意图",
                "start_time": "0:00",
                "end_time": "0:03",
                "action_duration_seconds": 3,
                "script_draft": "你还在为手工剪视频发愁吗？今天我教你一秒自动出片！",
                "requires_freeze": false,
                "mode": "avatar"
              }},
              {{
                "visual_event_title": "效果展示",
                "visual_event_description": "直接跳转展示最终生成的精彩短片画面",
                "start_time": "0:15",
                "end_time": "0:25",
                "action_duration_seconds": 10,
                "script_draft": "看，这就是一键自动剪好的效果，精美的模糊背景和字幕全部自动对齐！赶快试试吧！",
                "requires_freeze": false,
                "mode": "freeze"
              }}
            ]
            """
        else:
            prompt_pass1 = f"""
            请根据上面上传的视频，识别其中每一个核心操作步骤。
            
            {special_rules}
            
            【视频物理属性与活动时间轴参考（由本地计算机视觉算法检测提供）】
            - 视频总时长: {video_duration:.2f} 秒
            - 画面活动时间轴:
            {intervals_str}
            
            请结合上述物理活动时间轴以及你对视频的语义理解，将视频划分为几个逻辑上独立的连续分段。
            在划分时，请生成：
            1. 一个简短的章节标题 (visual_event_title)，必须极其简短精炼 (3-6个汉字，如“福利介绍”、“表单填写”、“资格说明”)，用于在底部的章节进度条上展示。
            2. 一个画面动作详细说明 (visual_event_description)，说明这一段画面里用户具体在操作什么（如“展示项目优势”、“开始输入名字”、“点击提交按钮”）。
            3. 该片段在视频中精确的起止时间戳 (start_time 和 end_time，格式为 "分:秒" 或 "分分:秒秒")。时间戳必须极其精准，不要包含下一项操作。
               - 重要提示：请尽量将分段边界（start_time 和 end_time）贴合上述物理活动时间轴中的“画面有操作/运动”与“画面静止/悬停”区间边界，不要跨越完全不相关的运动区。
            4. 计算该动作在视频中的实际时长 (action_duration_seconds)。
            5. 针对该片段写一段通俗易懂、口语化的解说配音台词草稿 (script_draft)。
               - 重要限制：台词字数必须与动作的实际时长匹配！普通人说话速度大约为每秒 4.5 个汉字。
               - 例如，若动作时长为 5 秒，则台词应在 20 到 25 字之间。
               - 如果有重要信息需要多花时间讲解（台词字数超出），请让台词字数保持合适，并说明在动作结束后需要“定格画面/停留查看”。
            6. 定格展示模式 (mode)，包含以下三种选项之一：
               - "avatar" (头像占位模式)：适用于纯口播引入、总结或口头描述段。
               - "typewriter" (打字机模式)：适用于纯理论概念、开发背景讲解等需要像打字机一样逐字显示文字以突出重点的非实操画面段。
               - "freeze" (网页定格模式)：适用于演示网页实操、表单输入、菜单详情等需要观众阅读屏幕细节的实操场景。
               - 避频原则：严禁在相邻分段频繁跳切人像与网页，人像通常仅在视频首尾使用。
               - 原视频静止原则：若该片段在录屏中本身就是静止的，使用 freeze。

            请严格以 JSON 数组格式返回结果，禁止输出任何其他 Markdown 标签或多余话语。JSON 数组每一项必须包含以下字段：
            - visual_event_title: 章节简短标题 (3-6个汉字)
            - visual_event_description: 画面动作说明
            - start_time: 开始时间
            - end_time: 结束时间
            - action_duration_seconds: 动作持续秒数
            - script_draft: 解说词草稿
            - requires_freeze: 是否需要在动作结束后定格画面以留出讲解时间 (boolean)
            - mode: 展示模式 ("avatar"、"freeze" 或 "typewriter")

            示例输出格式：
            [
              {{
                "visual_event_title": "福利介绍",
                "visual_event_description": "展示Codex项目首页及ChatGPT免费福利",
                "start_time": "0:00",
                "end_time": "0:08",
                "action_duration_seconds": 8,
                "script_draft": "大家看这里，如果你正在维护开源项目，OpenAI 给你准备了一个超级大礼包！",
                "requires_freeze": false,
                "mode": "freeze"
              }}
            ]
            """
        
        response1 = send_message_with_retry(
            chat,
            prompt_pass1,
            generation_config={"response_mime_type": "application/json"}
        )
        
        # 解析第一阶段结果
        draft_data = json.loads(response1.text.strip())
        print(f"[Gemini Director] 第一阶段完成！成功拆解为 {len(draft_data)} 个事件分段。")
        
        # 4. 在本地为每个分段生成临时音频，测量精确的朗读时长
        print("\n[Gemini Director] 正在并发生成临时配音以获取精确物理时长...")
        from concurrent.futures import ThreadPoolExecutor
        
        voice = config.get("voice", "zh-CN-YunxiNeural")
        rate = config.get("rate", "+0%")
        pitch = config.get("pitch", "+0Hz")
        vc_config = config.get("voice_cloning", {})
        
        durations_list = [None] * len(draft_data)
        
        def run_duration_test(idx, item):
            draft_text = item.get("script_draft", "").strip()
            temp_audio_file = f"temp_dur_audio_{idx}.mp3"
            temp_srt_file = f"temp_dur_sub_{idx}.srt"
            try:
                generate_tts(draft_text, voice, rate, pitch, temp_audio_file, temp_srt_file, vc_config=vc_config)
                actual_duration = get_audio_duration(temp_audio_file)
                durations_list[idx] = {
                    "visual_event_title": item.get("visual_event_title"),
                    "visual_event_description": item.get("visual_event_description"),
                    "script_draft": draft_text,
                    "actual_duration_seconds": round(actual_duration, 2)
                }
                print(f"   - 分段 {idx+1}: 台词长度 {len(draft_text)} 字 -> 实际朗读时长: {actual_duration:.2f} 秒")
            except Exception as e_dur:
                print(f"   - [错误] 分段 {idx+1} 生成临时配音失败: {e_dur}")
                durations_list[idx] = {
                    "visual_event_title": item.get("visual_event_title"),
                    "visual_event_description": item.get("visual_event_description"),
                    "script_draft": draft_text,
                    "actual_duration_seconds": 10.0  # 兜底秒数
                }
            finally:
                # 立即清理临时测量文件
                for f in (temp_audio_file, temp_srt_file):
                    if os.path.exists(f):
                        try:
                            os.remove(f)
                        except Exception:
                            pass

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [
                executor.submit(run_duration_test, idx, item)
                for idx, item in enumerate(draft_data)
            ]
            for fut in futures:
                fut.result()
                
        # 5. [Pass 2] 将实际配音的时长与语速反馈给 Gemini 进行二次导演级精准剪辑与定格计算
        print("\n[Gemini Director] [Pass 2] 正在反馈配音时长与实际语速，请求 Gemini 导演计算最佳定格时间并推荐项目名...")
        prompt_pass2 = f"""
        我们已经为上述各个片段的台词生成了实际的音频，测量得到了精确的音频时长与每个片段的实际语速：
        {json.dumps(durations_list, ensure_ascii=False, indent=2)}

        作为金牌导演，你的任务是：
        1. 严谨地重新评估视频剪辑区间，并精确计算是否需要在每个片段的“动作结束后定格画面”来匹配音视频时长。
        你必须保证：
           - 确保当配音在朗读时，画面中展示的操作正是 `visual_event_description` 中描述的操作（例如：配音说“输入GitHub地址”，画面必须包含该输入动作，不能提前包含或错位进入下一项操作）。
           - 如果实际配音时长 (actual_duration_seconds) 大于动作的时长：
             - 请将 `end_time` 固定在原动作的结束点（绝不能为了迁就时间把下个动作拉扯进来导致错位）。
             - 并计算需要的定格时长 `freeze_last_frame_seconds`，使得 `(end_time - start_time) + freeze_last_frame_seconds = actual_duration_seconds`。
           - 如果配音时长小于或等于原动作的时长，则不需要定格（即 `freeze_last_frame_seconds` 为 0），直接微调 `end_time` 使得画面时长等于音频时长。
           - 确定每个片段的最佳定格展示模式 `mode` (值为 "avatar"、"freeze" 或 "typewriter")：
             - 首个引入分段（片头）和末尾总结分段（片尾），或无具体界面操作的口播描述段，可设为 "avatar"；
             - 包含网页具体操作、表单填写或菜单详情的中间段，应设为 "freeze"；
             - 纯概念介绍、没有画面实操演示的偏口播理论段，可以设为 "typewriter"；
             - 避频原则：严禁在相邻分段之间高频跳切展示模式，保证视觉稳定性。
           - 章节标题 `title`：从传入的 `visual_event_title` 中完全保留或微调为一个 3-6 汉字的精简章节名称，不能包含多余字符。
           - 重要铁律：你必须在最终的 `narration` 字段中完全复制 `durations_list` 中该片段对应的 `script_draft` 配音文本，绝对不许修改、添加或删除任何文字（包括标点符号）。因为这些台词的物理时长是针对具体字词精确测量出来的，任何修改都会导致视频匹配错位。
        2. 拟定项目名称：根据视频的内容以及台词主题，起一个简短且描述性的项目名称 `project_name`。要求 3-12 个汉字，不含空格或任何特殊字符（例如“OpenAI福利申请”、“网页注册步骤”）。
        3. 自媒体封面设计专家 (V3.0 三版本输出模式)：
           根据视频脚本和解说词的主题，设计出三套面向自媒体（如B站/抖音/小红书）的高转化率封面设计提示词（cover_prompts），分别包含 version_1, version_2, version_3 三个字段。
           设计原则：
             - 主题与风格：明确封面内容的主题与目标，指定整体视觉风格和氛围（如美漫风、复古风、科技感）。
             - 背景描述：详细描述背景颜色、纹理、环境元素或技术图形。
             - 排版结构：明确主标题、人物、副文案在版面中的分层布局和视觉关系。三个版本必须在排版上有所区别。
             - 文案与细节：设计符合主题的标题、标签、行动号召（CTA），并指定其字体、颜色、修饰效果。
             - 装饰与特效：描述用于点缀的贴纸、图标、图形等装饰元素，以及特殊的视觉效果。
             - 人物整合：描述如何将人物元素自然地融入封面设计，人物在三个版本中的呈现方式可以不同（如居中大图、小图拼贴、被装饰元素围绕等）。
           输出要求：
             - 请将所有设计元素和文案整合在一段话中，不要使用表格或分点符号。
             - 每个版本内容必须以“版本一：”、“版本二：”、“版本三：”开头。
        
        你必须返回一个包含 `project_name`、`segments` 和 `cover_prompts` 的 JSON 对象。
        
        示例输出格式：
        {{
          "project_name": "OpenAI福利申请",
          "segments": [
            {{
              "start_time": "0:00",
              "end_time": "0:08",
              "freeze_last_frame_seconds": 3.5,
              "mode": "avatar",
              "title": "福利介绍",
              "narration": "大家看这里，如果你正在维护开源项目，OpenAI 给你准备了一个超级大礼包！"
            }}
          ],
          "cover_prompts": {{
            "version_1": "版本一：标题与专业人物对焦型 创作一张关于Sora及AI视频的科技教育风自媒体封面，风格为...",
            "version_2": "版本二：模块化、信息卡片型 创作一张...",
            "version_3": "版本三：动态、美式漫画风格混合型 创作一张..."
          }},
          "social_media_prompts": {{
            "version_1": {{
              "title": "🔥【保姆级教程】大学生必看！IDU邮箱注册+密码重置+邮件转发，一学就会！",
              "content": "大家看过来！今天手把手教大家如何注册IDU邮箱，解决微软账号登录报错、重置密码和邮件转发的所有问题... 赶紧收藏学起来！✨",
              "topics": ["大学生活", "邮箱配置", "保姆级教程"]
            }},
            "version_2": {{
              "title": "😱 邮箱总是登不上？微软账号登录报错？这个视频帮你解决所有难题！",
              "content": "你是不是也遇到了IDU学校邮箱登不上的情况？别急！3分钟带你排查所有报错，轻松搞定微软账号关联... 转发给你身边需要的小伙伴吧！👇",
              "topics": ["效率提升", "技术分享", "干货"]
            }},
            "version_3": {{
              "title": "✅ 告别繁琐！10分钟搞定IDU邮箱全套配置，效率提升N倍！",
              "content": "还在为邮箱配置头疼吗？超清晰视频演示，带你一步到位完成注册、改密和邮件转发自动规则设置，真的太香了！🔥",
              "topics": ["学生党", "工具推荐", "技能提升"]
            }}
          }}
        }}
        
        另外，你的返回JSON中必须同时包含 `cover_prompts` 和以上的 `social_media_prompts` 两个字典。
        """
        
        response2 = send_message_with_retry(
            chat,
            prompt_pass2,
            generation_config={"response_mime_type": "application/json"}
        )
        
        # 6. 解析最终结果并写入 script.txt
        res_obj = json.loads(response2.text.strip())
        project_name = res_obj.get("project_name", "自动剪辑项目").strip()
        final_data = res_obj.get("segments", [])
        cover_prompts = res_obj.get("cover_prompts", {})
        social_media_prompts = res_obj.get("social_media_prompts", {})
        
        # 清理项目名中 Windows 文件夹非法字符
        import re
        project_name = re.sub(r'[\\/:*?"<>|]', '', project_name)
        project_name = project_name.replace(" ", "_")
        if not project_name:
            project_name = "自动剪辑项目"
            
        with open(output_script_path, "w", encoding="utf-8") as f:
            f.write(f"# name: {project_name}\n\n")
            for item in final_data:
                start = item.get("start_time", "0:00")
                end = item.get("end_time", "0:00")
                freeze = float(item.get("freeze_last_frame_seconds", 0.0))
                mode = item.get("mode", "freeze").strip()
                title = item.get("title", "").strip()
                narration = item.get("narration", "").strip()
                
                if freeze > 0.0:
                    f.write(f"[{start} - {end}, freeze={freeze:.2f}, mode={mode}, title=\"{title}\"]\n")
                else:
                    f.write(f"[{start} - {end}, mode={mode}, title=\"{title}\"]\n")
                f.write(f"{narration}\n\n")
                
        print(f"[Gemini Director] 【双阶段音画闭环】大获成功！项目名: {project_name}，脚本已写入: {output_script_path}")
        save_chat_history(os.path.dirname(output_script_path), chat)
        return True, project_name, cover_prompts, social_media_prompts
        
    except Exception as e:
        print(f"[Gemini Director] [错误] 双阶段视频理解过程出错: {e}")
        return False, None, None, None


def generate_cover_prompts_from_script(script_content, config):
    """
    基于已有的剧本内容，调用 Gemini 大模型生成符合 V3.0 规范的 3 套封面提示词。
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        gemini_config = config.get("gemini", {})
        api_key = gemini_config.get("api_key", "").strip()
        
    if not api_key:
        print("[Gemini Cover] [错误] 未配置 GEMINI_API_KEY，无法生成封面提示词。")
        return None
        
    configure_genai(config)
    
    prompt = f"""
    你是一个拥有百万粉丝的自媒体科技博主和金牌视频剪辑专家。
    请根据以下视频脚本和旁白词内容，设计出三套面向自媒体（如B站/抖音/小红书）的高转化率封面设计提示词。

    【视频脚本与旁白内容】
    {script_content}

    【角色定位提示词 V3.0 - 三版本输出模式】
    角色名称： 自媒体封面设计专家（Self-Media Cover Designer & Prompt Engineer）
    核心任务： 你的任务是将提供的脚本和需求转化为三个不同设计方向、完整、连贯、结构化、可直接用于图像生成模型的中文提示词。生成的提示词必须涵盖从原图到封面的所有设计细节 and 文案元素，确保每个版本都有独特的视觉焦点和高转化潜力。

    设计原则（需遵循）：
    - 主题与风格： 明确封面内容的主题与目标，指定整体视觉风格和氛围（如美漫风、复古风、科技感）。
    - 背景描述： 详细描述背景颜色、纹理、环境元素或技术图形。
    - 排版结构： 明确主标题、人物、副文案在版面中的分层布局和视觉关系。三个版本必须在排版上有所区别。
    - 文案与细节： 设计符合主题的标题、标签、行动号召（CTA），并指定其字体、颜色、修饰效果。
    - 装饰与特效： 描述用于点缀的贴纸、图标、图形等装饰元素，以及特殊的视觉效果。
    - 人物整合： 描述如何将人物元素自然地融入封面设计，人物在三个版本中的呈现方式可以不同（如居中大图、小图拼贴、被装饰元素围绕等）。

    输出要求：
    - 请将所有设计元素和文案整合在一段话中，不要使用表格或分点符号。
    - 返回一个 JSON 对象，必须包含 `version_1`, `version_2`, `version_3` 三个字段。每个字段内容必须以“版本一：”、“版本二：”、“版本三：”开头。

    示例输出格式：
    {{
      "version_1": "版本一：标题与专业人物对焦型 创作一张关于Sora及AI视频的科技教育风自媒体封面，风格为...",
      "version_2": "版本二：模块化、信息卡片型 创作一张...",
      "version_3": "版本三：动态、美式漫画风格混合型 创作一张..."
    }}
    """
    
    gemini_cfg = config.get("gemini", {})
    api_type = gemini_cfg.get("api_type", "gemini")
    
    if api_type == "openai_proxy":
        import openai
        api_base = gemini_cfg.get("api_base", "").strip()
        model_name = gemini_cfg.get("model", "gemini-flash-lite-latest")
        client = openai.OpenAI(api_key=api_key, base_url=api_base)
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"}
            )
            cover_prompts = json.loads(response.choices[0].message.content.strip())
            print("[Gemini Cover] 成功通过 OpenAI 接口生成三版本封面提示词！")
            return cover_prompts
        except Exception as e:
            print(f"[Gemini Cover] [错误] OpenAI 生成封面提示词失败: {e}")
            return None

    try:
        model_name = config.get("gemini", {}).get("model", "gemini-flash-lite-latest")
        model = genai.GenerativeModel(model_name=model_name)
        response = model.generate_content(
            prompt,
            generation_config={"response_mime_type": "application/json"}
        )
        cover_prompts = json.loads(response.text.strip())
        print("[Gemini Cover] 成功生成三版本封面提示词！")
        return cover_prompts
    except Exception as e:
        print(f"[Gemini Cover] [错误] 生成封面提示词失败: {e}")
        return None


def generate_metadata_from_script(script_content, config):
    """
    基于已有的剧本内容，调用 Gemini 大模型生成符合 V3.0 规范的 3 套封面提示词，
    以及 3 套自媒体社交平台发布文案建议（含标题、正文、话题标签）。
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        gemini_config = config.get("gemini", {})
        api_key = gemini_config.get("api_key", "").strip()
        
    if not api_key:
        print("[Gemini Metadata] [错误] 未配置 GEMINI_API_KEY，无法生成封面提示词与社交发布建议。")
        return None, None
        
    configure_genai(config)
    
    prompt = f"""
    你是一个拥有百万粉丝的自媒体科技博主和金牌视频剪辑专家。
    请根据以下视频脚本和旁白词内容，设计出：
    1. 三套面向自媒体（如B站/小红书/抖音）的高转化率封面设计提示词（cover_prompts）。
    2. 三套适合发布在社交平台（如小红书、抖音、B站、微信视频号）上的引流标题、正文文案和话题标签（social_media_prompts）。

    【视频脚本与旁白内容】
    {script_content}

    【封面提示词设计原则（需遵循）：】
    - 主题与风格：明确封面内容的主题与目标，指定整体视觉风格和氛围（如美漫风、复古风、科技感）。
    - 背景描述：详细描述背景颜色、纹理、环境元素或技术图形。
    - 排版结构：明确主标题、人物、副文案在版面中的分层布局和视觉关系。三个版本必须在排版上有所区别。
    - 文案与细节：设计符合主题的标题、标签、行动号召（CTA），并指定其字体、颜色、修饰效果。
    - 装饰与特效：描述用于点缀的贴纸、图标、图形等装饰元素，以及特殊的视觉效果。
    - 人物整合：描述如何将人物元素自然地融入封面设计，人物在三个版本中的呈现方式可以不同（如居中大图、小图拼贴、被装饰元素围绕等）。
    - 每个版本内容必须以“版本一：”、“版本二：”、“版本三：”开头，并整合成一段话，不要使用表格或分点符号。

    【自媒体发布文案建议设计原则（需遵循）：】
    - 每一个版本必须包含：
      * title: 吸引人的视频发布标题，带有表情符号（如：“🔥【保姆级教程】大学生必看！IDU邮箱注册+密码重置+邮件转发，一学就会！”）
      * content: 适合贴在发布正文里的内容说明。使用小红书/自媒体排版风格，带表情和适当的分段/Markdown加粗，解释视频核心价值，吸引用户看完。
      * topics: 话题/标签列表（如：["大学生活", "邮箱配置", "保姆级教程"]）

    返回一个 JSON 对象，必须包含 `cover_prompts` 和 `social_media_prompts` 两个字段。
    示例输出格式：
    {{
      "cover_prompts": {{
        "version_1": "版本一：标题与专业人物对焦型 创作一张关于Sora及AI视频的科技教育风自媒体封面，风格为...",
        "version_2": "版本二：模块化、信息卡片型 创作一张...",
        "version_3": "版本三：动态、美式漫画风格混合型 创作一张..."
      }},
      "social_media_prompts": {{
        "version_1": {{
          "title": "🔥【保姆级教程】大学生必看！IDU邮箱注册+密码重置+邮件转发，一学就会！",
          "content": "大家看过来！今天手把手教大家如何注册IDU邮箱，解决微软账号登录报错、重置密码和邮件转发的所有问题... 赶紧收藏学起来！✨",
          "topics": ["大学生活", "邮箱配置", "保姆级教程"]
        }},
        "version_2": {{
          "title": "😱 邮箱总是登不上？微软账号登录报错？这个视频帮你解决所有难题！",
          "content": "你是不是也遇到了IDU学校邮箱登不上的情况？别急！3分钟带你排查所有报错，轻松搞定微软账号关联... 转发给你身边需要的小伙伴吧！👇",
          "topics": ["效率提升", "技术分享", "干货"]
        }},
        "version_3": {{
          "title": "✅ 告别繁琐！10分钟搞定IDU邮箱全套配置，效率提升N倍！",
          "content": "还在为邮箱配置头疼吗？超清晰视频演示，带你一步到位完成注册、改密和邮件转发自动规则设置，真的太香了！🔥",
          "topics": ["学生党", "工具推荐", "技能提升"]
        }}
      }}
    }}
    """
    
    gemini_cfg = config.get("gemini", {})
    api_type = gemini_cfg.get("api_type", "gemini")
    
    if api_type == "openai_proxy":
        import openai
        api_base = gemini_cfg.get("api_base", "").strip()
        model_name = gemini_cfg.get("model", "gemini-flash-lite-latest")
        client = openai.OpenAI(api_key=api_key, base_url=api_base)
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"}
            )
            res_json = json.loads(response.choices[0].message.content.strip())
            cover_prompts = res_json.get("cover_prompts", {})
            social_media_prompts = res_json.get("social_media_prompts", {})
            print("[Gemini Metadata] 成功通过 OpenAI 接口生成封面提示词与社交发布建议文案！")
            return cover_prompts, social_media_prompts
        except Exception as e:
            print(f"[Gemini Metadata] [错误] OpenAI 生成封面提示词与社交文案失败: {e}")
            return None, None

    try:
        model_name = config.get("gemini", {}).get("model", "gemini-flash-lite-latest")
        model = genai.GenerativeModel(model_name=model_name)
        response = model.generate_content(
            prompt,
            generation_config={"response_mime_type": "application/json"}
        )
        res_json = json.loads(response.text.strip())
        cover_prompts = res_json.get("cover_prompts", {})
        social_media_prompts = res_json.get("social_media_prompts", {})
        print("[Gemini Metadata] 成功生成封面提示词与社交发布建议文案！")
        return cover_prompts, social_media_prompts
    except Exception as e:
        print(f"[Gemini Metadata] [错误] 生成失败: {e}")
        return None, None


def save_cover_prompts_txt(cover_prompts, txt_path):
    """
    将封面提示词字典格式化写入 txt 记事本文件。
    """
    try:
        lines = []
        lines.append("============================================================")
        lines.append("           自媒体封面设计提示词 (V3.0 三版本方案)")
        lines.append("============================================================")
        lines.append("")
        
        version_names = {
            "version_1": "【版本一：标题与专业人物对焦型】",
            "version_2": "【版本二：模块化、信息卡片型】",
            "version_3": "【版本三：动态、美式漫画风格混合型】"
        }
        
        for k in ["version_1", "version_2", "version_3"]:
            vname = version_names.get(k, f"【{k}】")
            val = cover_prompts.get(k, "").strip()
            lines.append(vname)
            lines.append(val)
            lines.append("")
            lines.append("-" * 60)
            lines.append("")
            
        # 移除最后一个分隔线
        if len(lines) > 5:
            lines = lines[:-3]
            
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except Exception as e:
        print(f"[Gemini Helper] 写入 cover_prompts.txt 失败: {e}")


def save_social_prompts_txt(social_prompts, txt_path):
    """
    将社交发布文案建议字典格式化写入 txt 记事本文件。
    """
    try:
        lines = []
        lines.append("============================================================")
        lines.append("           自媒体发布社交平台引流文案建议")
        lines.append("============================================================")
        lines.append("")
        
        version_names = {
            "version_1": "🔥 版本一（直接明了，吸引目标用户）",
            "version_2": "😱 版本二（强调痛点，制造紧迫感）",
            "version_3": "✅ 版本三（结合热点，增强可读性）"
        }
        
        for k in ["version_1", "version_2", "version_3"]:
            vname = version_names.get(k, f"【{k}】")
            vdata = social_prompts.get(k, {})
            title = vdata.get("title", "").strip()
            content = vdata.get("content", "").strip()
            topics = vdata.get("topics", [])
            topics_str = " ".join([t.strip() if t.strip().startswith("#") else "#" + t.strip() for t in topics])
            
            lines.append(vname)
            lines.append(f"发布标题：\n{title}")
            lines.append("")
            lines.append(f"正文内容：\n{content}")
            lines.append("")
            lines.append(f"话题标签：\n{topics_str}")
            lines.append("")
            lines.append("-" * 60)
            lines.append("")
            
        if len(lines) > 5:
            lines = lines[:-3]
            
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except Exception as e:
        print(f"[Gemini Helper] 写入 social_media_prompts.txt 失败: {e}")


def save_chat_history(project_dir, chat):
    """
    将 Gemini Chat 会话历史序列化保存至本地项目目录中的 chat_history.json
    """
    try:
        history_data = []
        for message in chat.history:
            parts_data = []
            for part in message.parts:
                if hasattr(part, "text") and part.text:
                    parts_data.append({"text": part.text})
                elif hasattr(part, "file_data") and part.file_data:
                    parts_data.append({
                        "file_data": {
                            "file_uri": part.file_data.file_uri,
                            "mime_type": part.file_data.mime_type
                        }
                    })
            history_data.append({
                "role": message.role,
                "parts": parts_data
            })
        
        history_path = os.path.join(project_dir, "chat_history.json")
        with open(history_path, "w", encoding="utf-8") as f:
            json.dump(history_data, f, ensure_ascii=False, indent=2)
        print(f"[Gemini Helper] 成功将 Chat 历史会话持久化至: {history_path}")
    except Exception as e:
        print(f"[Gemini Helper] [警告] 持久化 Chat 历史失败: {e}")


def load_chat_history(project_dir, model):
    """
    从本地项目目录反序列化并重建带有上下文的 Gemini Chat 会话对象
    """
    history_path = os.path.join(project_dir, "chat_history.json")
    if not os.path.exists(history_path):
        print(f"[Gemini Helper] 未找到历史会话文件 '{history_path}'，将创建空会话。")
        return model.start_chat()
        
    try:
        with open(history_path, "r", encoding="utf-8") as f:
            history_data = json.load(f)
            
        reconstructed_history = []
        for msg in history_data:
            parts = []
            for p in msg.get("parts", []):
                if "text" in p:
                    parts.append(p["text"])
                elif "file_data" in p:
                    fd = p["file_data"]
                    file_name = fd["file_uri"].split("/")[-1]
                    try:
                        file_obj = genai.get_file(file_name)
                        parts.append(file_obj)
                    except Exception as e_file:
                        print(f"[Gemini Helper] [警告] 恢复多模态文件参考失败: {e_file}")
            
            if parts:
                # 使用 content_types.to_contents 自动将 dict 转换成 proto 包装的 Content 对象
                from google.generativeai.types import content_types
                parsed_list = content_types.to_contents({
                    "role": msg["role"],
                    "parts": parts
                })
                reconstructed_history.extend(parsed_list)
                
        chat = model.start_chat(history=reconstructed_history)
        print(f"[Gemini Helper] 成功从本地加载并恢复了历史会话（共 {len(reconstructed_history)} 条消息记录）")
        return chat
    except Exception as e:
        print(f"[Gemini Helper] [警告] 从 {history_path} 重建历史会话失败: {e}，将使用空会话。")
        return model.start_chat()
