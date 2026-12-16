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


if __name__ == "__main__":
    unittest.main()
