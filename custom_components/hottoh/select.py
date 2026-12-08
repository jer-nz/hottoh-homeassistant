"""Fan speeds of a HottoH stove as a list, with the AUTO mode of some stoves."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import HottohCoordinator, HottohData
from .entity import HottohEntity, async_add_stove_entities, async_write

if TYPE_CHECKING:
    from . import HottohConfigEntry

PARALLEL_UPDATES = 1

# option of the AUTO mode (`fan_auto` feature of hottoh_api)
AUTO = "auto"


@dataclass(frozen=True, kw_only=True)
class HottohFanDescription(SelectEntityDescription):
    """Fan the stove lets set."""

    fan: int
    exists_fn: Callable[[HottohData], bool]


def _fan(fan: int) -> HottohFanDescription:
    return HottohFanDescription(
        key=f"fan_{fan}_speed_select",
        translation_key="fan_speed_select",
        translation_placeholders={"fan": str(fan)},
        fan=fan,
        # a fan without maximum cannot be set on this stove
        exists_fn=lambda d: int(d.dat0.get(f"index_fan_{fan}_set_max") or 0) > 0,
    )


FANS = (_fan(1), _fan(2), _fan(3))


def speed_options(data: HottohData, fan: int) -> list[str]:
    """Speeds as shown by hottoh_api: numbered from 0 (or 1 with `fan_speed_from_one`),
    then `auto` with `fan_auto`."""
    maximum = int(data.dat0.get(f"index_fan_{fan}_set_max") or 0)
    offset = 1 if data.features.get("fan_speed_from_one") else 0
    options = [str(value + offset) for value in range(maximum + 1)]
    if maximum > 0 and data.features.get("fan_auto"):
        options.append(AUTO)
    return options


def speed_option(data: HottohData, fan: int, value: int) -> str | None:
    """Option of a fan value, None when outside the options."""
    options = speed_options(data, fan)
    return options[value] if 0 <= value < len(options) else None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HottohConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Creates a list for each fan the stove lets set."""
    coordinator = entry.runtime_data.coordinator
    async_add_stove_entities(
        coordinator, FANS, lambda d: HottohFanSelect(coordinator, d), async_add_entities
    )


class HottohFanSelect(HottohEntity, SelectEntity):
    """Speed of a fan."""

    entity_description: HottohFanDescription

    def __init__(
        self, coordinator: HottohCoordinator, description: HottohFanDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def options(self) -> list[str]:
        """Speeds of this fan."""
        return speed_options(self.coordinator.data, self.entity_description.fan)

    @property
    def current_option(self) -> str | None:
        """Current speed, None when the stove reports a value outside the options (AUTO
        without the `fan_auto` feature)."""
        fan = self.entity_description.fan
        value = self.coordinator.data.dat0.get(f"index_fan_{fan}_set")
        if value is None:
            return None
        return speed_option(self.coordinator.data, fan, int(value))

    async def async_select_option(self, option: str) -> None:
        """Writes the speed."""
        options = self.options
        if option not in options:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": option},
            )
        await async_write(
            self.coordinator,
            self.client.set_fan_speed(
                self.entity_description.fan, options.index(option)
            ),
        )
