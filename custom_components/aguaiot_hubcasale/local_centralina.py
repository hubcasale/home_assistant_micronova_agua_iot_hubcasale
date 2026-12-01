"""Transport "tramite la centralina": the stove is read by an ESPHome node over Bluetooth.

The ESPHome node (the boiler-room controller) keeps its own Bluetooth session with the Micronova
T009/Navel module and exposes two API actions with a response:

* ``<device>_nobis_registri``: the last register values it read (no extra Bluetooth traffic);
* ``<device>_nobis_comando``: forwards one Micronova command (the JSON ``pl``) and returns the module's answer.

Everything else (register map, overrides, writes, EEPROM limits) is the Bluetooth transport: only the
session is replaced, so the entities, their ids and their history do not change when switching mode.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Self

from homeassistant.exceptions import HomeAssistantError

from .aguaiot import AguaIOTConnectionError, AguaIOTError, AguaIOTUpdateError, Device
from .local_ble import LocalBleAguaIOT

_LOGGER = logging.getLogger(__name__)

DEFAULT_CENTRALINA_DEVICE = "centralina_caldaia"
ESPHOME_DOMAIN = "esphome"
CALL_TIMEOUT = 45
# after a write the controller re-reads the stove: wait for that reading before trusting the cache
FRESH_AFTER_WRITE_WAIT = 12
# at Home Assistant start the ESPHome node may connect after this integration: wait for its actions
SERVICE_WAIT = 60
SERVICE_POLL = 2


class CentralinaAguaIOT(LocalBleAguaIOT):
    """Micronova stove reached through the boiler-room ESPHome controller."""

    _link_label = "Link through the controller"
    _link_failed_hint = (
        "Check that the ESPHome controller is online and connected to the stove "
        "(its 'Bluetooth diretto' switch)."
    )

    def __init__(
        self, hass, *, centralina_device: str = DEFAULT_CENTRALINA_DEVICE, **kwargs
    ) -> None:
        super().__init__(hass=hass, **kwargs)
        self.centralina_device = (
            (centralina_device or DEFAULT_CENTRALINA_DEVICE).strip().replace("-", "_")
        )
        self._letture_alla_scrittura: int | None = None
        self._ora_scrittura = 0.0
        self._service_seen = False

    def _service(self, action: str) -> str:
        return f"{self.centralina_device}_{action}"

    async def _call(
        self, action: str, data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        service = self._service(action)
        if not self._service_seen:
            # first use (Home Assistant starting): give the ESPHome node time to connect
            waited = 0
            while waited < SERVICE_WAIT and not self.hass.services.has_service(
                ESPHOME_DOMAIN, service
            ):
                await asyncio.sleep(SERVICE_POLL)
                waited += SERVICE_POLL
            if waited:
                _LOGGER.debug("Waited %s s for esphome.%s", waited, service)
        if not self.hass.services.has_service(ESPHOME_DOMAIN, service):
            raise AguaIOTConnectionError(
                f"The controller action esphome.{service} is not available: is the ESPHome node "
                f"'{self.centralina_device}' online and added to Home Assistant?"
            )
        try:
            response = await asyncio.wait_for(
                self.hass.services.async_call(
                    ESPHOME_DOMAIN,
                    service,
                    data or {},
                    blocking=True,
                    return_response=True,
                ),
                timeout=CALL_TIMEOUT,
            )
        except TimeoutError as err:
            raise AguaIOTConnectionError(f"No answer from esphome.{service}") from err
        except HomeAssistantError as err:
            raise AguaIOTConnectionError(f"esphome.{service} failed: {err}") from err
        if not isinstance(response, dict):
            raise AguaIOTConnectionError(
                f"Unexpected answer from esphome.{service}: {response!r}"
            )
        self._service_seen = True
        return response

    async def validate_local_connection(self) -> dict[str, Any]:
        result = await super().validate_local_connection()
        result["module_address"] = f"esphome:{self.centralina_device}"
        return result

    async def _fetch_device_information_session(
        self, session: _CentralinaSession
    ) -> dict[int, int]:
        """Registers from the controller cache, plus the override offsets through the tunnel."""
        answer = await self._call("nobis_registri")
        if self._letture_alla_scrittura is not None:
            waited = time.monotonic() - self._ora_scrittura
            while (
                int(answer.get("letture", 0)) <= self._letture_alla_scrittura
                and waited < FRESH_AFTER_WRITE_WAIT
            ):
                await asyncio.sleep(1.5)
                answer = await self._call("nobis_registri")
                waited = time.monotonic() - self._ora_scrittura
            self._letture_alla_scrittura = None
        if not answer.get("collegata"):
            raise AguaIOTConnectionError(
                f"The controller '{self.centralina_device}' is not connected to the stove "
                "(is its 'Bluetooth diretto' switch on?)."
            )
        if not answer.get("valido"):
            raise AguaIOTUpdateError(
                f"The controller '{self.centralina_device}' has no fresh stove reading "
                f"(last one {answer.get('eta_s')} s ago)."
            )
        info: dict[int, int] = {}
        for key, value in (answer.get("registri") or {}).items():
            try:
                info[int(key)] = int(value)
            except (TypeError, ValueError):
                continue
        if not info:
            raise AguaIOTUpdateError(
                f"The controller '{self.centralina_device}' returned no registers."
            )
        await self._read_override_offsets(session, info)
        return info

    def _device_session(self, device: Device) -> _CentralinaSession:
        return _CentralinaSession(self, device)


class _CentralinaSession:
    """Same interface as the Bluetooth session; every exchange goes through the controller."""

    def __init__(self, transport: CentralinaAguaIOT, device: Device) -> None:
        self._transport = transport
        self._device = device

    async def __aenter__(self) -> Self:
        await self._transport._command_lock.acquire()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._transport._command_lock.release()

    @property
    def connected_address(self) -> str | None:
        return f"esphome:{self._transport.centralina_device}"

    @property
    def connected_name(self) -> str | None:
        return self._transport.centralina_device

    async def identity(self) -> dict[str, Any]:
        """The controller authenticates its own Bluetooth session with the module."""
        return {"pl": {}}

    async def get_buffer_ids(self) -> list[int]:
        response = await self.exchange(
            self._transport._make_enveloped_command({"Cmd": "GetBufferId"})
        )
        payload = response.get("pl", {})
        indexes = payload.get("Indexes") or payload.get("indexes") or []
        return [int(idx) for idx in indexes] if isinstance(indexes, list) else []

    async def get_buffer_reading(self, buffer_id: int) -> dict[str, Any]:
        return await self.exchange(
            self._transport._make_enveloped_command(
                {"Cmd": "GetBufferReading", "BufferId": int(buffer_id)}
            )
        )

    async def exchange(self, command: dict[str, Any]) -> dict[str, Any]:
        payload = command.get("pl", {})
        cmd = payload.get("Cmd")
        if cmd == "Identity":
            return await self.identity()
        answer = await self._transport._call(
            "nobis_comando",
            {"comando": json.dumps(payload, separators=(",", ":"), ensure_ascii=False)},
        )
        if not answer.get("ok"):
            raise AguaIOTConnectionError(
                f"The controller could not forward '{cmd}' to '{self._device.name}': {answer.get('errore')}"
            )
        if cmd == "RequestWriting":
            letture = await self._transport._call("nobis_registri")
            self._transport._letture_alla_scrittura = int(letture.get("letture", 0))
            self._transport._ora_scrittura = time.monotonic()
        from .local_ble import _parse_json_response

        try:
            return _parse_json_response(str(answer.get("risposta", "")).encode("utf-8"))
        except AguaIOTError:
            raise
        except Exception as err:
            raise AguaIOTUpdateError(
                f"Unreadable answer forwarded by the controller: {err}"
            ) from err
