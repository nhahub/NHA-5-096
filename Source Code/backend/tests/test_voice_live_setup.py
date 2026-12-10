"""Gemini Live setup for voice calls: who decides the caller's turns, and the language hint."""

from __future__ import annotations

import pytest

from app.api.voice import _activity_detection, _speech_config
from app.config import settings


def test_client_turns_switch_gemini_detection_off() -> None:
    # voice-bridge runs its own voice activity detection and sends activity_start / activity_end itself.
    assert _activity_detection("client") == {"disabled": True}


def test_gemini_turns_use_the_configured_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "VOICE_LIVE_END_SENSITIVITY", "END_SENSITIVITY_LOW")
    monkeypatch.setattr(settings, "VOICE_LIVE_SILENCE_MS", 800)
    config = _activity_detection("gemini")
    assert config["disabled"] is False
    assert config["endOfSpeechSensitivity"] == "END_SENSITIVITY_LOW"
    assert config["silenceDurationMs"] == 800
    # Anything unknown falls back to Gemini's detection, never to "nobody detects turns".
    assert _activity_detection("whatever")["disabled"] is False


def test_speech_config_sends_the_business_language() -> None:
    assert _speech_config("ar-EG")["languageCode"] == "ar-EG"
    assert "languageCode" not in _speech_config(None)
