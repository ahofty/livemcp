"""Recording tools: capture a track's output into a Session clip slot."""

import json
import os
import time
from typing import Any, Callable

from ..connection import get_connection

POLL_INTERVAL = 0.03
MAX_SECONDS = 600.0
LONGEST_QUANTIZATION_BARS = 8


def _wait_for(condition: Callable[[], Any], timeout: float, description: str) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            raise ValueError("Timed out after {0:.1f}s waiting for {1}".format(timeout, description))
        time.sleep(POLL_INTERVAL)


def _file_is_written(path: str) -> bool:
    return os.path.isfile(path) and os.path.getsize(path) > 4096


def record_track_to_slot(
    source_track_index: int, record_track_index: int, clip_index: int, length: float
) -> str:
    """Record a track's output into an empty audio clip slot, in real time.

    Launches the clip at clip_index on the source track and records that track,
    post mixer, into the same scene of the record track. Blocks until done.
    Returns file_path (the recorded audio on disk), file_ready (false if this
    machine could not see the finished file), and the recorded clip's details.

    Needs a stopped transport, a clip in the source slot, and an empty slot on
    an audio record track. Recording starts at the next launch-quantization
    point after the source clip starts; at 1 bar that is its second bar.
    The file can run slightly longer than length, never shorter.

    Every other track is disarmed while recording and re-armed afterwards. The
    record track keeps its new input (the source track, Post Mixer) and
    monitoring Off, and the recorded clip stays in its slot.

    Args:
        source_track_index: Zero-based index of the track to record.
        record_track_index: Zero-based index of the audio track that records.
        clip_index: Zero-based scene index, used on both tracks.
        length: How much to record, in beats.
    """
    if length <= 0:
        raise ValueError("length must be greater than 0")
    connection = get_connection()

    def send(command: str, **params: Any) -> dict:
        return connection.send_command(command, params)

    def slot_status(track_index: int) -> dict:
        return send("get_clip_slot_status", track_index=track_index, clip_index=clip_index)

    info = send("get_session_info")
    seconds = length * 60.0 / info["tempo"]
    if seconds > MAX_SECONDS:
        raise ValueError(
            "length is {0:.0f}s at the current tempo; the limit is {1:.0f}s".format(
                seconds, MAX_SECONDS
            )
        )
    bar = info["time_signature_numerator"] * 4.0 / info["time_signature_denominator"]
    start_timeout = LONGEST_QUANTIZATION_BARS * bar * 60.0 / info["tempo"] + 5.0

    setup = send(
        "prepare_slot_recording",
        source_track_index=source_track_index,
        record_track_index=record_track_index,
        clip_index=clip_index,
    )

    warnings: list[str] = []
    try:
        send("fire_clip", track_index=source_track_index, clip_index=clip_index)
        _wait_for(
            lambda: slot_status(source_track_index)["is_playing"],
            start_timeout,
            "the source clip to start",
        )
        send("trigger_record")
        _wait_for(
            lambda: slot_status(record_track_index)["is_recording"],
            start_timeout,
            "recording to start",
        )

        # Follow the song position rather than the clock, so tempo changes count.
        end = send("get_song_time")["current_song_time"] + length
        time.sleep(max(0.0, seconds - 0.5))
        _wait_for(
            lambda: send("get_song_time")["current_song_time"] >= end,
            seconds + 5.0,
            "the recording to reach its length",
        )
    finally:
        # Runs after a failure too. A cleanup error must not hide the original
        # one, nor lose a good recording, so it becomes a warning.
        rearm = [(index, True) for index in setup["disarmed_tracks"]]
        rearm.append((record_track_index, setup["record_track_was_armed"]))
        steps: list[tuple[str, dict]] = [
            ("stop_playback", {}),
            ("set_session_record", {"enabled": False}),
        ]
        steps += [("set_track_arm", {"track_index": i, "arm": arm}) for i, arm in rearm]
        for command, params in steps:
            try:
                send(command, **params)
            except (RuntimeError, ConnectionError) as exc:
                warnings.append("{0} {1} failed: {2}".format(command, params, exc))

    _wait_for(
        lambda: not slot_status(record_track_index)["is_recording"], 10.0, "recording to stop"
    )
    clip = send("get_clip_properties", track_index=record_track_index, clip_index=clip_index)
    file_path = clip["file_path"]
    try:
        _wait_for(lambda: _file_is_written(file_path), 10.0, "the audio file")
        file_ready = True
    except ValueError:
        file_ready = False

    result = {
        "file_path": file_path,
        "file_ready": file_ready,
        "source_track_index": source_track_index,
        "record_track_index": record_track_index,
        "clip_index": clip_index,
        "clip_name": clip["name"],
        "requested_length": length,
        "input_routing_type": setup["input_routing_type"],
        "input_routing_channel": setup["input_routing_channel"],
    }
    if warnings:
        result["warnings"] = warnings
    return json.dumps(result)


TOOLS = [
    record_track_to_slot,
]
