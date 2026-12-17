"""Save / open a session as one zipped ``.beatframe`` file (edits, AI analysis, undo history)."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beatframe.api.server import create_app
from beatframe.core.project_bundle import BundleError, load_bundle, save_bundle


def _members(bundle: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(bundle) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _edit_json_member(bundle: Path, name: str, edit) -> None:  # type: ignore[no-untyped-def]
    files = _members(bundle)
    data = json.loads(files[name])
    edit(data)
    files[name] = json.dumps(data).encode("utf-8")
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for n, b in files.items():
            zf.writestr(n, b)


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
    assert bundle.name == "Trip.beatframe" and bundle.is_file() and zipfile.is_zipfile(bundle)
    assert saved["dirty"] is False and saved["project"]["name"] == "Trip"
    assert set(_members(bundle)) == {
        "bundle.json",
        "project.json",
        "analyses.json",
        "history.json.xz",
    }
    assert not list(tmp_path.glob("*.tmp"))  # atomic write leaves nothing behind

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
    loaded = load_bundle(moved / "Trip.beatframe")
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
    first = json.loads(_members(bundle)["project.json"])["asset_order"][0]
    _edit_json_member(
        bundle,
        "project.json",
        lambda d: d["assets"][first].update(path=str(tmp_path / "gone" / "x.jpg")),
    )
    _edit_json_member(
        bundle, "bundle.json", lambda m: m["media"]["photos"][first].update(rel="gone/x.jpg")
    )

    res = client.post("/api/projects/open", json={"path": str(bundle)})
    assert res.status_code == 200
    assert any("not found" in w for w in res.json()["warnings"])


def test_save_refuses_to_clobber_files_that_are_not_projects(tmp_path: Path) -> None:
    client = TestClient(create_app())
    pid, _ = _demo(client)
    folder = tmp_path / "Stuff.beatframe"
    folder.mkdir()
    (folder / "important.txt").write_text("keep me")
    r = client.post(f"/api/projects/{pid}/save", json={"path": str(folder)})
    assert r.status_code == 400
    assert (folder / "important.txt").read_text() == "keep me"

    other = tmp_path / "Notes.beatframe"
    other.write_text("not a project")
    assert client.post(f"/api/projects/{pid}/save", json={"path": str(other)}).status_code == 400
    assert other.read_text() == "not a project"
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
    _edit_json_member(bundle, "bundle.json", lambda m: m.update(format="beatframe.bundle/2"))
    with pytest.raises(BundleError, match="Unsupported"):
        load_bundle(bundle)

    damaged = tmp_path / "Broken.beatframe"
    damaged.write_bytes(b"PK\x03\x04 definitely not a whole zip")
    assert client.post("/api/projects/open", json={"path": str(damaged)}).status_code == 400


def test_projects_saved_as_folders_by_earlier_builds_still_open(tmp_path: Path) -> None:
    client = TestClient(create_app())
    pid, payload = _demo(client)
    zipped = Path(
        client.post(f"/api/projects/{pid}/save", json={"path": str(tmp_path / "Z")}).json()[
            "bundle_path"
        ]
    )
    legacy = tmp_path / "legacy" / "Old.beatframe"
    legacy.mkdir(parents=True)
    with zipfile.ZipFile(zipped) as zf:
        zf.extractall(legacy)

    for path in (legacy, legacy / "project.json"):
        opened = client.post("/api/projects/open", json={"path": str(path)})
        assert opened.status_code == 200, opened.text
        body = opened.json()
        assert body["project"]["timeline"] == payload["project"]["timeline"]
        assert body["warnings"] == []
