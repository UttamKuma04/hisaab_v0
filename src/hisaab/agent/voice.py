"""The ears and the voice: Sarvam realtime STT; Cartesia Sonic with Sarvam Bulbul behind it."""

from typing import Any

from livekit.agents import tts
from livekit.plugins import cartesia, sarvam

from hisaab.settings import Settings

# Both TTS engines run at the same rate so a failover needs no resampling.
SAMPLE_RATE = 24000


# What the caller is talking about, so names and trade words are heard as such.
STT_PROMPT = (
    "एक मज़दूर फ़ोन पर अपने काम का हिसाब बता रहा है: ठेकेदार का नाम, जगह, काम जैसे चिनाई या "
    "प्लास्टर, और रुपये। वह अपनी उम्र या बच्चों के बारे में भी बता सकता है।"
)


def build_stt(settings: Settings) -> sarvam.STTRealtime:
    """Sarvam's server-side VAD ends turns; the silence it waits for is set per stage."""
    return sarvam.STTRealtime(
        model=settings.stt_model,
        language="hi-IN",
        mode="codemix",
        stream_type="fast",
        prompt=STT_PROMPT,
        vad_min_silence_ms=settings.capture_silence_ms,
        vad_prefix_padding_ms=300,  # keep the first syllable of a quick "हाँ"
        api_key=settings.sarvam_api_key.get_secret_value(),
    )


def build_tts(settings: Settings) -> tts.TTS[Any]:
    primary = cartesia.TTS(
        model=settings.tts_model,
        voice=settings.tts_voice_id,
        language="hi",
        sample_rate=SAMPLE_RATE,
        # Sonic returns no word timestamps for Hindi; asking only logs a warning.
        word_timestamps=False,
        api_key=settings.cartesia_api_key.get_secret_value(),
    )
    fallback = sarvam.TTS(
        target_language_code="hi-IN",
        model="bulbul:v3",
        speaker=settings.tts_fallback_speaker,
        speech_sample_rate=SAMPLE_RATE,
        api_key=settings.sarvam_api_key.get_secret_value(),
    )
    return tts.FallbackAdapter([primary, fallback], sample_rate=SAMPLE_RATE)
