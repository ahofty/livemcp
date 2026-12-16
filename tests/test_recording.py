"""record_track_to_slot: the setup handler, and the sequence around it."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livemcp.errors import RemoteCommandError
from livemcp.tools import recording
from remote_script.LiveMCP.handlers import tracks as track_handlers


def named(name, attached=None):
    return SimpleNamespace(display_name=name, attached_object=attached)


class FakeTrack:
    def __init__(self, name, clips=(False,), audio_input=False, arm=False, group=False):
        self.name = name
        self.clip_slots = [SimpleNamespace(has_clip=has_clip) for has_clip in clips]
        self.has_audio_input = audio_input
        self.has_audio_output = True
        self.can_be_armed = not group
        self._arm = arm
        self.current_monitoring_state = 1
        self.available_input_routing_types = []
        self.channels = {}
        self.input_routing_type = named("Ext. In")
        self.input_routing_channel = named("1/2")

    @property
    def available_input_routing_channels(self):
        return self.channels.get(self.input_routing_type.display_name, [])

    @property
    def arm(self):
        if not self.can_be_armed:
            raise RuntimeError("no 'Arm' state")
        return self._arm

    @arm.setter
    def arm(self, value):
        self._arm = value


class PrepareSlotRecordingTests(unittest.TestCase):
    def setUp(self):
        self.group = FakeTrack("Group", group=True, clips=(False, False))
        self.twin = FakeTrack("Synth", clips=(True, True))
        self.source = FakeTrack("Synth", clips=(True, False), arm=True)
        self.record = FakeTrack("Rec", clips=(False, True), audio_input=True)
        self.record.available_input_routing_types = [
            named("Ext. In"), named("2-Synth", self.twin), named("3-Synth", self.source),
        ]
        self.record.channels = {"3-Synth": [named("Pre FX"), named("Post FX"), named("Post Mixer")]}
        self.song = SimpleNamespace(
            tracks=[self.group, self.twin, self.source, self.record],
            scenes=["scene 0", "scene 1"],
            is_playing=False,
            view=SimpleNamespace(selected_scene=None),
        )
        self.surface = SimpleNamespace(song=lambda: self.song)

    def prepare(self, **params):
        params = dict(
            {"source_track_index": 2, "record_track_index": 3, "clip_index": 0}, **params
        )
        return track_handlers.prepare_slot_recording(self.surface, params)

    def test_routes_by_track_object_and_arms_only_the_record_track(self):
        result = self.prepare()
        self.assertEqual(
            result,
            {
                "disarmed_tracks": [2],
                "record_track_was_armed": False,
                "input_routing_type": "3-Synth",
                "input_routing_channel": "Post Mixer",
            },
        )
        self.assertFalse(self.source.arm)
        self.assertTrue(self.record.arm)
        self.assertEqual(self.record.current_monitoring_state, 2)
        self.assertEqual(self.song.view.selected_scene, "scene 0")

    def test_refuses_before_changing_anything(self):
        cases = [
            ("no clip in slot 1", {"clip_index": 1}),
            ("must be different", {"record_track_index": 2}),
            ("not an audio track", {"record_track_index": 1}),
            ("out of range", {"record_track_index": 9}),
            ("out of range", {"clip_index": -1}),
            ("Missing required parameter: clip_index", {"clip_index": None}),
        ]
        for message, params in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.prepare(**params)
        self.source.clip_slots[1].has_clip = True
        with self.assertRaisesRegex(ValueError, "already has a clip"):
            self.prepare(clip_index=1)
        self.song.is_playing = True
        with self.assertRaisesRegex(ValueError, "Stop the transport"):
            self.prepare()
        self.assertTrue(self.source.arm)
        self.assertFalse(self.record.arm)
        self.assertEqual(self.record.input_routing_type.display_name, "Ext. In")

    def test_restores_the_input_when_post_mixer_is_missing(self):
        self.record.channels = {"3-Synth": [named("Post FX")]}
        with self.assertRaisesRegex(ValueError, "no Post Mixer"):
            self.prepare()
        self.assertEqual(self.record.input_routing_type.display_name, "Ext. In")
        self.assertTrue(self.source.arm)

    def test_fails_when_the_source_is_not_an_input(self):
        self.record.available_input_routing_types.pop()
        with self.assertRaisesRegex(ValueError, "not an available input"):
            self.prepare()


class FakeLive:
    """Answers commands on a clock that only sleep() advances, at 120 BPM."""

    BAR = 4.0

    def __init__(self, file_path):
        self.now = 0.0
        self.commands = []
        self.fail = {}
        self.never_records = False
        self.fired_at = None
        self.record_at = None
        self.file_path = file_path

    def sleep(self, seconds):
        self.now += seconds

    @property
    def beat(self):
        return 0.0 if self.fired_at is None else (self.now - self.fired_at) * 2

    def send_command(self, command, params):
        self.commands.append((command, params))
        if command in self.fail:
            raise self.fail[command]
        return getattr(self, "do_" + command, lambda **_: {})(**params)

    def do_get_session_info(self):
        return {"tempo": 120.0, "time_signature_numerator": 4, "time_signature_denominator": 4}

    def do_prepare_slot_recording(self, **_):
        return {
            "disarmed_tracks": [0, 5],
            "record_track_was_armed": False,
            "input_routing_type": "1-Synth",
            "input_routing_channel": "Post Mixer",
        }

    def do_fire_clip(self, **_):
        self.fired_at = self.now

    def do_trigger_record(self):
        if not self.never_records:
            self.record_at = self.BAR

    def do_stop_playback(self):
        self.stopped_beat = self.beat
        self.record_at = None

    def do_get_song_time(self):
        return {"current_song_time": self.beat}

    def do_get_clip_slot_status(self, track_index, clip_index):
        recording = self.record_at is not None and self.beat >= self.record_at
        return {"is_playing": self.fired_at is not None, "is_recording": recording}

    def do_get_clip_properties(self, **_):
        return {"name": "1-Synth", "file_path": self.file_path}

    def names(self):
        polls = ("get_clip_slot_status", "get_song_time")
        return [name for name, _ in self.commands if name not in polls]


class RecordTrackToSlotTests(unittest.TestCase):
    CLEANUP = ["stop_playback", "set_session_record"] + ["set_track_arm"] * 3

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name, "take.aif"))
        Path(self.path).write_bytes(b"\1" * 5000)
        self.live = FakeLive(self.path)
        clock = SimpleNamespace(monotonic=lambda: self.live.now, sleep=self.live.sleep)
        for target, value in (
            ("time", clock),
            ("get_connection", lambda: self.live),
        ):
            patcher = mock.patch("livemcp.tools.recording." + target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, length=8.0):
        return json.loads(recording.record_track_to_slot(0, 3, 2, length))

    def test_sequence_and_result(self):
        result = self.record()
        self.assertEqual(
            self.live.names(),
            ["get_session_info", "prepare_slot_recording", "fire_clip", "trigger_record"]
            + self.CLEANUP
            + ["get_clip_properties"],
        )
        self.assertEqual(result["file_path"], self.path)
        self.assertTrue(result["file_ready"])
        self.assertNotIn("warnings", result)

    def test_records_at_least_the_length_and_little_more(self):
        self.record(length=8.0)
        recorded = self.live.stopped_beat - self.live.BAR
        self.assertGreaterEqual(recorded, 8.0)
        self.assertLess(recorded, 8.25)

    def test_restores_the_arm_states(self):
        self.record()
        arms = [params for name, params in self.live.commands if name == "set_track_arm"]
        self.assertEqual(
            arms,
            [
                {"track_index": 0, "arm": True},
                {"track_index": 5, "arm": True},
                {"track_index": 3, "arm": False},
            ],
        )

    def test_cleans_up_when_recording_never_starts(self):
        self.live.never_records = True
        with self.assertRaisesRegex(ValueError, "waiting for recording to start"):
            self.record()
        self.assertEqual(self.live.names()[-5:], self.CLEANUP)

    def test_cleanup_failure_is_a_warning(self):
        self.live.fail["set_track_arm"] = RemoteCommandError("no track")
        result = self.record()
        self.assertEqual(result["file_path"], self.path)
        self.assertEqual(len(result["warnings"]), 3)

    def test_missing_file_is_reported_not_raised(self):
        Path(self.path).unlink()
        self.assertFalse(self.record()["file_ready"])

    def test_failed_setup_starts_nothing(self):
        self.live.fail["prepare_slot_recording"] = RemoteCommandError("Stop the transport")
        with self.assertRaisesRegex(RemoteCommandError, "Stop the transport"):
            self.record()
        self.assertEqual(self.live.names(), ["get_session_info", "prepare_slot_recording"])

    def test_rejects_bad_lengths_before_setup(self):
        for length in (0, -1, 100000):
            with self.subTest(length=length), self.assertRaisesRegex(ValueError, "length"):
                self.record(length)
        self.assertNotIn("prepare_slot_recording", self.live.names())


if __name__ == "__main__":
    unittest.main()
