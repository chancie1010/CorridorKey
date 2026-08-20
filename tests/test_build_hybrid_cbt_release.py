import json

import pytest

from scripts.build_hybrid_cbt_release import load_previous_bindings


def test_previous_binding_can_be_reused_by_formal_character_for_new_clip(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    binding = {
        "character_id": "character_target",
        "web_path": "/assets/content/sha256/aa/" + "a" * 64 + ".mp4",
    }
    (release / "cbt_binding_manifest.json").write_text(
        json.dumps(
            {
                "items": [
                    {
                        "clip_id": "old_clip",
                        "target_character_id": "character_target",
                        "new_binding": binding,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    by_clip, by_character = load_previous_bindings([release])

    assert by_clip["old_clip"] == binding
    assert by_character["character_target"] == binding


def test_conflicting_character_bindings_are_rejected(tmp_path):
    roots = []
    for index, digest in enumerate(("a", "b")):
        release = tmp_path / f"release-{index}"
        release.mkdir()
        (release / "cbt_binding_manifest.json").write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "clip_id": f"clip-{index}",
                            "target_character_id": "character_target",
                            "new_binding": {
                                "character_id": "character_target",
                                "web_path": (
                                    f"/assets/content/sha256/{digest * 2}/"
                                    f"{digest * 64}.mp4"
                                ),
                            },
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        roots.append(release)

    with pytest.raises(RuntimeError, match="conflicting previous bindings"):
        load_previous_bindings(roots)
