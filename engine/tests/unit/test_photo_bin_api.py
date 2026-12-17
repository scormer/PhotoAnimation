"""Photo bin editing (muvee Add / Arrange / drag-reorder / Remove) via the API, with re-planning."""

from __future__ import annotations

from fastapi.testclient import TestClient

from beatframe.api.server import create_app


def _shot_for(project: dict, asset_id: str) -> dict:
    return next(s for s in project["timeline"]["shots"] if s["asset"] == asset_id)


def test_reorder_add_remove_arrange_keep_user_edits_on_their_photo() -> None:
    client = TestClient(create_app())
    payload = client.post("/api/projects/demo?profile=fast_dev").json()
    pid = payload["project"]["project_id"]
    order = payload["project"]["asset_order"]
    n = len(order)
    first = payload["project"]["timeline"]["shots"][0]
    pinned_asset = first["asset"]

    # User sets "No motion" on the first photo (locks it)
    client.post(f"/api/projects/{pid}/shots/{first['id']}/motion-mode", json={"mode": "static"})

    # Drag that photo to the end: its locked framing must follow the photo, not stay in slot 1
    new_order = order[1:] + [order[0]]
    res = client.post(f"/api/projects/{pid}/assets/order", json={"order": new_order}).json()
    proj = res["project"]
    assert proj["asset_order"] == new_order
    assert [s["asset"] for s in proj["timeline"]["shots"]] == new_order
    moved = _shot_for(proj, pinned_asset)
    assert moved["id"] == proj["timeline"]["shots"][-1]["id"]
    assert moved["motion"]["locked"] is True
    assert moved["motion"]["start"] == moved["motion"]["end"]
    assert proj["timeline"]["shots"][0]["motion"]["locked"] is False
    assert res["can_undo"] is True

    # Remove two photos -> re-planned with fewer shots
    drop = new_order[:2]
    proj = client.post(f"/api/projects/{pid}/assets/remove", json={"asset_ids": drop}).json()[
        "project"
    ]
    assert len(proj["timeline"]["shots"]) == n - 2
    assert not set(drop) & set(proj["assets"])

    # Removing everything is refused
    r = client.post(f"/api/projects/{pid}/assets/remove", json={"asset_ids": proj["asset_order"]})
    assert r.status_code == 400

    # Undo restores the removed photos
    proj = client.post(f"/api/projects/{pid}/undo").json()["project"]
    assert len(proj["asset_order"]) == n

    # Arrange by filename
    proj = client.post(f"/api/projects/{pid}/assets/arrange", json={"by": "filename"}).json()[
        "project"
    ]
    names = [proj["assets"][a]["filename"].lower() for a in proj["asset_order"]]
    assert names == sorted(names)

    # Adding a photo that is already in the project is a no-op error (dedupe by path)
    existing_path = proj["assets"][proj["asset_order"][0]]["path"]
    r = client.post(f"/api/projects/{pid}/assets/add", json={"paths": [existing_path]})
    assert r.status_code == 400


def test_add_photos_inserts_and_replans(tmp_path) -> None:
    from PIL import Image

    client = TestClient(create_app())
    payload = client.post("/api/projects/demo?profile=fast_dev").json()
    pid = payload["project"]["project_id"]
    n = len(payload["project"]["asset_order"])
    for i in range(2):
        Image.new("RGB", (1600, 1000), (40 * i + 60, 90, 140)).save(tmp_path / f"extra_{i}.jpg")

    res = client.post(
        f"/api/projects/{pid}/assets/add", json={"paths": [str(tmp_path)], "insert_at": 1}
    ).json()
    proj = res["project"]
    assert len(proj["asset_order"]) == n + 2
    inserted = proj["asset_order"][1:3]
    assert {proj["assets"][a]["filename"] for a in inserted} == {"extra_0.jpg", "extra_1.jpg"}
    assert [s["asset"] for s in proj["timeline"]["shots"]][1:3] == inserted
    assert all(a in res["analyses"] for a in inserted)


def test_scan_and_local_thumb(tmp_path) -> None:
    from PIL import Image

    Image.new("RGB", (900, 600), (10, 200, 30)).save(tmp_path / "a.jpg")
    (tmp_path / "notes.txt").write_text("x")
    client = TestClient(create_app())
    paths = client.post("/api/scan-photos", json={"paths": [str(tmp_path)]}).json()["paths"]
    assert [p.split("\\")[-1].split("/")[-1] for p in paths] == ["a.jpg"]
    r = client.get("/api/local-thumb", params={"path": paths[0], "size": 128})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert (
        client.get("/api/local-thumb", params={"path": str(tmp_path / "notes.txt")}).status_code
        == 404
    )


def test_song_range_trim_replans_and_validates() -> None:
    client = TestClient(create_app())
    payload = client.post("/api/projects/demo?profile=fast_dev").json()
    pid = payload["project"]["project_id"]
    full = payload["project"]["timeline"]["total_frames"]
    fps = payload["project"]["output"]["fps"][0] / payload["project"]["output"]["fps"][1]
    proj = client.post(
        f"/api/projects/{pid}/replan", json={"range_in_s": 4.0, "range_out_s": 20.0}
    ).json()["project"]
    assert proj["music"][0]["range"]["in"] == 4.0 and proj["music"][0]["range"]["out"] == 20.0
    assert proj["timeline"]["total_frames"] < full
    assert abs(proj["timeline"]["total_frames"] / fps - 16.0) < 1.0
    bad = client.post(f"/api/projects/{pid}/replan", json={"range_in_s": 10.0, "range_out_s": 12.0})
    assert bad.status_code == 400
