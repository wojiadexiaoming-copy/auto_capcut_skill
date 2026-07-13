import asyncio
import edge_tts
from edge_tts import SubMaker
import requests
import json
import os
import re

def load_config():
    """
    加载根目录下的 config.yaml 配置文件
    """
    config_path = "config.yaml"
    if os.path.exists(config_path):
        try:
            import yaml
            with open(config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception:
            pass
    return {}

def split_text_to_short_clauses(text, max_len=15):
    """
    智能将长文本切分为屏幕友好型短句，保留英文单词完整性
    """
    token_pat = r"([a-zA-Z0-9'-]+|\s+|.)"
    raw_tokens = re.findall(token_pat, text)
    tokens = [t for t in raw_tokens if t]
    
    clauses = []
    current_clause = ""
    punctuation_marks = set("，。！？；、,.!?;\"“”'‘’《》()（）[]{}「」【】")
    
    for token in tokens:
        if token.isspace() and not current_clause:
            continue
            
        is_punc = token in punctuation_marks or (len(token) == 1 and not token.isalnum() and not (u'\u4e00' <= token <= u'\u9fff') and not token.isspace())
        
        if not current_clause:
            current_clause += token
        else:
            prev_char = current_clause[-1]
            prev_is_punc = prev_char in punctuation_marks
            
            if is_punc:
                current_clause += token
            elif (len(current_clause) + len(token) > max_len) or (prev_is_punc and not token.isspace()):
                clauses.append(current_clause.strip())
                current_clause = token
            else:
                current_clause += token
                
    if current_clause:
        clauses.append(current_clause.strip())
        
    return [c for c in clauses if c]

def format_srt_time(secs):
    h = int(secs // 3600)
    m = int((secs % 3600) // 60)
    s = int(secs % 60)
    ms = int(round((secs - int(secs)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def write_phrases_to_srt(phrases, output_srt):
    """
    将对齐好的段落数据写入到 SRT 文件中
    """
    lines = []
    for idx, p in enumerate(phrases, 1):
        start_str = format_srt_time(p["start"])
        end_str = format_srt_time(p["end"])
        lines.append(f"{idx}")
        lines.append(f"{start_str} --> {end_str}")
        lines.append(p["text"])
        lines.append("")
    with open(output_srt, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

def align_clauses_proportional(clauses, total_duration):
    """
    将 clauses 按照字符长度比例分配给指定的总时间
    """
    total_chars = sum(len(c) for c in clauses)
    if total_chars == 0:
        return []
        
    aligned = []
    current_time = 0.0
    for c in clauses:
        dur = total_duration * (len(c) / total_chars)
        aligned.append({
            "text": c,
            "start": current_time,
            "end": current_time + dur
        })
        current_time += dur
    return aligned

def align_clauses_to_words(clauses, words, total_duration):
    """
    将 clauses 映射到 edge-tts 返回的 word boundaries，并按比例缩放以契合 cloned_audio 的实际时长
    """
    aligned = []
    word_idx = 0
    
    for clause in clauses:
        clause_words = []
        chars_matched = 0
        clause_len = len(clause)
        
        while word_idx < len(words) and chars_matched < clause_len:
            w = words[word_idx]
            clause_words.append(w)
            chars_matched += len(w["text"])
            word_idx += 1
            
        if clause_words:
            aligned.append({
                "text": clause,
                "start": clause_words[0]["start"],
                "end": clause_words[-1]["end"]
            })
        else:
            aligned.append({
                "text": clause,
                "start": 0.0,
                "end": 0.0
            })
            
    # 处理缺失的开始结束时间
    last_end = 0.0
    for i, a in enumerate(aligned):
        if a["start"] == 0.0 and a["end"] == 0.0:
            a["start"] = last_end
            a["end"] = last_end + 1.0
        if a["start"] < last_end:
            a["start"] = last_end
        if a["end"] <= a["start"]:
            a["end"] = a["start"] + 0.5
        last_end = a["end"]
        
    # 根据 cloned audio 的实际时长进行比例缩放
    if aligned:
        edge_tts_duration = aligned[-1]["end"]
        if edge_tts_duration > 0:
            scale_ratio = total_duration / edge_tts_duration
            for a in aligned:
                a["start"] *= scale_ratio
                a["end"] *= scale_ratio
                
    return aligned

def align_with_gemini(audio_path, clauses, config):
    """
    调用 Gemini 大模型直接读取音频，对短句进行时间轴对齐
    """
    import time
    from utils.gemini_helper import configure_genai
    
    gemini_cfg = config.get("gemini", {})
    api_key = os.environ.get("GEMINI_API_KEY", "").strip() or gemini_cfg.get("api_key", "").strip()
    if not api_key:
        print("[Gemini Aligner] [警告] 未配置 GEMINI_API_KEY，跳过大模型音频对齐。")
        return None
        
    api_type = gemini_cfg.get("api_type", "gemini")
    if api_type == "openai_proxy":
        print("[Gemini Aligner] 当前为 OpenAI 兼容通道，将跳过云端音频上传，自动切换为高精度本地比例时间轴对齐。")
        return None
        
    try:
        configure_genai(config)
        print(f"[Gemini Aligner] 正在上传克隆音频 '{audio_path}' 以获取大模型精准对齐...")
        audio_file = genai.upload_file(path=audio_path)
        
        for _ in range(10):
            audio_file = genai.get_file(name=audio_file.name)
            if audio_file.state.name != "PROCESSING":
                break
            time.sleep(1)
            
        if audio_file.state.name == "FAILED":
            print("[Gemini Aligner] [警告] 音频文件上传解析失败。")
            return None
            
        model_name = gemini_cfg.get("model", "gemini-2.5-flash")
        model = genai.GenerativeModel(model_name=model_name)
        
        prompt = f"""
        We have a voiceover audio file. Here is the list of text clauses spoken in this audio in sequential order:
        {json.dumps(clauses, ensure_ascii=False, indent=2)}

        Please listen to the audio file and find the precise start and end timestamps (in seconds, as float values relative to the beginning of the audio) for each clause.
        The response must be strictly a JSON array of objects. Each object must correspond to a clause in the input list, containing:
        - text: the clause text (must match the input exactly)
        - start: the start time in seconds (float)
        - end: the end time in seconds (float)

        Ensure the timestamps are highly accurate and aligned with the speech in the audio. Do not return markdown blocks, return raw JSON text.
        """
        
        response = model.generate_content(
            [audio_file, prompt],
            generation_config={"response_mime_type": "application/json"}
        )
        
        aligned_data = json.loads(response.text.strip())
        
        try:
            audio_file.delete()
        except Exception:
            pass
            
        return aligned_data
    except Exception as e:
        print(f"[Gemini Aligner] [警告] 大模型音频对齐失败: {e}。将自动降级使用本地比例对齐。")
        return None

def validate_and_patch_alignment(clauses, aligned_data, total_duration):
    """
    校验并修正大模型返回的对齐数据，确保单调性且不超出实际物理时长
    """
    if not aligned_data or not isinstance(aligned_data, list):
        return None
    if len(aligned_data) != len(clauses):
        print(f"[Gemini Aligner] [警告] 大模型返回的子项数量 ({len(aligned_data)}) 与预期 ({len(clauses)}) 不符。")
        return None
        
    patched = []
    last_end = 0.0
    for idx, c in enumerate(clauses):
        item = aligned_data[idx]
        if not isinstance(item, dict):
            return None
            
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", 0.0))
        except (ValueError, TypeError):
            start = last_end
            end = last_end + 1.0
            
        if start < last_end:
            start = last_end
        if end <= start:
            end = start + 0.5
            
        if end > total_duration:
            end = total_duration
            if start >= end:
                start = max(0.0, end - 0.5)
                
        patched.append({
            "text": c,
            "start": start,
            "end": end
        })
        last_end = end
        
    return patched

async def generate_tts_async(text, voice, rate, pitch, output_audio):
    """
    使用 edge-tts 异步生成配音音频，并搜集单词级时间戳。
    """
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    
    words = []
    with open(output_audio, "wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append({
                    "text": chunk["text"],
                    "start": chunk["offset"] / 10000000.0,
                    "end": (chunk["offset"] + chunk["duration"]) / 10000000.0
                })
    return words

def call_voice_cloning_api(text, vc_config, output_audio):
    """
    调用云端声音克隆 API (Fish Audio 或 ElevenLabs) 生成专属音色配音。
    对于 Fish Audio，将直接使用其最新的 S2.1 Pro 免费克隆 API (s2.1-pro-free)。
    如果配置里未填 voice_id，程序会自动读取本地“自己的音色.MP3”在云端创建克隆声音模型，零门槛使用！
    """
    provider = vc_config.get("provider", "fishaudio").lower()
    api_key = vc_config.get("api_key", "").strip()
    voice_id = vc_config.get("voice_id", "").strip()
    ref_audio = vc_config.get("reference_audio", "自己的音色.MP3")
    
    if not api_key:
        print("[TTS Cloner] [警告] 未配置 API Key！自动降级使用微软默认男声。")
        return False
        
    try:
        if provider == "fishaudio":
            from fishaudio import FishAudio
            client = FishAudio(api_key=api_key)
            
            # 如果没有指定 voice_id，尝试在用户云端账户中查找是否有同名克隆声
            if not voice_id:
                print("[TTS Cloner] 未配置 voice_id，正在检测云端是否有现成的克隆声音 'MyClonedVoice'...")
                voices = client.voices.list(page_size=20, self_only=True)
                for item in voices.items:
                    title = getattr(item, 'title', getattr(item, 'name', ''))
                    if title == "MyClonedVoice":
                        voice_id = item.id
                        print(f"[TTS Cloner] 自动检索到已有的克隆声音 ID: {voice_id}")
                        break
                
                # 如果没找到，并且本地存在录音文件，则自动上传上传创建
                if not voice_id:
                    if not os.path.exists(ref_audio):
                        print(f"[TTS Cloner] [错误] 目录中未找到您的声音录音文件 '{ref_audio}'！")
                        print("[TTS Cloner] 请先录制一小段您的声音（15s左右），重命名为 '自己的音色.MP3' 放入当前文件夹。")
                        return False
                    
                    print(f"[TTS Cloner] 正在上传 '{ref_audio}' 在您的云端账户中自动创建声音克隆...")
                    with open(ref_audio, "rb") as f:
                        voice_model = client.voices.create(
                            title="MyClonedVoice",
                            voices=[f.read()],
                            description="AI Video Editor custom voice clone",
                            visibility="private"
                        )
                    voice_id = voice_model.id
                    print(f"[TTS Cloner] 克隆模型上传并创建成功！分配的声音 ID 为: {voice_id}")
            
            # 调用 S2.1 Pro 免费接口合成配音
            print(f"[TTS Cloner] 正在调用 Fish Audio S2.1 Pro 免费接口 (s2.1-pro-free) 合成配音...")
            audio_data = client.tts.convert(
                text=text,
                reference_id=voice_id,
                model="s2.1-pro-free"
            )
            
            with open(output_audio, "wb") as f:
                f.write(audio_data)
            print(f"[TTS Cloner] 克隆配音合成成功，已覆盖本地缓存。")
            return True
            
        elif provider == "elevenlabs":
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            headers = {
                "xi-api-key": api_key,
                "Content-Type": "application/json"
            }
            payload = {
                "text": text,
                "model_id": "eleven_multilingual_v2"
            }
            print(f"[TTS Cloner] 正在通过 ElevenLabs 接口合成专属克隆配音...")
            res = requests.post(url, headers=headers, json=payload, timeout=45)
            if res.status_code == 200:
                with open(output_audio, "wb") as f:
                    f.write(res.content)
                print(f"[TTS Cloner] ElevenLabs 克隆配音合成成功。")
                return True
            else:
                print(f"[TTS Cloner] [错误] ElevenLabs 合成失败 (代码: {res.status_code}): {res.text}")
                return False
                
        else:
            print(f"[TTS Cloner] 未知的服务商: {provider}。")
            return False
            
    except Exception as e:
        print(f"[TTS Cloner] [异常] 声音克隆合成失败: {e}")
        print("[TTS Cloner] 自动触发降级机制：本次合成将使用微软默认阳光男声。")
        return False

def generate_tts(text, voice, rate, pitch, output_audio, output_srt, vc_config=None):
    """
    同步包装器。如果启用了声音克隆且配置正确，则合成克隆音色；
    同时切分文本，并对字幕与克隆配音的时间轴进行精准对齐。
    """
    from utils.video_helper import get_audio_duration
    
    # Step 1: 对文本进行智能短句切分，避免字幕溢出屏幕
    clauses = split_text_to_short_clauses(text, max_len=15)
    
    # Step 2: 无论是否开启声音克隆，先使用 edge-tts 生成配音并搜集单词级时间戳
    words = asyncio.run(generate_tts_async(text, voice, rate, pitch, output_audio))
    
    # 获取默认音频（edge-tts）的时长
    edge_duration = get_audio_duration(output_audio)
    if edge_duration <= 0:
        edge_duration = 5.0 # 兜底值
        
    cloning_active = False
    
    # Step 3: 如果开启了声音克隆，用克隆的配音覆盖默认配音
    if vc_config and vc_config.get("enabled", False):
        success = call_voice_cloning_api(text, vc_config, output_audio)
        if success:
            cloning_active = True
        else:
            print("[TTS Cloner] 声音克隆降级机制已激活：使用微软阳光男声备份。")
            
    # 获取最终合成配音的实际物理时长
    actual_duration = get_audio_duration(output_audio)
    if actual_duration <= 0:
        actual_duration = edge_duration
        
    # Step 4: 多阶时间轴对齐机制
    aligned_phrases = None
    config = load_config()
    
    # 本地高能对齐已非常完美，为避免并发超频，默认禁用云端音频对准，直接降级至备选1与备选2
    pass
    # if cloning_active and config:
    #     gemini_cfg = config.get("gemini", {})
    #     api_key = os.environ.get("GEMINI_API_KEY", "").strip() or gemini_cfg.get("api_key", "").strip()
    #     if api_key:
    #         aligned_data = align_with_gemini(output_audio, clauses, config)
    #         aligned_phrases = validate_and_patch_alignment(clauses, aligned_data, actual_duration)
    #         if aligned_phrases:
    #             print(f"[TTS] 成功使用 Gemini 大模型进行克隆配音精准字幕对齐。")
                
    # 如果大模型对齐未触发、失败或未使用，进入本地对齐机制
    if not aligned_phrases:
        if words:
            # 使用 edge-tts 单词级时间戳，并进行克隆时长比例缩放
            aligned_phrases = align_clauses_to_words(clauses, words, actual_duration)
            print(f"[TTS] 成功使用本地 WordBoundary + 时长缩放对齐。")
        else:
            # 极限兜底：字符长度按实际物理时长比例切分
            aligned_phrases = align_clauses_proportional(clauses, actual_duration)
            print(f"[TTS] 单词级时间戳缺失，降级使用字符比例对齐。")
            
    # Step 5: 将对齐好的字幕写入 SRT 文件
    write_phrases_to_srt(aligned_phrases, output_srt)
