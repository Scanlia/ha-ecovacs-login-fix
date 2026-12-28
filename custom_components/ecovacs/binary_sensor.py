"""Binary sensor module."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import override

from deebot_client.capabilities import CapabilityEvent
from deebot_client.device import Device
from deebot_client.events import Event, PositionsEvent, StateEvent
from deebot_client.events.water_info import MopAttachedEvent
from deebot_client.models import State
from sucks import VacBot

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .controller import EcovacsConfigEntry
from .entity import (
    EcovacsCapabilityEntityDescription,
    EcovacsDescriptionEntity,
    EcovacsEntity,
    EcovacsLegacyEntity,
)
from .util import PositionTracker, get_supported_entities

# The way to the dock counts as blocked when the device does not come closer by
# RETURN_MIN_PROGRESS (mm) within RETURN_TIMEOUT (seconds)
RETURN_TIMEOUT = 180
RETURN_MIN_PROGRESS = 1000
# The position is asked for once, this many seconds before the time is up. A
# device that does not move does not report anything by itself.
RETURN_CONFIRM = 10


@dataclass(kw_only=True, frozen=True)
class EcovacsBinarySensorEntityDescription[EventT: Event](
    BinarySensorEntityDescription,
    EcovacsCapabilityEntityDescription,
):
    """Class describing Deebot binary sensor entity."""

    value_fn: Callable[[EventT], bool | None]


ENTITY_DESCRIPTIONS: tuple[EcovacsBinarySensorEntityDescription, ...] = (
    EcovacsBinarySensorEntityDescription[MopAttachedEvent](
        capability_fn=lambda caps: caps.water.mop_attached if caps.water else None,
        value_fn=lambda e: e.value,
        key="water_mop_attached",
        translation_key="water_mop_attached",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: EcovacsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for passed config_entry in HA."""
    controller = config_entry.runtime_data

    async_add_entities(
        get_supported_entities(
            config_entry.runtime_data, EcovacsBinarySensor, ENTITY_DESCRIPTIONS
        )
    )
    async_add_entities(
        EcovacsDockUnreachableBinarySensor(device)
        for device in controller.devices
        if device.capabilities.map
    )

    legacy_entities = []
    for device in controller.legacy_devices:
        if not controller.legacy_entity_is_added(device, "battery_charging"):
            controller.add_legacy_entity(device, "battery_charging")
            legacy_entities.append(EcovacsLegacyBatteryChargingSensor(device))

    if legacy_entities:
        async_add_entities(legacy_entities)


class EcovacsBinarySensor[EventT: Event](
    EcovacsDescriptionEntity[CapabilityEvent[EventT]],
    BinarySensorEntity,
):
    """Ecovacs binary sensor."""

    entity_description: EcovacsBinarySensorEntityDescription

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_event(event: EventT) -> None:
            self._attr_is_on = self.entity_description.value_fn(event)
            self.async_write_ha_state()

        self._subscribe(self._capability.event, on_event)


class EcovacsDockUnreachableBinarySensor(
    EcovacsEntity[CapabilityEvent[StateEvent]],
    BinarySensorEntity,
):
    """On while the device tries to return but does not get closer to its dock."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    entity_description: BinarySensorEntityDescription = BinarySensorEntityDescription(
        key="dock_unreachable",
        translation_key="dock_unreachable",
        entity_category=EntityCategory.DIAGNOSTIC,
    )

    def __init__(self, device: Device) -> None:
        """Initialize the entity."""
        super().__init__(device, device.capabilities.state)
        self._tracker = PositionTracker()
        self._returning = False
        self._closest: float | None = None
        self._cancel_timer: CALLBACK_TYPE | None = None

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        await super().async_added_to_hass()

        async def on_state(event: StateEvent) -> None:
            if event.state == State.RETURNING:
                if not self._returning:
                    self._returning = True
                    self._closest = self._tracker.distance
                    self._start_timer()
            elif event.state != State.IDLE or not self._returning:
                # A device that gives up on its way becomes idle: keep watching
                self._returning = False
                self._stop_timer()

            if self._attr_is_on is None or event.state in (
                State.CLEANING,
                State.DOCKED,
            ):
                self._attr_is_on = False
            self.async_write_ha_state()

        async def on_position(event: PositionsEvent) -> None:
            self._tracker.update(event)
            if not self._returning or (distance := self._tracker.distance) is None:
                return
            if self._closest is None:
                self._closest = distance
            elif distance <= self._closest - RETURN_MIN_PROGRESS:
                self._closest = distance
                self._start_timer()
                if self._attr_is_on:
                    self._attr_is_on = False
                    self.async_write_ha_state()

        self._subscribe(PositionsEvent, on_position)
        self._subscribe(self._capability.event, on_state)

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Stop the timer."""
        await super().async_will_remove_from_hass()
        self._stop_timer()

    @callback
    def _stop_timer(self) -> None:
        """Stop the timer."""
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _start_timer(self) -> None:
        """Start to wait for progress."""
        self._stop_timer()
        self._cancel_timer = async_call_later(
            self.hass, RETURN_TIMEOUT - RETURN_CONFIRM, self._confirm
        )

    @callback
    def _confirm(self, _: datetime) -> None:
        """Ask for the position before the time is up."""
        self._device.events.request_refresh(PositionsEvent)
        self._cancel_timer = async_call_later(self.hass, RETURN_CONFIRM, self._time_up)

    @callback
    def _time_up(self, _: datetime) -> None:
        """Report the problem, unless nothing is known about the way."""
        self._cancel_timer = None
        if not self.available or self._closest is None:
            self._start_timer()
            return
        self._attr_is_on = True
        self.async_write_ha_state()


class EcovacsLegacyBatteryChargingSensor(EcovacsLegacyEntity, BinarySensorEntity):
    """Legacy battery charging sensor."""

    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        device: VacBot,
    ) -> None:
        """Initialize the entity."""
        super().__init__(device)
        self._attr_unique_id = f"{device.vacuum['did']}_battery_charging"

    @override
    async def async_added_to_hass(self) -> None:
        """Set up the event listeners now that hass is ready."""
        self._event_listeners.append(
            self.device.statusEvents.subscribe(
                lambda _: self.schedule_update_ha_state()
            )
        )

    @property
    @override
    def is_on(self) -> bool | None:
        """Return true if the binary sensor is on."""
        if self.device.charge_status is None:
            return None
        return bool(self.device.is_charging)
