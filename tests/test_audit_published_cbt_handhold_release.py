import json
from argparse import Namespace

from scripts import audit_published_cbt_handhold_release as audit_module


class _HeadResponse:
    status_code = 200
    headers = {"Content-Length": "123"}


def test_audit_accepts_incremental_release_item_count(tmp_path, monkeypatch):
    release = tmp_path / "release"
    release.mkdir()
    digest = "a" * 64
    plan_item = {
        "clip_id": "new_clip",
        "character_name": "角色",
        "project_id": "project_1",
        "source_character_id": "source_1",
        "target_character_id": "character_1",
        "sha256": digest,
        "bytes": 123,
    }
    (release / "publication_plan.json").write_text(
        json.dumps({"release_id": "release_1", "item_count": 1, "items": [plan_item]}),
        encoding="utf-8",
    )
    (release / "cbt_binding_manifest.json").write_text(
        json.dumps({"release_id": "release_1", "item_count": 1, "items": [plan_item]}),
        encoding="utf-8",
    )

    query_number = 0

    def fake_mysql_rows(_mysql_config, _sql):
        nonlocal query_number
        query_number += 1
        if query_number == 1:
            return [
                {
                    "id": 1,
                    "character_id": "character_1",
                    "web_path": f"/assets/content/sha256/aa/{digest}.mp4",
                    "oss_url": "https://cdn.example/new.mp4",
                }
            ]
        if query_number == 2:
            return [
                {
                    "source_character_id": "source_1",
                    "target_character_id": "character_1",
                    "source_project_id": "source_project",
                    "active": 1,
                }
            ]
        return [{"count": 60}]

    monkeypatch.setattr(audit_module, "mysql_json_rows", fake_mysql_rows)
    monkeypatch.setattr(audit_module.requests, "head", lambda *args, **kwargs: _HeadResponse())

    result = audit_module.audit(
        Namespace(release_root=release, mysql_config=tmp_path / "mysql.cnf")
    )

    assert result["expected_items"] == 1
    assert result["database_matched"] == 1
    assert result["mapping_matched"] == 1
    assert result["cdn_matched"] == 1
    assert result["rows_outside_release_scope"] == 59
    assert result["failed"] == 0
