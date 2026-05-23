"""TTS 语音合成 — 自动选择 API"""
import logging, uuid, asyncio
from pathlib import Path
import httpx, dashscope
from backend.config import settings

logger = logging.getLogger(__name__)

AUDIO_DIR = Path("data/audio")

# qwen3-tts 用 HTTP API
dashscope.base_http_api_url = "https://dashscope.aliyuncs.com/api/v1"
QTT_MODEL = "qwen3-tts-flash"
QTT_VOICE = "Cherry"


async def text_to_speech(text: str, voice: str = None, model: str = None) -> str:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    voice = voice or QTT_VOICE
    model = model or QTT_MODEL
    ext = "mp3"
    filename = f"{uuid.uuid4().hex[:10]}.{ext}"
    filepath = AUDIO_DIR / filename

    logger.info("TTS | len=%d | model=%s | voice=%s", len(text), model, voice)

    if "qwen" in model:
        audio = await _qwen_tts(text, model, voice)
    else:
        audio = await asyncio.to_thread(_cosy_tts, text, model, voice)

    if not audio:
        raise RuntimeError("TTS 返回空音频")

    with open(filepath, "wb") as f:
        f.write(audio)

    logger.info("TTS 完成 | file=%s | size=%d", filename, len(audio))
    return filename


async def _qwen_tts(text: str, model: str, voice: str) -> bytes:
    """qwen3-tts-flash → HTTP API（稳定）"""
    try:
        response = dashscope.MultiModalConversation.call(
            model=model, api_key=settings.dashscope_api_key,
            text=text, voice=voice, language_type="Chinese", stream=False,
        )
        audio_url = response.output.get("audio", {}).get("url", "")
        if not audio_url:
            logger.error("Qwen TTS 无音频: %s", response.output)
            return None
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(audio_url)
            resp.raise_for_status()
            return resp.content
    except Exception as e:
        logger.error("Qwen TTS 失败: %s", e)
        return None


def _cosy_tts(text: str, model: str, voice: str) -> bytes:
    """cosyvoice → v2 SDK（复刻音色用）"""
    try:
        from dashscope.audio.tts_v2 import SpeechSynthesizer, AudioFormat
        dashscope.base_websocket_api_url = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
        synthesizer = SpeechSynthesizer(model=model, voice=voice, format=AudioFormat.MP3_22050HZ_MONO_256KBPS)
        return synthesizer.call(text)
    except Exception as e:
        logger.error("CosyVoice TTS 失败: %s", e)
        return None
