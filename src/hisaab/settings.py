"""Every setting in one place, read from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # `.env.local` overrides `.env` (e.g. to test on another LiveKit project).
    model_config = SettingsConfigDict(env_file=(".env", ".env.local"), extra="ignore")

    # LiveKit
    livekit_url: str = ""
    livekit_api_key: SecretStr = SecretStr("")
    livekit_api_secret: SecretStr = SecretStr("")
    agent_name: str = "hisaab"
    # LiveKit outbound SIP trunk; without it reminders can only be simulated.
    sip_outbound_trunk_id: str = ""
    # Which numbers may actually ring. By default only the allowlist (comma-separated E.164);
    # dialling anyone needs DIAL_ANY_NUMBER=true, for production.
    dial_allowlist: str = ""
    dial_any_number: bool = False
    # Testing only: allowlisted numbers may ring outside 10:00-19:00 IST.
    # Never applies to other numbers, and is ignored when DIAL_ANY_NUMBER is on.
    dial_test_any_hour: bool = False

    # Speech: chosen for Hindi accuracy and latency on Indian phone lines.
    sarvam_api_key: SecretStr = SecretStr("")
    cartesia_api_key: SecretStr = SecretStr("")
    stt_model: str = "saaras:v4"
    tts_model: str = "sonic-3.6-2026-08-27"
    # Cartesia "Aarti" (Hindi); Sarvam Bulbul's "ritu" is the fallback voice.
    tts_voice_id: str = "9cebb910-d4b7-4a4a-85a4-12c79137724c"
    tts_fallback_speaker: str = "ritu"

    # LiveKit's telephony voice isolation on phone calls. Off: on real phone calls with it on,
    # Sarvam's VAD detected no speech at all; without it, the caller was heard at once. Turn
    # it on only after an A/B on real calls shows it helps.
    telephony_noise_cancellation: bool = False

    # How long a silence ends the caller's turn. Capture turns wait longest: a worker
    # describes the day with pauses, and stops to recall a name or an amount. 800 ms cut
    # callers off mid-name ("भाविस, ... भाविस सोनी" arrived as two turns), and 300 ms split
    # "हाँ... सही है". Each 100 ms here is 100 ms more before every reply.
    capture_silence_ms: int = 1100
    confirm_silence_ms: int = 550

    # Understanding
    extract_model: str = "sarvam-105b-conversations"
    sarvam_llm_base_url: str = "https://api.sarvam.ai/v1"
    typesafe_api_key: SecretStr = SecretStr("")
    jev_model: str = "jev-latest"
    jev_confidence_bar: float = Field(default=0.8, ge=0, le=1)
    anthropic_api_key: SecretStr = SecretStr("")
    verify_model: str = "claude-opus-5-5"

    # Deployed demo: the agent reaches the ledger through the API with a service token; the
    # console is behind one shared password; sessions are signed with session_secret.
    api_url: str = ""
    service_token: SecretStr = SecretStr("")
    console_password: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("")
    # Where the browser demo joins (the same LiveKit project the agent runs in).
    public_livekit_url: str = ""

    # Storage and demo
    db_path: Path = Field(default=Path("data/hisaab.db"), alias="HISAAB_DB_PATH")
    demo_phone: str = Field(default="+919000000001", alias="HISAAB_DEMO_PHONE")

    def may_dial(self, phone: str) -> bool:
        return self.dial_any_number or phone in self._allowlist()

    def ignores_calling_hours(self, phone: str) -> bool:
        return self.dial_test_any_hour and not self.dial_any_number and phone in self._allowlist()

    def _allowlist(self) -> set[str]:
        return {n.strip() for n in self.dial_allowlist.split(",") if n.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
