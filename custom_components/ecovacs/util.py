"""Ecovacs util functions."""

from collections.abc import Mapping
from enum import Enum
from math import hypot
import random
import string
from typing import TYPE_CHECKING, Any, cast

from deebot_client.events import Position, PositionsEvent
from deebot_client.rs.map import PositionType

from homeassistant.const import CONF_DEVICE_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import slugify

from .entity import (
    EcovacsCapabilityEntityDescription,
    EcovacsDescriptionEntity,
    EcovacsEntity,
)

if TYPE_CHECKING:
    from .controller import EcovacsController


def get_client_device_id(
    hass: HomeAssistant, self_hosted: bool, config: Mapping[str, Any]
) -> str:
    """Get client device id."""
    if device_id := config.get(CONF_DEVICE_ID):
        return cast(str, device_id)
    if self_hosted:
        return f"HA-{slugify(hass.config.location_name)}"

    return "".join(
        random.choice(string.ascii_uppercase + string.digits) for _ in range(8)
    )


def get_supported_entities(
    controller: EcovacsController,
    entity_class: type[EcovacsDescriptionEntity],
    descriptions: tuple[EcovacsCapabilityEntityDescription, ...],
) -> list[EcovacsEntity]:
    """Return all supported entities for all devices."""
    return [
        entity_class(device, capability, description)
        for device in controller.devices
        for description in descriptions
        if (capability := description.capability_fn(device.capabilities))
    ]


class PositionTracker:
    """Last known position of a device and of its dock, in millimetres.

    An event may hold only one of the two, for example while the other is invalid.
    """

    def __init__(self) -> None:
        """Initialize the tracker."""
        self.device: Position | None = None
        self.dock: Position | None = None

    @callback
    def update(self, event: PositionsEvent) -> None:
        """Take over the positions of an event."""
        for position in event.positions:
            if position.type == PositionType.DEEBOT:
                self.device = position
            elif position.type == PositionType.CHARGER:
                self.dock = position

    @property
    def distance(self) -> float | None:
        """Return the distance between device and dock in a straight line."""
        if self.device is None or self.dock is None:
            return None
        return hypot(self.device.x - self.dock.x, self.device.y - self.dock.y)


@callback
def get_name_key(enum: Enum) -> str:
    """Return the lower case name of the enum."""
    return enum.name.lower()


@callback
def get_options(enum: type[Enum]) -> list[str]:
    """Return the options for the enum."""
    return [get_name_key(option) for option in enum]
