"""Tests for tts.py – caching, voices, lazy loading and speed. No model is downloaded."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pytest

from phra_farang_thai_tutor import settings, tts
from phra_farang_thai_tutor.tts import (
    NO_VOICE,
    NO_VOICE_LABEL,
    TTSDependencyError,
    TTSManager,
    default_voice,
    dependency_message,
    missing_dependency,
    normalise_voice,
    voice_choices,
)


class FakeTTS:
    """Stands in for a loaded PyThaiTTS model."""

    def __init__(self, samples: np.ndarray | None = None) -> None:
        self.calls: list[dict] = []
        self.samples = samples if samples is not None else np.zeros(2400, dtype=np.float32)

    def tts(self, text: str, **kwargs):
        self.calls.append({"text": text, **kwargs})
        return self.samples


class FakeLoader:
    def __init__(self, delay: float = 0.0) -> None:
        self.models: list[str] = []
        self.delay = delay
        self.tts = FakeTTS()

    def __call__(self, name: str) -> FakeTTS:
        if self.delay:
            time.sleep(self.delay)
        self.models.append(name)
        return self.tts


@pytest.fixture
def audio_dir(tmp_path) -> Path:
    return tmp_path / "audio"


@pytest.fixture
def manager(audio_dir) -> TTSManager:
    return TTSManager(audio_dir, loader=FakeLoader())


# --- voices --------------------------------------------------------------------------


def test_voice_choices_lists_the_model_voices():
    assert voice_choices("makham") == [
        ("newvoice_female", "newvoice_female"),
        ("newvoice_male", "newvoice_male"),
    ]
    assert voice_choices("vachana") == [
        ("th_f_1", "th_f_1"),
        ("th_m_1", "th_m_1"),
        ("th_f_2", "th_f_2"),
        ("th_m_2", "th_m_2"),
    ]


def test_single_voice_model_gets_the_no_voice_choice():
    assert voice_choices("makham_paradee") == [(NO_VOICE_LABEL, NO_VOICE)]
    assert voice_choices("nope") == [(NO_VOICE_LABEL, NO_VOICE)]


def test_default_voice_prefers_the_settings_voice():
    assert default_voice("fastthaig2p") == settings.DEFAULT_VOICE == "thai_som"
    assert default_voice("makham") == "newvoice_female"
    assert default_voice("makham_paradee") == NO_VOICE


def test_normalise_voice_treats_no_voice_as_none():
    assert normalise_voice(NO_VOICE) is None
    assert normalise_voice("") is None
    assert normalise_voice(None) is None
    assert normalise_voice("thai_som") == "thai_som"


# --- cache ---------------------------------------------------------------------------


def test_second_call_reuses_the_cached_file(manager, audio_dir):
    first = manager.synthesize("สวัสดี", "fastthaig2p", "thai_som")
    second = manager.synthesize("สวัสดี", "fastthaig2p", "thai_som")
    assert first == second
    assert first.is_file() and first.parent == audio_dir
    assert manager._loader.models == ["fastthaig2p"]  # type: ignore[attr-defined]
    assert len(manager._loader.tts.calls) == 1  # type: ignore[attr-defined]


def test_cache_key_changes_with_speed_and_voice(manager):
    base = manager.cache_path("สวัสดี", "fastthaig2p", "thai_som", 1.0)
    assert base != manager.cache_path("สวัสดี", "fastthaig2p", "thai_som", 0.7)
    assert base != manager.cache_path("สวัสดี", "makham", "newvoice_male", 1.0)
    assert base != manager.cache_path("สวัสดีครับ", "fastthaig2p", "thai_som", 1.0)
    assert base.name.endswith(".wav")


def test_cached_file_is_not_synthesised_again_after_a_restart(audio_dir):
    first = TTSManager(audio_dir, loader=FakeLoader())
    path = first.synthesize("เจริญพร", "fastthaig2p", "thai_som")

    loader = FakeLoader()
    second = TTSManager(audio_dir, loader=loader)
    assert second.synthesize("เจริญพร", "fastthaig2p", "thai_som") == path
    assert loader.models == []
    assert loader.tts.calls == []


# --- synthesis arguments -------------------------------------------------------------


def test_voice_is_passed_as_speaker_idx(manager):
    manager.synthesize("สวัสดี", "makham", "newvoice_male")
    call = manager._loader.tts.calls[0]  # type: ignore[attr-defined]
    assert call["speaker_idx"] == "newvoice_male"
    assert call["return_type"] == "waveform"


@pytest.mark.parametrize("voice", [None, "", NO_VOICE])
def test_speaker_idx_is_left_out_for_single_voice_models(manager, voice):
    manager.synthesize("สวัสดี", "makham_paradee", voice)
    call = manager._loader.tts.calls[0]  # type: ignore[attr-defined]
    assert "speaker_idx" not in call


def test_audio_has_the_model_sample_rate(manager, audio_dir):
    import soundfile as sf

    path = manager.synthesize("สวัสดี", "lunarlist_onnx", None)
    info = sf.info(path)
    assert info.samplerate == settings.TTS_MODELS["lunarlist_onnx"]["sample_rate"]


def test_empty_text_and_unknown_model_are_refused(manager):
    with pytest.raises(ValueError):
        manager.synthesize("   ", "fastthaig2p", "thai_som")
    with pytest.raises(ValueError):
        manager.synthesize("สวัสดี", "nope", "thai_som")
    with pytest.raises(ValueError):
        manager.synthesize("สวัสดี", "fastthaig2p", "thai_som", speed=0)


# --- speed ---------------------------------------------------------------------------


def test_time_stretch_is_only_used_when_speed_differs(manager, monkeypatch):
    import librosa

    calls: list[float] = []

    def fake_time_stretch(samples, rate):
        calls.append(rate)
        return samples

    monkeypatch.setattr(librosa.effects, "time_stretch", fake_time_stretch)

    manager.synthesize("ช้า", "fastthaig2p", "thai_som", speed=1.0)
    assert calls == []

    manager.synthesize("ช้า", "fastthaig2p", "thai_som", speed=0.7)
    assert calls == [0.7]


def test_time_stretch_accepts_integer_waveforms(manager, monkeypatch):
    import librosa

    manager._loader.tts.samples = np.full(2400, 16000, dtype=np.int16)  # type: ignore[attr-defined]
    seen: list[str] = []

    def fake_time_stretch(samples, rate):
        seen.append(str(samples.dtype))
        return samples

    monkeypatch.setattr(librosa.effects, "time_stretch", fake_time_stretch)
    manager.synthesize("ช้า", "fastthaig2p", "thai_som", speed=0.7)
    assert seen == ["float32"]


# --- lazy loading --------------------------------------------------------------------


def test_model_is_loaded_once_across_threads(audio_dir):
    loader = FakeLoader(delay=0.05)
    manager = TTSManager(audio_dir, loader=loader)
    errors: list[BaseException] = []

    def work(i: int) -> None:
        try:
            manager.synthesize(f"ข้อความ {i}", "fastthaig2p", "thai_som")
        except BaseException as e:  # pragma: no cover - reported below
            errors.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert loader.models == ["fastthaig2p"]
    assert manager.is_loaded("fastthaig2p")
    assert manager.loaded_models() == ["fastthaig2p"]


def test_is_loaded_is_false_before_the_first_use(manager):
    assert not manager.is_loaded("fastthaig2p")
    manager.synthesize("สวัสดี", "fastthaig2p", "thai_som")
    assert manager.is_loaded("fastthaig2p")


# --- optional dependencies -----------------------------------------------------------


def test_missing_dependency_is_reported(monkeypatch):
    monkeypatch.setitem(
        tts.OPTIONAL_DEPENDENCIES, "fake", ("no_such_module_xyz", "pip install fake")
    )
    assert missing_dependency("fake") == "no_such_module_xyz"
    message = dependency_message("fake")
    assert "no_such_module_xyz" in message
    assert "pip install fake" in message
    assert "restart" in message


def test_installed_and_unlisted_models_have_no_warning():
    assert missing_dependency("fastthaig2p") is None
    assert dependency_message("fastthaig2p") == ""
    assert missing_dependency("nope") is None


def test_synthesize_refuses_a_model_with_a_missing_dependency(manager, monkeypatch):
    monkeypatch.setitem(
        tts.OPTIONAL_DEPENDENCIES, "khanomtan", ("no_such_module_xyz", "pip install x")
    )
    with pytest.raises(TTSDependencyError, match="no_such_module_xyz"):
        manager.synthesize("สวัสดี", "khanomtan", "Linda")
    assert manager._loader.models == []  # type: ignore[attr-defined]
