"""Saved desktop configuration → AUTO-MAS bridge request."""

from __future__ import annotations

import io
import json
import sys

import pytest

from msa.automas import bridge_main, normalize_request
from msa.automas_profile import ProfileError, build_profile_request

PRACTICE = {
    "presses": 8,
    "hold_ms": 65,
    "interval_ms": 500,
    "mode": "skills",
    "seconds": 120,
    "reward": "auto",
    "reserve": 0,
    "burst_ms": 650,
    "rounds": 2,
    "tier": 0,
    "cap": 60,
    "refill": False,
    "refill_limit": 1,
}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def android_config(tmp_path):
    serial = "127.0.0.1:16416"
    write_json(
        tmp_path / "settings.json",
        {
            "AutoLaunch": True,
            "TimeoutIndex": 1,
            "Selected": ["enter", "sign", "mail", "gift", "battle", "coffee"],
            "TaskOrder": ["enter", "sign", "mail", "gift", "coffee", "battle"],
            "CloseAfterRun": True,
            "RestartAfterUpdate": False,
            "FastCapture": False,
            "Options": {
                "claim_mail": True,
                "claim_sign": True,
                "events": ["opening"],
                "claim_estate": False,
                "claim_warrant": True,
                "claim_levels": False,
                "warrant_tabs": ["day"],
            },
            "Practice": PRACTICE,
            "Timing": {"page_seconds": 15, "poll_ms": 500, "post_tap_ms": 700},
        },
    )
    write_json(tmp_path / "startup.json", {"Platform": 0, "LastSerial": serial})
    write_json(
        tmp_path / "battle-plans.json",
        {
            serial: {
                "Revision": "0f7d4f3a-58c2-4d08-8c2c-5b3db2e0a111",
                "Enabled": True,
                "Daily": True,
                "Since": "2026-12-23T04:00:00",
                "Goals": [
                    {"Category": "重案回顾", "Name": "X", "Limit": 1, "Marks": []}
                ],
                "AllowWeekly": True,
            }
        },
    )
    write_json(tmp_path / "gift-recipient.json", {serial: "角色甲"})
    write_json(tmp_path / "activity-settings.json", {serial + "|coffee": 40})
    return serial


def test_saved_android_settings_drive_request(tmp_path):
    serial = android_config(tmp_path)
    request = build_profile_request(tmp_path)

    assert request["platform"] == "android"
    assert request["serial"] == serial
    assert request["tasks"] == ["sign", "mail", "gift", "coffee", "battle"]
    assert request["options"]["claim_mail"] is True
    assert request["options"]["warrant_tabs"] == ["day"]
    assert request["timing"] == {
        "page_seconds": 15,
        "poll_ms": 500,
        "post_tap_ms": 700,
    }
    assert request["battle"] == PRACTICE
    assert request["acceptSavedPlan"] is True
    assert request["farmRevision"] == "0f7d4f3a-58c2-4d08-8c2c-5b3db2e0a111"
    assert request["allowWeekly"] is True
    assert request["farmTargets"] is None
    assert request["autoLaunch"] is True
    assert request["closeAfterRun"] is True
    assert request["restartAfterUpdate"] is False
    assert request["fastCapture"] is False
    assert request["timeout"] == 60
    assert request["activities"]["gift"] == {
        "reserve": 0,
        "recipient": "角色甲",
        "count": 3,
        "rarity": "purple",
        "fillDaily": True,
    }
    assert request["activities"]["coffee"] == {
        "reserve": 40,
        "stage": "peak",
        "allowFirst": False,
        "claimReward": True,
        "autoPeak": True,
    }
    engine = normalize_request(request)
    assert engine["op"] == "run"
    assert engine["reportSchedule"] is False
    assert engine["acceptSavedPlan"] is True
    assert engine["tasks"] == ["sign", "mail", "gift", "coffee", "battle"]
    assert engine["intent"] == "fight_auto"
    assert engine["farmRevision"] == "0f7d4f3a-58c2-4d08-8c2c-5b3db2e0a111"


@pytest.mark.parametrize("daily", [[], ["mail"]])
def test_resource_check_is_an_optional_final_step(tmp_path, daily):
    write_json(
        tmp_path / "settings.json",
        {"Selected": [*daily, "resources", "exit"], "AutoLaunch": False, "CloseAfterRun": True},
    )
    write_json(tmp_path / "startup.json", {"LastSerial": "127.0.0.1:16416"})
    engine = normalize_request(build_profile_request(tmp_path))
    assert engine["tasks"] == (daily or ["enter"])
    assert engine["reportSchedule"] is True
    assert engine["autoLaunch"] is False
    assert engine["closeAfterRun"] is True


def test_pc_settings_use_single_legacy_plan_from_another_device(tmp_path):
    write_json(
        tmp_path / "settings.json",
        {"Selected": ["mail", "battle"], "Practice": PRACTICE},
    )
    write_json(tmp_path / "startup.json", {"Platform": 1})
    write_json(
        tmp_path / "battle-plans.json",
        {
            "old-android": {
                "Revision": "rev-1",
                "Enabled": False,
                "AllowWeekly": False,
                "Goals": [],
            }
        },
    )
    request = build_profile_request(tmp_path, pc_serial=lambda: "pc-cn-test")
    assert request["platform"] == "pc"
    assert "serial" not in request
    assert request["tasks"] == ["mail", "battle"]
    assert request["farmRevision"] == "rev-1"
    assert request["allowWeekly"] is False
    assert request["acceptSavedPlan"] is True
    # Defaults from the Settings record.
    assert request["timeout"] == 90
    assert request["autoLaunch"] is True
    assert request["fastCapture"] is True


@pytest.mark.parametrize("platform", [0, 1, 2])
@pytest.mark.parametrize(
    "enabled,consent,allowed",
    [(True, True, True), (False, True, False), (True, False, False), (True, "false", False)],
)
def test_local_plan_controls_revision_and_weekly_authorization(
    tmp_path, platform, enabled, consent, allowed
):
    serial = android_config(tmp_path)
    write_json(tmp_path / "startup.json", {"Platform": platform, "LastSerial": serial})
    path = tmp_path / "battle-plans.json"
    plans = json.loads(path.read_text(encoding="utf-8"))
    revision = "2d195e8d-94c7-47d5-ba3b-c6d121f699fe"
    plans["$local"] = dict(plans[serial], Revision=revision, Enabled=enabled, AllowWeekly=consent)
    write_json(path, plans)
    request = build_profile_request(tmp_path, pc_serial=lambda: "pc-cn-test")
    assert request["farmRevision"] == revision
    assert request["allowWeekly"] is allowed


def test_multiple_legacy_plans_block_only_battle_requests(tmp_path):
    serial = android_config(tmp_path)
    path = tmp_path / "battle-plans.json"
    plans = json.loads(path.read_text(encoding="utf-8"))
    plans["another"] = dict(plans[serial], Revision="another-revision")
    write_json(path, plans)
    with pytest.raises(ProfileError, match="体力计划.*选择"):
        build_profile_request(tmp_path)
    write_json(tmp_path / "settings.json", {"Selected": ["mail"]})
    request = build_profile_request(tmp_path)
    assert request["tasks"] == ["mail"] and "farmRevision" not in request


@pytest.mark.parametrize("saved,expected", [({"emu": ""}, ""), ({}, "灰姑娘")])
def test_gift_current_role_is_distinct_from_no_saved_choice(tmp_path, saved, expected):
    write_json(tmp_path / "settings.json", {"Selected": ["gift"]})
    write_json(tmp_path / "startup.json", {"Platform": 0, "LastSerial": "emu"})
    write_json(tmp_path / "gift-recipient.json", saved)
    request = build_profile_request(tmp_path)
    assert request["activities"]["gift"]["recipient"] == expected


@pytest.mark.parametrize(
    "saved,expected",
    [
        ("favorite", "favorite"),
        ("purple", "purple"),
        ("gold", "gold"),
        ("unknown", "purple"),
        (None, "purple"),
    ],
)
def test_gift_priority_reaches_the_bridge(tmp_path, saved, expected):
    write_json(tmp_path / "settings.json", {"Selected": ["gift"]})
    write_json(tmp_path / "startup.json", {"Platform": 0, "LastSerial": "emulator-5554"})
    write_json(tmp_path / "gift-rarity.json", {"emulator-5554": saved})
    request = normalize_request(build_profile_request(tmp_path))
    assert request["activities"]["gift"]["rarity"] == expected


def test_pc_activities_ignore_last_android_serial(tmp_path):
    write_json(tmp_path / "settings.json", {"Selected": ["gift", "coffee"]})
    write_json(tmp_path / "startup.json", {"Platform": 1, "LastSerial": "emulator-5554"})
    write_json(
        tmp_path / "gift-recipient.json",
        {"emulator-5554": "角色甲", "pc-cn-test": "角色乙"},
    )
    write_json(
        tmp_path / "gift-rarity.json",
        {"emulator-5554": "gold", "pc-cn-test": "favorite"},
    )
    write_json(
        tmp_path / "activity-settings.json",
        {"emulator-5554|coffee": 0, "pc-cn-test|coffee": 40},
    )
    request = build_profile_request(tmp_path, pc_serial=lambda: "pc-cn-test")
    assert request["activities"]["gift"]["recipient"] == "角色乙"
    assert request["activities"]["gift"]["rarity"] == "favorite"
    assert request["activities"]["coffee"]["reserve"] == 40


def test_missing_settings_is_reported(tmp_path):
    with pytest.raises(ProfileError, match="settings.json"):
        build_profile_request(tmp_path)


def test_empty_selection_is_reported(tmp_path):
    write_json(tmp_path / "settings.json", {"Selected": ["enter"]})
    with pytest.raises(ProfileError, match="尚未勾选"):
        build_profile_request(tmp_path)


def test_android_without_saved_serial_is_reported(tmp_path):
    write_json(tmp_path / "settings.json", {"Selected": ["mail"]})
    write_json(tmp_path / "startup.json", {"Platform": 0, "LastSerial": ""})
    with pytest.raises(ProfileError, match="serial"):
        build_profile_request(tmp_path)


def test_broken_json_is_reported(tmp_path):
    (tmp_path / "settings.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ProfileError, match="无法解析"):
        build_profile_request(tmp_path)


def test_old_version_double_reward_becomes_auto(tmp_path):
    serial = "emulator-5554"
    practice = dict(PRACTICE, reward="double")
    write_json(
        tmp_path / "settings.json",
        {"Selected": ["battle"], "Practice": practice},
    )
    write_json(tmp_path / "startup.json", {"Platform": 0, "LastSerial": serial})
    request = build_profile_request(tmp_path)
    assert request["battle"]["reward"] == "auto"


def test_battle_without_practice_is_reported(tmp_path):
    write_json(tmp_path / "settings.json", {"Selected": ["battle"]})
    write_json(
        tmp_path / "startup.json", {"Platform": 0, "LastSerial": "emulator-5554"}
    )
    with pytest.raises(ProfileError, match="自动战斗设置"):
        build_profile_request(tmp_path)


def test_bridge_cli_loads_saved_msa_config(tmp_path, monkeypatch, capsys):
    android_config(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"useMsaConfig": true}'))

    code = bridge_main(
        [
            "--automas-bridge",
            "--request",
            "-",
            "--data",
            str(tmp_path),
            "--print-request",
        ]
    )

    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["op"] == "run"
    assert printed["tasks"] == ["sign", "mail", "gift", "coffee", "battle"]
    assert printed["acceptSavedPlan"] is True
    assert printed["intent"] == "fight_auto"
