"""Save / open a session as a ``.beatframe`` project folder (edits, AI analysis, undo history)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beatframe.api.server import create_app
from beatframe.core.project_bundle import BundleError, load_bundle, save_bundle


def _demo(client: TestClient) -> tuple[str, dict]:
    payload = client.post("/api/projects/demo?profile=fast_dev").json()
    return payload["project"]["project_id"], payload


def test_save_open_round_trip_keeps_edits_analysis_and_history(tmp_path: Path) -> None:
    client = TestClient(create_app())
    pid, payload = _demo(client)
    assert payload["dirty"] is True and payload["bundle_path"] is None

    first = payload["project"]["timeline"]["shots"][0]
    client.post(f"/api/projects/{pid}/shots/{first['id']}/motion-mode", json={"mode": "static"})
    edited = client.post(f"/api/projects/{pid}/replan", json={"pace": "energetic"}).json()

    saved = client.post(f"/api/projects/{pid}/save", json={"path": str(tmp_path / "Trip")})
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    bundle = Path(saved["bundle_path"])
    assert bundle.name == "Trip.beatframe"
    assert saved["dirty"] is False and saved["project"]["name"] == "Trip"
    for f in ("bundle.json", "project.json", "analyses.json", "history.json.xz"):
        assert (bundle / f).is_file(), f

    opened = client.post("/api/projects/open", json={"path": str(bundle)}).json()
    assert opened["dirty"] is False and opened["warnings"] == []
    proj, ref = opened["project"], edited["project"]
    assert proj["project_id"] != pid
    assert proj["timeline"]["shots"] == ref["timeline"]["shots"]  # no re-plan on open
    assert proj["style"]["pace"] == "energetic"
    assert proj["music_map"] == ref["music_map"]
    assert opened["analyses"] == edited["analyses"]  # faces/saliency come back without models
    assert proj["timeline"]["shots"][0]["motion"]["locked"] is True

    # Undo history survived and works against the new session id
    assert opened["can_undo"] is True
    new_pid = proj["project_id"]
    undone = client.post(f"/api/projects/{new_pid}/undo").json()
    assert undone["project"]["project_id"] == new_pid
    assert undone["project"]["style"]["pace"] != "energetic"
    assert undone["dirty"] is True
    # Redo back to the saved state => clean again
    assert client.post(f"/api/projects/{new_pid}/redo").json()["dirty"] is False

    # Plain "Save" (no path) writes in place
    client.post(f"/api/projects/{new_pid}/undo")
    again = client.post(f"/api/projects/{new_pid}/save").json()
    assert again["bundle_path"] == str(bundle) and again["dirty"] is False


def test_open_relinks_media_moved_together_with_the_project(tmp_path: Path) -> None:
    client = TestClient(create_app())
    _, payload = _demo(client)
    proj = payload["project"]

    # A self-contained trip folder: photos + song + project side by side
    trip = tmp_path / "trip"
    (trip / "photos").mkdir(parents=True)
    for aid, a in proj["assets"].items():
        dst = trip / "photos" / a["filename"]
        shutil.copy2(a["path"], dst)
        proj["assets"][aid]["path"] = str(dst)
    song = trip / Path(proj["music"][0]["src"]).name
    shutil.copy2(proj["music"][0]["src"], song)
    proj["music"][0]["src"] = str(song)
    pid = proj["project_id"]
    from beatframe.core.config import PipelineConfig
    from beatframe.schema.project import ProjectDocument
    from beatframe.schema.vision import ImageAnalysis

    doc = ProjectDocument.model_validate(proj)
    analyses = {k: ImageAnalysis.model_validate(v) for k, v in payload["analyses"].items()}
    save_bundle(trip / "Trip", doc, analyses, PipelineConfig.model_validate(doc.pipeline_config))

    moved = tmp_path / "elsewhere" / "trip"
    shutil.move(str(trip), str(moved))
    loaded = load_bundle(moved / "Trip.beatframe" / "project.json")  # a file inside works too
    assert loaded.missing_media == []
    assert len(loaded.relinked_media) == len(doc.assets) + 1
    assert all(Path(a.path).is_relative_to(moved) for a in loaded.project.assets.values())
    assert Path(loaded.project.music[0].src) == moved / song.name
    assert pid  # session-independent


def test_open_reports_missing_media_but_still_opens(tmp_path: Path) -> None:
    client = TestClient(create_app())
    pid, _ = _demo(client)
    bundle = Path(
        client.post(f"/api/projects/{pid}/save", json={"path": str(tmp_path / "P")}).json()[
            "bundle_path"
        ]
    )
    doc = json.loads((bundle / "project.json").read_text(encoding="utf-8"))
    first = doc["asset_order"][0]
    doc["assets"][first]["path"] = str(tmp_path / "gone" / "x.jpg")
    (bundle / "project.json").write_text(json.dumps(doc), encoding="utf-8")
    man = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
    man["media"]["photos"][first]["rel"] = "gone/x.jpg"
    (bundle / "bundle.json").write_text(json.dumps(man), encoding="utf-8")

    res = client.post("/api/projects/open", json={"path": str(bundle)})
    assert res.status_code == 200
    assert any("not found" in w for w in res.json()["warnings"])


def test_save_refuses_to_clobber_a_non_project_folder(tmp_path: Path) -> None:
    client = TestClient(create_app())
    pid, _ = _demo(client)
    target = tmp_path / "Stuff.beatframe"
    target.mkdir()
    (target / "important.txt").write_text("keep me")
    r = client.post(f"/api/projects/{pid}/save", json={"path": str(target)})
    assert r.status_code == 400
    assert (target / "important.txt").read_text() == "keep me"
    # Save in place without ever choosing a path is refused too
    assert client.post(f"/api/projects/{pid}/save").status_code == 400


def test_open_rejects_non_project_and_future_format(tmp_path: Path) -> None:
    with pytest.raises(BundleError):
        load_bundle(tmp_path)
    client = TestClient(create_app())
    assert client.post("/api/projects/open", json={"path": str(tmp_path)}).status_code == 400

    pid, _ = _demo(client)
    bundle = Path(
        client.post(f"/api/projects/{pid}/save", json={"path": str(tmp_path / "F")}).json()[
            "bundle_path"
        ]
    )
    man = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
    man["format"] = "beatframe.bundle/2"
    (bundle / "bundle.json").write_text(json.dumps(man), encoding="utf-8")
    with pytest.raises(BundleError, match="Unsupported"):
        load_bundle(bundle)
