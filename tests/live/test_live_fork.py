"""Opt-in tests that write to Live, locked to one dedicated test set.

See README.md in this directory. Nothing here runs unless the open set is the
one named by LIVEMCP_TEST_SET.
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from livemcp import connection as connection_module
from livemcp.tools import clips as clip_tools
from livemcp.tools import recording as recording_tools


pytestmark = pytest.mark.live_bridge


@pytest.fixture(scope="module")
def live():
    """Return a command sender, after proving that the test set is the open one."""
    if os.environ.get("LIVEMCP_RUN_LIVE_TESTS") != "1":
        pytest.skip("set LIVEMCP_RUN_LIVE_TESTS=1 to exercise a running Ableton bridge")
    expected = os.environ.get("LIVEMCP_TEST_SET")
    if not expected:
        pytest.fail("set LIVEMCP_TEST_SET to the .als these tests may modify")

    connection = connection_module.get_connection()
    opened = connection.send_command("get_session_metadata", {}).get("file_path")
    if not opened or os.path.realpath(opened) != os.path.realpath(expected):
        pytest.fail("refusing to run: the open set is {0!r}, not LIVEMCP_TEST_SET".format(opened))
    if connection.send_command("get_session_info", {})["is_playing"]:
        pytest.fail("refusing to run: stop the transport first")

    def send(command, **params):
        return connection.send_command(command, params)

    yield send
    connection.disconnect()


@pytest.fixture
def midi_track(live):
    """Append a MIDI track and delete it afterwards."""
    live("create_midi_track", index=-1)
    index = live("get_session_info")["track_count"] - 1
    live("set_track_name", track_index=index, name="livemcp-test")
    yield index
    assert live("get_track_info", track_index=index)["name"] == "livemcp-test"
    live("delete_track", track_index=index)


def test_envelope_step_holds_the_requested_value(live, midi_track):
    """The 1.2.8 bug: value was sent as the step length."""
    live("load_browser_item", track_index=midi_track, item_uri="instruments/Operator")
    live("create_clip", track_index=midi_track, clip_index=0, length=4.0)
    parameters = live("get_device_parameters", track_index=midi_track, device_index=0)["parameters"]
    parameter = next(p for p in parameters if p["name"] == "Filter Freq")
    target = dict(track_index=midi_track, clip_index=0, device_index=0, param_index=parameter["index"])

    live("insert_clip_envelope_step", time=1.0, value=0.25, length=1.0, **target)

    samples = live("get_clip_envelope", num_steps=16, **target)["samples"]
    inside = [s["value"] for s in samples if 1.0 < s["time"] < 2.0]
    assert inside and all(value == pytest.approx(0.25, abs=0.01) for value in inside)


def test_find_clips_locates_a_clip_by_name(live, midi_track):
    live("create_clip", track_index=midi_track, clip_index=1, length=8.0)
    live("set_clip_name", track_index=midi_track, clip_index=1, name="999 - livemcp find")

    found = json.loads(clip_tools.find_clips(r"^999 - LIVEMCP"))

    assert found["match_count"] == 1
    clip = found["clips"][0]
    assert (clip["track_index"], clip["clip_index"], clip["scene_number"]) == (midi_track, 1, 2)
    assert (clip["type"], clip["length"]) == ("midi", 8.0)


def test_loop_only_reads_the_notes_inside_the_loop(live, midi_track):
    slot = dict(track_index=midi_track, clip_index=0)
    live("create_clip", length=8.0, **slot)
    notes = [{"pitch": 60, "start_time": t, "duration": 0.5} for t in (0.0, 3.5, 4.0, 7.5)]
    live("add_notes_extended", notes=notes, **slot)
    live("set_clip_loop", loop_start=4.0, loop_end=8.0, **slot)

    for command in ("get_notes_from_clip", "get_notes_extended"):
        default = live(command, **slot)["notes"]
        looped = live(command, loop_only=True, **slot)["notes"]
        assert sorted(n["start_time"] for n in default) == [0.0, 3.5]
        assert sorted(n["start_time"] for n in looped) == [4.0, 7.5]


def test_chain_path_reads_and_writes_a_nested_device(live, midi_track):
    # Drum Rack kits ship with Live, and every
    # pad in them is a chain with at least one device.
    live("load_browser_item", track_index=midi_track, item_uri="drums/606 Core Kit.adg")
    rack = dict(track_index=midi_track, device_index=0)
    nested = live("get_rack_chains", **rack)["chains"][0]["devices"][0]

    target = dict(rack, chain_path=nested["chain_path"])
    device = live("get_device_parameters", **target)
    assert device["device_name"] == nested["name"]
    parameter = next(p for p in device["parameters"][1:] if not p["is_quantized"])
    value = (parameter["min"] + parameter["max"]) / 2

    live("set_device_parameter", parameter_index=parameter["index"], value=value, **target)

    after = live("get_device_parameters", **target)["parameters"][parameter["index"]]
    assert after["value"] == pytest.approx(value, rel=0.01)


def test_record_track_to_slot_captures_audible_audio(live, midi_track):
    """Records Operator, with the MIDI track armed as loading a device leaves it."""
    live("load_browser_item", track_index=midi_track, item_uri="instruments/Operator")
    live("create_clip", track_index=midi_track, clip_index=0, length=4.0)
    notes = [{"pitch": 60, "start_time": t, "duration": 0.9} for t in (0.0, 1.0, 2.0, 3.0)]
    live("add_notes_extended", track_index=midi_track, clip_index=0, notes=notes)
    live("set_track_arm", track_index=midi_track, arm=True)
    live("create_audio_track", index=-1)
    audio_track = midi_track + 1
    try:
        result = json.loads(
            recording_tools.record_track_to_slot(midi_track, audio_track, 0, length=4.0)
        )

        assert result["file_ready"], result
        assert "warnings" not in result
        assert result["input_routing_channel"] == "Post Mixer"
        data = Path(result["file_path"]).read_bytes()
        # Digital silence would be almost entirely zero bytes.
        assert data.count(0) < len(data) / 2
        assert live("get_track_info", track_index=midi_track)["arm"] is True
        assert live("get_track_info", track_index=audio_track)["arm"] is False
        assert not live("get_session_info")["is_playing"]
    finally:
        live("delete_track", track_index=audio_track)
