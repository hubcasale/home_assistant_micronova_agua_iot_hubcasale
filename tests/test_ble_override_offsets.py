"""Test the Bluetooth read of the override offsets that the buffers do not contain."""

from types import SimpleNamespace

import pytest

from tests.test_write_guard import real_ble_class

NOBIS_MAP_ID = "B2C86BA3-3747-4E71-A1F5-10D1D6390788"


class FakeSession:
    def __init__(self, answer):
        self.answer = answer
        self.sent = []
        self._device = SimpleNamespace(id_registers_map=NOBIS_MAP_ID, name="Polygon")

    async def exchange(self, command):
        self.sent.append(command)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


TRANSPORT = SimpleNamespace(_make_enveloped_command=lambda payload: payload)
read_override_offsets = real_ble_class()._read_override_offsets


@pytest.mark.asyncio
async def test_reads_only_the_offsets_missing_from_the_buffers():
    # nel fork la Nobis ha anche le soglie di riaccensione PRT 86-88 (32922, 32924, 32926)
    session = FakeSession(
        {"pl": {"Items": [32922, 32924, 32926, 33130], "Values": [5, 10, 40, 1]}}
    )
    info = {8: 0, 11: 5}

    await read_override_offsets(TRANSPORT, session, info)

    assert session.sent == [
        {
            "Cmd": "RequestReading",
            "Items": [32922, 32924, 32926, 33130],
            "Masks": [65535] * 4,
            "BitData": [8] * 4,
            "Endianess": ["L"] * 4,
        }
    ]
    assert info == {8: 0, 11: 5, 32922: 5, 32924: 10, 32926: 40, 33130: 1}


@pytest.mark.asyncio
async def test_nothing_to_read_when_the_buffers_have_everything():
    session = FakeSession({"pl": {}})
    info = {8: 0, 32922: 5, 32924: 10, 32926: 40, 33130: 0}

    await read_override_offsets(TRANSPORT, session, info)

    assert session.sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        RuntimeError("link lost"),
        {"pl": {"NackErrCode": 3}},
        {"pl": None},
        {"pl": []},
        {"pl": {"Items": [33130], "Values": ["x"]}},
        "not a dict",
    ],
)
async def test_a_failed_read_leaves_the_update_untouched(answer):
    session = FakeSession(answer)
    info = {8: 5}

    await read_override_offsets(TRANSPORT, session, info)

    assert info == {8: 5}
