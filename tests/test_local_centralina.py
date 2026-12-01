"""Tests for the transport through the boiler-room ESPHome controller."""

import json
from types import SimpleNamespace

import pytest

from custom_components.aguaiot_hubcasale import local_centralina
from custom_components.aguaiot_hubcasale.aguaiot import (
    AguaIOTConnectionError,
    AguaIOTUpdateError,
)
from custom_components.aguaiot_hubcasale.local_centralina import CentralinaAguaIOT


class FakeServices:
    def __init__(self, answers, available=True):
        self.answers = answers  # service name -> list of answers (or a callable)
        self.calls = []
        self.available = available

    def has_service(self, domain, service):
        return self.available and domain == "esphome" and service in self.answers

    async def async_call(
        self, domain, service, data, blocking=False, return_response=False
    ):
        self.calls.append((service, data))
        value = self.answers[service]
        if callable(value):
            return value(data)
        return value.pop(0) if len(value) > 1 else value[0]


def make_transport(answers, available=True):
    hass = SimpleNamespace(services=FakeServices(answers, available))
    transport = CentralinaAguaIOT(
        hass,
        centralina_device="centralina-caldaia",
        api_url="https://example.com",
        customer_code="000000",
        email="e",
        password="p",
        unique_id="u",
    )
    device = SimpleNamespace(name="Casale", id_registers_map="none")
    return transport, transport._device_session(device), hass.services


REGISTRI = {
    "valido": True,
    "collegata": True,
    "eta_s": 4,
    "letture": 7,
    "registri": {"8": 8, "39": 70, "26": 106},
}


@pytest.mark.asyncio
async def test_registers_come_from_the_controller_cache():
    transport, session, services = make_transport(
        {"centralina_caldaia_nobis_registri": [REGISTRI]}
    )
    info = await transport._fetch_device_information_session(session)
    assert info == {8: 8, 39: 70, 26: 106}
    assert services.calls == [("centralina_caldaia_nobis_registri", {})]


@pytest.mark.asyncio
async def test_not_connected_and_stale_readings_are_errors():
    transport, session, _ = make_transport(
        {"centralina_caldaia_nobis_registri": [{**REGISTRI, "collegata": False}]}
    )
    with pytest.raises(AguaIOTConnectionError):
        await transport._fetch_device_information_session(session)
    transport, session, _ = make_transport(
        {"centralina_caldaia_nobis_registri": [{**REGISTRI, "valido": False}]}
    )
    with pytest.raises(AguaIOTUpdateError):
        await transport._fetch_device_information_session(session)


def no_sleep(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(local_centralina.asyncio, "sleep", fake_sleep)
    return slept


@pytest.mark.asyncio
async def test_missing_controller_action_is_a_connection_error(monkeypatch):
    slept = no_sleep(monkeypatch)
    transport, session, _ = make_transport(
        {"centralina_caldaia_nobis_registri": [REGISTRI]}, available=False
    )
    with pytest.raises(AguaIOTConnectionError):
        await transport._fetch_device_information_session(session)
    # at the first use it waited for the controller before giving up
    assert sum(slept) == local_centralina.SERVICE_WAIT


@pytest.mark.asyncio
async def test_first_use_waits_for_the_controller_to_connect(monkeypatch):
    slept = no_sleep(monkeypatch)
    transport, session, services = make_transport(
        {"centralina_caldaia_nobis_registri": [REGISTRI]}, available=False
    )
    checks = {"n": 0}
    real_has_service = services.has_service

    def has_service(domain, service):
        checks["n"] += 1
        services.available = checks["n"] > 3  # the node connects a few seconds later
        return real_has_service(domain, service)

    services.has_service = has_service
    info = await transport._fetch_device_information_session(session)
    assert info == {8: 8, 39: 70, 26: 106}
    assert 0 < sum(slept) < local_centralina.SERVICE_WAIT


@pytest.mark.asyncio
async def test_after_a_success_a_missing_controller_fails_at_once(monkeypatch):
    slept = no_sleep(monkeypatch)
    transport, session, services = make_transport(
        {"centralina_caldaia_nobis_registri": [REGISTRI]}
    )
    await transport._fetch_device_information_session(session)
    services.available = False
    with pytest.raises(AguaIOTConnectionError):
        await transport._fetch_device_information_session(session)
    assert slept == []


@pytest.mark.asyncio
async def test_commands_are_forwarded_without_the_envelope():
    risposta = {"mt": "R", "pl": {"Indexes": [1, 2]}}
    _transport, session, services = make_transport(
        {
            "centralina_caldaia_nobis_comando": [
                {"ok": True, "risposta": json.dumps(risposta)}
            ]
        }
    )
    assert await session.get_buffer_ids() == [1, 2]
    service, data = services.calls[0]
    assert service == "centralina_caldaia_nobis_comando"
    assert json.loads(data["comando"]) == {"Cmd": "GetBufferId"}


@pytest.mark.asyncio
async def test_identity_is_handled_by_the_controller():
    _transport, session, services = make_transport({})
    assert await session.identity() == {"pl": {}}
    assert services.calls == []


@pytest.mark.asyncio
async def test_a_failed_forward_is_a_connection_error():
    _transport, session, _ = make_transport(
        {
            "centralina_caldaia_nobis_comando": [
                {"ok": False, "errore": "caldaia non collegata alla centralina"}
            ]
        }
    )
    with pytest.raises(AguaIOTConnectionError, match="non collegata"):
        await session.get_buffer_ids()


@pytest.mark.asyncio
async def test_after_a_write_the_next_reading_waits_for_a_fresh_one(monkeypatch):
    async def no_sleep(_):
        return None

    monkeypatch.setattr(local_centralina.asyncio, "sleep", no_sleep)
    letture = iter([7, 7, 7, 8])

    def registri(_data):
        return {**REGISTRI, "letture": next(letture)}

    transport, session, services = make_transport(
        {
            "centralina_caldaia_nobis_comando": [
                {"ok": True, "risposta": '{"pl": {}}'}
            ],
            "centralina_caldaia_nobis_registri": registri,
        }
    )
    await session.exchange(
        transport._make_enveloped_command(
            {"Cmd": "RequestWriting", "Items": [8], "Values": [0]}
        )
    )
    await transport._fetch_device_information_session(session)
    names = [c[0] for c in services.calls]
    # one reading right after the write, then readings until the counter moves past it
    assert names == [
        "centralina_caldaia_nobis_comando",
        "centralina_caldaia_nobis_registri",
        "centralina_caldaia_nobis_registri",
        "centralina_caldaia_nobis_registri",
        "centralina_caldaia_nobis_registri",
    ]
    assert transport._letture_alla_scrittura is None
