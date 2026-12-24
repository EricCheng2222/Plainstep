"""Rebuild the fanout trace from a count of delivered events."""

import json
from pathlib import Path


def pulse_vectors():
    count = 0
    frames = []
    for value in [0, 1, 0, 1, 0, 0, 1, 0] + [1] * 15 + [0]:
        expected = dict(
            front_indicator_is_on=bool(count % 2),
            rear_indicator_is_on=bool(count % 2),
            count=count % 16,
            alarm_is_active=count > 0,
        )
        frames.append(dict(inputs=dict(command_arrives=bool(value)), outputs=expected))
        count += value
    return frames


if __name__ == "__main__":
    path = Path(__file__).with_name("fanout.jsonl")
    path.write_text("".join(json.dumps(row) + "\n" for row in pulse_vectors()), encoding="utf-8")
