"""Clip handlers against Live-object doubles."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livemcp.tools import clips as clip_tools
from remote_script.LiveMCP.handlers import clips as clip_handlers


def make_clip(name, midi=True, looping=True, loop_start=0.0, loop_end=4.0):
    return SimpleNamespace(
        name=name,
        is_midi_clip=midi,
        is_audio_clip=not midi,
        looping=looping,
        loop_start=loop_start,
        loop_end=loop_end,
        length=loop_end - loop_start,
    )


class FakeSlot:
    def __init__(self, clip=None):
        self._clip = clip
        self.has_clip = clip is not None

    @property
    def clip(self):
        if self._clip is None:
            raise AssertionError("clip read on an empty slot")
        return self._clip


def make_surface(tracks, scenes):
    song = SimpleNamespace(
        tracks=[
            SimpleNamespace(name=name, clip_slots=[FakeSlot(c) for c in clips])
            for name, clips in tracks
        ],
        scenes=[SimpleNamespace(name=name) for name in scenes],
    )
    return SimpleNamespace(song=lambda: song)


class FindClipsTests(unittest.TestCase):
    def setUp(self):
        self.surface = make_surface(
            [
                ("Drums", [make_clip("001 - BD SD"), None, make_clip("002 - bd ch")]),
                ("Group", [None, None, None]),
                ("Bass", [None, make_clip("Bass 1", midi=False, loop_start=4.0, loop_end=12.0), None]),
            ],
            ["Intro", ">> Song", ""],
        )

    def find(self, **params):
        return clip_handlers.find_clips(self.surface, params)

    def test_reports_location_type_and_loop(self):
        self.assertEqual(
            self.find(pattern="^Bass")["clips"],
            [
                {
                    "track_index": 2,
                    "track_name": "Bass",
                    "clip_index": 1,
                    "scene_number": 2,
                    "scene_name": ">> Song",
                    "clip_name": "Bass 1",
                    "type": "audio",
                    "length": 8.0,
                    "looping": True,
                    "loop_start": 4.0,
                    "loop_end": 12.0,
                }
            ],
        )

    def test_ignores_case_unless_asked(self):
        pattern = r"^\d{3} - BD"
        self.assertEqual(self.find(pattern=pattern)["match_count"], 2)
        result = self.find(pattern=pattern, case_sensitive=True)
        self.assertEqual([c["scene_number"] for c in result["clips"]], [1])

    def test_limit_cuts_the_list_but_not_the_count(self):
        result = self.find(pattern="", limit=1)
        self.assertEqual(len(result["clips"]), 1)
        self.assertEqual(result["match_count"], 3)
        self.assertTrue(result["truncated"])

    def test_no_match_is_an_empty_list(self):
        result = self.find(pattern="nope")
        self.assertEqual(result["clips"], [])
        self.assertFalse(result["truncated"])

    def test_rejects_bad_input(self):
        with self.assertRaisesRegex(ValueError, "Invalid regular expression"):
            self.find(pattern="(")
        with self.assertRaisesRegex(ValueError, "pattern"):
            self.find()
        with self.assertRaisesRegex(ValueError, "limit"):
            self.find(pattern="a", limit=0)

    def test_tool_sends_the_command(self):
        with mock.patch("livemcp.tools.clips.get_connection") as get_connection:
            get_connection.return_value.send_command.return_value = {"clips": []}
            self.assertEqual(json.loads(clip_tools.find_clips("x")), {"clips": []})
            get_connection.return_value.send_command.assert_called_once_with(
                "find_clips", {"pattern": "x", "case_sensitive": False, "limit": 200}
            )


class NoteClip:
    """A MIDI clip that returns notes starting in the requested range, as Live does."""

    name = "notes"

    def __init__(self, starts, loop_start, loop_end, looping=True):
        self._starts = starts
        self.loop_start = loop_start
        self.loop_end = loop_end
        self.looping = looping
        self.length = loop_end - loop_start

    def get_notes_extended(self, from_pitch, pitch_span, from_time, time_span):
        return [
            SimpleNamespace(
                pitch=36, start_time=start, duration=0.25, velocity=100, mute=False,
                probability=1.0, velocity_deviation=0.0, release_velocity=64,
            )
            for start in self._starts
            if from_time <= start < from_time + time_span
        ]


class NotesInLoopTests(unittest.TestCase):
    HANDLERS = (clip_handlers.get_notes_from_clip, clip_handlers.get_notes_extended)

    def read(self, handler, clip, **params):
        surface = make_surface([("MIDI", [clip])], ["1"])
        result = handler(surface, dict(params, track_index=0, clip_index=0))
        return result, [note["start_time"] for note in result["notes"]]

    def test_default_still_reads_from_zero_and_keeps_its_fields(self):
        clip = NoteClip([0.0, 3.0, 4.0, 7.5, 8.0], loop_start=4.0, loop_end=8.0)
        for handler in self.HANDLERS:
            with self.subTest(handler=handler.__name__):
                result, starts = self.read(handler, clip)
                self.assertEqual(starts, [0.0, 3.0])
                self.assertNotIn("loop_start", result)

    def test_loop_only_reads_the_loop(self):
        clip = NoteClip([0.0, 3.0, 4.0, 7.5, 8.0], loop_start=4.0, loop_end=8.0)
        for handler in self.HANDLERS:
            with self.subTest(handler=handler.__name__):
                result, starts = self.read(handler, clip, loop_only=True)
                self.assertEqual(starts, [4.0, 7.5])
                self.assertEqual((result["loop_start"], result["loop_end"]), (4.0, 8.0))
                self.assertTrue(result["looping"])

    def test_loop_only_accepts_a_negative_start(self):
        clip = NoteClip([-1.0, 0.0, 3.5], loop_start=-1.0, loop_end=3.0, looping=False)
        for handler in self.HANDLERS:
            with self.subTest(handler=handler.__name__):
                result, starts = self.read(handler, clip, loop_only=True)
                self.assertEqual(starts, [-1.0, 0.0])
                self.assertFalse(result["looping"])

    def test_tools_send_the_option_only_when_set(self):
        for name in ("get_notes_from_clip", "get_notes_extended"):
            with self.subTest(tool=name), mock.patch(
                "livemcp.tools.clips.get_connection"
            ) as get_connection:
                send = get_connection.return_value.send_command
                send.return_value = {}
                getattr(clip_tools, name)(0, 1)
                getattr(clip_tools, name)(0, 1, loop_only=True)
                base = {"track_index": 0, "clip_index": 1}
                self.assertEqual(
                    send.call_args_list,
                    [mock.call(name, base), mock.call(name, dict(base, loop_only=True))],
                )


if __name__ == "__main__":
    unittest.main()
