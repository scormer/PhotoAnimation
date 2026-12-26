"""Incremental edits: a new song leaves the photos alone, a new photo leaves the others alone."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from PIL import Image

from beatframe.api.server import create_app
from beatframe.music import analyzer as music_mod
from beatframe.vision import analyzer as vision_mod


def _song(path: Path, bpm: float, dur: float) -> Path:
    sr = 48000
    y = 0.05 * np.sin(2 * np.pi * 196 * np.arange(int(sr * dur)) / sr)
    for bt in np.arange(0.0, dur - 0.1, 60.0 / bpm):
        s0 = int(bt * sr)
        n = int(0.05 * sr)
        y[s0 : s0 + n] += 0.6 * np.exp(-np.linspace(0, 6, n)) * np.sin(np.arange(n) * 0.06)
    sf.write(str(path), np.column_stack([y, y]).astype(np.float32), sr)
    return path


@pytest.fixture
def analyzed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """File names of the photos sent to the image analyzer (cached or not)."""
    names: list[str] = []
    original = vision_mod.ImageAnalyzer.analyze_asset

    def spy(self: Any, asset: Any, *, use_cache: bool = True) -> Any:
        names.append(asset.filename)
        return original(self, asset, use_cache=use_cache)

    monkeypatch.setattr(vision_mod.ImageAnalyzer, "analyze_asset", spy)
    return names


def _demo(client: TestClient) -> dict[str, Any]:
    return client.post("/api/projects/demo?profile=fast_dev").json()


def test_change_song_recuts_without_touching_photos(tmp_path: Path, analyzed: list[str]) -> None:
    client = TestClient(create_app())
    old = _demo(client)
    pid = old["project"]["project_id"]
    shot = old["project"]["timeline"]["shots"][2]
    client.post(f"/api/projects/{pid}/shots/{shot['id']}/motion-mode", json={"mode": "static"})
    client.post(
        f"/api/projects/{pid}/shots/{shot['id']}/transition",
        json={"type": "dissolve", "frames": 30},
    )
    client.post(f"/api/projects/{pid}/replan", json={"range_in_s": 4.0, "range_out_s": 20.0})
    old_audio = client.get(f"/api/projects/{pid}/audio").content
    analyzed.clear()

    song = _song(tmp_path / "new song.wav", bpm=100, dur=12.0)
    r = client.post(f"/api/projects/{pid}/song", json={"path": str(song)})
    assert r.status_code == 200, r.text
    new = r.json()
    proj = new["project"]
    assert analyzed == []
    assert new["analyses"] == old["analyses"]
    assert proj["asset_order"] == old["project"]["asset_order"]

    # The whole new song is used: the old song's range does not carry over
    track = proj["music"][0]
    assert Path(track["src"]) == song.resolve()
    assert track["range"]["in"] < 1.0 and track["range"]["out"] == pytest.approx(12.0, abs=0.5)
    assert proj["music_map"]["audio_sha256"] == track["sha256"]
    fps = proj["output"]["fps"][0] / proj["output"]["fps"][1]
    assert proj["timeline"]["total_frames"] / fps == pytest.approx(12.0, abs=1.0)
    assert client.get(f"/api/projects/{pid}/audio").content != old_audio

    # Manual edits stay on their photo, and still fit the (shorter) shots
    shots = proj["timeline"]["shots"]
    i = next(i for i, s in enumerate(shots) if s["asset"] == shot["asset"])
    assert shots[i]["motion"]["locked"] and shots[i]["motion"]["start"] == shots[i]["motion"]["end"]
    trans = shots[i]["transition_in"]
    assert trans["locked"] and trans["type"] == "dissolve"
    lengths = [s["out_frame"] - s["in_frame"] for s in shots]
    assert 0 < trans["frames"] <= 0.45 * min(lengths[i - 1], lengths[i])

    # Undo brings the old song back
    undone = client.post(f"/api/projects/{pid}/undo").json()["project"]
    assert undone["music"][0]["range"] == {"in": 4.0, "out": 20.0}
    assert client.get(f"/api/projects/{pid}/audio").content == old_audio


def test_unusable_song_leaves_the_project_as_it_was(tmp_path: Path) -> None:
    client = TestClient(create_app())
    old = _demo(client)
    pid = old["project"]["project_id"]
    (tmp_path / "bad.mp3").write_bytes(b"not audio")
    for name in ("bad.mp3", "missing.mp3"):
        r = client.post(f"/api/projects/{pid}/song", json={"path": str(tmp_path / name)})
        assert r.status_code == 400
    assert client.get(f"/api/projects/{pid}").json() == old


def test_adding_a_photo_analyzes_only_that_photo(
    tmp_path: Path, analyzed: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(create_app())
    old = _demo(client)
    pid = old["project"]["project_id"]
    analyzed.clear()

    def no_music(*_a: Any, **_k: Any) -> None:
        raise AssertionError("adding a photo must not re-analyze the song")

    monkeypatch.setattr(music_mod.MusicAnalyzer, "analyze", no_music)
    # A copy of a project photo under another name: near-duplicate check still sees old photos
    first = old["project"]["asset_order"][0]
    copy = tmp_path / "copy.jpg"
    with Image.open(old["project"]["assets"][first]["path"]) as img:
        img.save(copy, quality=60)

    r = client.post(f"/api/projects/{pid}/assets/add", json={"paths": [str(copy)], "insert_at": 3})
    assert r.status_code == 200, r.text
    new = r.json()
    assert analyzed == ["copy.jpg"]
    aid = new["project"]["asset_order"][3]
    assert new["project"]["assets"][aid]["filename"] == "copy.jpg"
    assert new["analyses"][aid]["quality"]["perceptual_hash"]
    assert {k: v for k, v in new["analyses"].items() if k != aid} == old["analyses"]


def test_undo_of_remove_keeps_the_analysis_and_ids_are_not_reused(
    tmp_path: Path, analyzed: list[str]
) -> None:
    client = TestClient(create_app())
    old = _demo(client)
    pid = old["project"]["project_id"]
    last = old["project"]["asset_order"][-1]
    analyzed.clear()
    removed = client.post(f"/api/projects/{pid}/assets/remove", json={"asset_ids": [last]}).json()
    assert last not in removed["analyses"]

    # Survives save + open, too
    saved = client.post(f"/api/projects/{pid}/save", json={"path": str(tmp_path / "P")}).json()
    opened = client.post("/api/projects/open", json={"path": saved["bundle_path"]}).json()
    pid2 = opened["project"]["project_id"]
    assert client.post(f"/api/projects/{pid2}/undo").json()["analyses"] == old["analyses"]
    assert analyzed == []

    Image.new("RGB", (900, 600), (9, 99, 199)).save(tmp_path / "other.jpg")
    added = client.post(
        f"/api/projects/{pid}/assets/add", json={"paths": [str(tmp_path / "other.jpg")]}
    ).json()
    assert added["project"]["asset_order"][-1] != last
    assert analyzed == ["other.jpg"]
