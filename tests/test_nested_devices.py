"""Addressing devices inside rack chains with chain_path."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livemcp.tools import devices as device_tools
from remote_script.LiveMCP.handlers import devices as device_handlers


def make_parameter(name, value=0.0):
    return SimpleNamespace(
        name=name, value=value, min=0.0, max=1.0, is_quantized=False, is_enabled=True
    )


def make_device(name, chains=None):
    device = SimpleNamespace(
        name=name,
        class_name=name.replace(" ", ""),
        type=1,
        is_active=True,
        can_have_chains=chains is not None,
        can_have_drum_pads=False,
        parameters=[make_parameter("Device On", 1.0), make_parameter(name + " Amount")],
    )
    if chains is not None:
        device.chains = chains
    return device


def make_chain(name, devices):
    mixer = SimpleNamespace(
        volume=make_parameter("Volume"), panning=make_parameter("Pan"), sends=[]
    )
    return SimpleNamespace(
        name=name, mute=False, solo=False, color_index=0, mixer_device=mixer, devices=devices
    )


class ChainPathTests(unittest.TestCase):
    def setUp(self):
        self.reverb = make_device("Reverb")
        inner = make_device("Inner Rack", [make_chain("FX", [make_device("EQ"), self.reverb])])
        self.operator = make_device("Operator")
        self.rack = make_device(
            "Rack",
            [make_chain("Empty", []), make_chain("Keys", [self.operator, inner])],
        )
        self.track = SimpleNamespace(
            name="Keys", devices=[self.rack, make_device("Limiter")], delete_device=mock.Mock()
        )
        song = SimpleNamespace(tracks=[self.track])
        self.surface = SimpleNamespace(song=lambda: song)

    def call(self, name, **params):
        params = dict({"track_index": 0, "device_index": 0}, **params)
        return getattr(device_handlers, name)(self.surface, params)

    def test_reads_devices_one_and_two_racks_deep(self):
        for path, name in (([1, 0], "Operator"), ([1, 1, 0, 1], "Reverb")):
            for command in ("get_device_parameters", "get_device_display_values"):
                with self.subTest(path=path, command=command):
                    result = self.call(command, chain_path=path)
                    self.assertEqual(result["device_name"], name)
                    self.assertEqual(result["chain_path"], path)

    def test_writes_the_nested_device_only(self):
        result = self.call(
            "set_device_parameter", chain_path=[1, 1, 0, 1], parameter_index=1, value=0.5
        )
        self.assertEqual(self.reverb.parameters[1].value, 0.5)
        self.assertEqual(self.rack.parameters[1].value, 0.0)
        self.assertEqual(result["chain_path"], [1, 1, 0, 1])

    def test_without_a_path_results_are_unchanged(self):
        for params in ({}, {"chain_path": None}, {"chain_path": []}):
            with self.subTest(params=params):
                result = self.call("get_device_parameters", **params)
                self.assertEqual(result["device_name"], "Rack")
                self.assertNotIn("chain_path", result)

    def test_rack_chains_list_devices_with_a_usable_path(self):
        chains = self.call("get_rack_chains")["chains"]
        self.assertEqual(chains[0]["devices"], [])
        self.assertEqual([d["name"] for d in chains[1]["devices"]], ["Operator", "Inner Rack"])
        inner = chains[1]["devices"][1]
        self.assertTrue(inner["can_have_chains"])

        nested = self.call("get_rack_chains", chain_path=inner["chain_path"])
        reverb = nested["chains"][0]["devices"][1]
        self.assertEqual(reverb["chain_path"], [1, 1, 0, 1])
        self.assertEqual(
            self.call("get_device_parameters", chain_path=reverb["chain_path"])["device_name"],
            "Reverb",
        )

    def test_bad_paths_are_rejected(self):
        cases = {
            "must be even": [1],
            "Chain index 2 out of range": [2, 0],
            "Chain index -1 out of range": [-1, 0],
            "Device index 0 out of range": [0, 0],
            "'Operator' at chain_path \\[1, 0\\] does not support chains": [1, 0, 0, 0],
            "must be a list": "1,0",
        }
        for message, path in cases.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, message):
                self.call("get_device_parameters", chain_path=path)

    def test_commands_that_ignore_nesting_refuse_a_path(self):
        """Otherwise delete_device would delete the whole rack."""
        for command in ("delete_device", "enable_device", "move_device"):
            with self.subTest(command=command):
                with self.assertRaisesRegex(ValueError, "not supported"):
                    self.call(command, chain_path=[1, 0], enabled=False, new_index=1)
        self.track.delete_device.assert_not_called()

    def test_tools_send_the_path_only_when_given(self):
        base = {"track_index": 0, "device_index": 2}
        with mock.patch("livemcp.tools.devices.get_connection") as get_connection:
            send = get_connection.return_value.send_command
            send.return_value = {}
            for name in ("get_device_parameters", "get_device_display_values", "get_rack_chains"):
                getattr(device_tools, name)(0, 2)
                send.assert_called_with(name, base)
                getattr(device_tools, name)(0, 2, chain_path=[1, 0])
                send.assert_called_with(name, dict(base, chain_path=[1, 0]))
            device_tools.set_device_parameter(0, 2, 3, 0.5, chain_path=[1, 0])
            send.assert_called_with(
                "set_device_parameter",
                dict(base, chain_path=[1, 0], parameter_index=3, value=0.5),
            )


if __name__ == "__main__":
    unittest.main()
