"""Button entities for Adjustable Bed integration."""

from __future__ import annotations

import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_HAS_MASSAGE,
    DOMAIN,
)
from .coordinator import AdjustableBedCoordinator
from .entity import AdjustableBedEntity

if TYPE_CHECKING:
    from .beds.base import BedController

_LOGGER = logging.getLogger(__name__)

_MASSAGE_INTENSITY_BUTTON_KEY_MIGRATIONS = (
    ("massage_intensity_1", "massage_intensity_level_1"),
    ("massage_intensity_2", "massage_intensity_level_2"),
    ("massage_intensity_3", "massage_intensity_level_3"),
)


@dataclass(frozen=True, kw_only=True)
class AdjustableBedButtonEntityDescription(ButtonEntityDescription):
    """Describes a Adjustable Bed button entity."""

    press_fn: Callable[[BedController], Coroutine[Any, Any, None]] | None = None
    requires_massage: bool = False
    entity_category: EntityCategory | None = None
    is_coordinator_action: bool = (
        False  # If True, this is a coordinator-level action (connect/disconnect)
    )
    cancel_movement: bool = False  # If True, cancels any running motor command
    # Capability property name to check on controller (e.g., "supports_preset_zero_g")
    required_capability: str | None = None
    # Memory slot number for memory preset/program buttons (1-6). Used to check memory_slot_count.
    memory_slot: int | None = None
    # Whether this is a memory programming button (requires supports_memory_programming)
    is_program_button: bool = False


BUTTON_DESCRIPTIONS: tuple[AdjustableBedButtonEntityDescription, ...] = (
    # Preset buttons
    AdjustableBedButtonEntityDescription(
        key="preset_memory_1",
        translation_key="preset_memory_1",
        icon="mdi:numeric-1-box",
        press_fn=lambda ctrl: ctrl.preset_memory(1),
        cancel_movement=True,
        required_capability="supports_memory_presets",
        memory_slot=1,
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_memory_2",
        translation_key="preset_memory_2",
        icon="mdi:numeric-2-box",
        press_fn=lambda ctrl: ctrl.preset_memory(2),
        cancel_movement=True,
        required_capability="supports_memory_presets",
        memory_slot=2,
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_memory_3",
        translation_key="preset_memory_3",
        icon="mdi:numeric-3-box",
        press_fn=lambda ctrl: ctrl.preset_memory(3),
        cancel_movement=True,
        required_capability="supports_memory_presets",
        memory_slot=3,
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_memory_4",
        translation_key="preset_memory_4",
        icon="mdi:numeric-4-box",
        press_fn=lambda ctrl: ctrl.preset_memory(4),
        cancel_movement=True,
        required_capability="supports_memory_presets",
        memory_slot=4,
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_memory_5",
        translation_key="preset_memory_5",
        icon="mdi:numeric-5-box",
        press_fn=lambda ctrl: ctrl.preset_memory(5),
        cancel_movement=True,
        required_capability="supports_memory_presets",
        memory_slot=5,
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_memory_6",
        translation_key="preset_memory_6",
        icon="mdi:numeric-6-box",
        press_fn=lambda ctrl: ctrl.preset_memory(6),
        cancel_movement=True,
        required_capability="supports_memory_presets",
        memory_slot=6,
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_flat",
        translation_key="preset_flat",
        icon="mdi:bed",
        press_fn=lambda ctrl: ctrl.preset_flat(),
        cancel_movement=True,
        required_capability="supports_preset_flat",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_zero_g",
        translation_key="preset_zero_g",
        icon="mdi:rocket-launch",
        press_fn=lambda ctrl: ctrl.preset_zero_g(),
        cancel_movement=True,
        required_capability="supports_preset_zero_g",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_anti_snore",
        translation_key="preset_anti_snore",
        icon="mdi:sleep-off",
        press_fn=lambda ctrl: ctrl.preset_anti_snore(),
        cancel_movement=True,
        required_capability="supports_preset_anti_snore",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_tv",
        translation_key="preset_tv",
        icon="mdi:television",
        press_fn=lambda ctrl: ctrl.preset_tv(),
        cancel_movement=True,
        required_capability="supports_preset_tv",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_lounge",
        translation_key="preset_lounge",
        icon="mdi:seat-recline-normal",
        press_fn=lambda ctrl: cast(Any, ctrl).preset_lounge(),
        cancel_movement=True,
        required_capability="supports_preset_lounge",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_swing",
        translation_key="preset_swing",
        icon="mdi:bed-clock",
        press_fn=lambda ctrl: cast(Any, ctrl).preset_swing(),
        cancel_movement=True,
        required_capability="supports_preset_swing",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_incline",
        translation_key="preset_incline",
        icon="mdi:angle-acute",
        press_fn=lambda ctrl: cast(Any, ctrl).preset_incline(),
        cancel_movement=True,
        required_capability="supports_preset_incline",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_both_up",
        translation_key="preset_both_up",
        icon="mdi:arrow-up-bold",
        press_fn=lambda ctrl: ctrl.preset_both_up(),
        cancel_movement=True,
        required_capability="supports_preset_both_up",
    ),
    AdjustableBedButtonEntityDescription(
        key="preset_yoga",
        translation_key="preset_yoga",
        icon="mdi:yoga",
        press_fn=lambda ctrl: ctrl.preset_yoga(),
        cancel_movement=True,
        required_capability="supports_preset_yoga",
    ),
    AdjustableBedButtonEntityDescription(
        key="auxiliary_action",
        translation_key="auxiliary_action",
        icon="mdi:gesture-tap-button",
        press_fn=lambda ctrl: cast(Any, ctrl).auxiliary_action(),
        cancel_movement=True,
        required_capability="supports_auxiliary_action",
    ),
    # Program buttons (config category)
    AdjustableBedButtonEntityDescription(
        key="program_memory_1",
        translation_key="program_memory_1",
        icon="mdi:content-save",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.program_memory(1),
        required_capability="supports_memory_presets",
        memory_slot=1,
        is_program_button=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="program_memory_2",
        translation_key="program_memory_2",
        icon="mdi:content-save",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.program_memory(2),
        required_capability="supports_memory_presets",
        memory_slot=2,
        is_program_button=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="program_memory_3",
        translation_key="program_memory_3",
        icon="mdi:content-save",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.program_memory(3),
        required_capability="supports_memory_presets",
        memory_slot=3,
        is_program_button=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="program_memory_4",
        translation_key="program_memory_4",
        icon="mdi:content-save",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.program_memory(4),
        required_capability="supports_memory_presets",
        memory_slot=4,
        is_program_button=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="program_memory_5",
        translation_key="program_memory_5",
        icon="mdi:content-save",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.program_memory(5),
        required_capability="supports_memory_presets",
        memory_slot=5,
        is_program_button=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="program_memory_6",
        translation_key="program_memory_6",
        icon="mdi:content-save",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.program_memory(6),
        required_capability="supports_memory_presets",
        memory_slot=6,
        is_program_button=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="control_mode_press_and_hold",
        translation_key="control_mode_press_and_hold",
        icon="mdi:gesture-tap-hold",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.set_control_mode_press_and_hold(),
        cancel_movement=True,
        required_capability="supports_control_mode_configuration",
    ),
    AdjustableBedButtonEntityDescription(
        key="control_mode_press_and_release",
        translation_key="control_mode_press_and_release",
        icon="mdi:gesture-tap",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda ctrl: ctrl.set_control_mode_press_and_release(),
        cancel_movement=True,
        required_capability="supports_control_mode_configuration",
    ),
    # Stop button
    AdjustableBedButtonEntityDescription(
        key="stop",
        translation_key="stop",
        icon="mdi:stop",
        press_fn=lambda ctrl: ctrl.stop_all(),
        required_capability="supports_stop_all",
    ),
    # Connection control buttons (diagnostic)
    AdjustableBedButtonEntityDescription(
        key="disconnect",
        name=None,
        translation_key="disconnect",
        icon="mdi:bluetooth-off",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_coordinator_action=True,
    ),
    AdjustableBedButtonEntityDescription(
        key="connect",
        name=None,
        translation_key="connect",
        icon="mdi:bluetooth-connect",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_coordinator_action=True,
    ),
    # Massage buttons (only if has_massage)
    AdjustableBedButtonEntityDescription(
        key="massage_all_off",
        translation_key="massage_all_off",
        icon="mdi:vibrate-off",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_off(),
        required_capability="supports_massage_off_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_all_toggle",
        translation_key="massage_all_toggle",
        icon="mdi:vibrate",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_toggle(),
        required_capability="supports_massage_toggle_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_all_up",
        translation_key="massage_all_up",
        icon="mdi:arrow-up-bold",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_intensity_up(),
        required_capability="supports_massage_intensity_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_all_down",
        translation_key="massage_all_down",
        icon="mdi:arrow-down-bold",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_intensity_down(),
        required_capability="supports_massage_intensity_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_head_toggle",
        translation_key="massage_head_toggle",
        icon="mdi:head",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_head_toggle(),
        required_capability="supports_head_massage_toggle_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_head_up",
        translation_key="massage_head_up",
        icon="mdi:arrow-up",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_head_up(),
        required_capability="supports_head_massage_intensity_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_head_down",
        translation_key="massage_head_down",
        icon="mdi:arrow-down",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_head_down(),
        required_capability="supports_head_massage_intensity_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_foot_toggle",
        translation_key="massage_foot_toggle",
        icon="mdi:foot-print",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_foot_toggle(),
        required_capability="supports_foot_massage_toggle_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_foot_up",
        translation_key="massage_foot_up",
        icon="mdi:arrow-up",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_foot_up(),
        required_capability="supports_foot_massage_intensity_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_foot_down",
        translation_key="massage_foot_down",
        icon="mdi:arrow-down",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_foot_down(),
        required_capability="supports_foot_massage_intensity_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_mode_step",
        translation_key="massage_mode_step",
        icon="mdi:format-list-numbered",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_mode_step(),
        required_capability="supports_massage_mode_step_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_wave_next",
        translation_key="massage_wave_next",
        icon="mdi:waveform",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_wave_next(),
        required_capability="supports_massage_wave_direction_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_wave_previous",
        translation_key="massage_wave_previous",
        icon="mdi:waveform",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_wave_previous(),
        required_capability="supports_massage_wave_direction_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_intensity_level_1",
        translation_key="massage_intensity_level_1",
        icon="mdi:numeric-1-circle",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.set_massage_intensity_preset(1),
        required_capability="supports_massage_intensity_preset_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_intensity_level_2",
        translation_key="massage_intensity_level_2",
        icon="mdi:numeric-2-circle",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.set_massage_intensity_preset(2),
        required_capability="supports_massage_intensity_preset_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_intensity_level_3",
        translation_key="massage_intensity_level_3",
        icon="mdi:numeric-3-circle",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.set_massage_intensity_preset(3),
        required_capability="supports_massage_intensity_preset_control",
    ),
    # Circulation massage buttons (only for beds with circulation massage support)
    AdjustableBedButtonEntityDescription(
        key="massage_circulation_full_body",
        translation_key="massage_circulation_full_body",
        icon="mdi:human",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_circulation_full_body(),
        required_capability="supports_circulation_massage",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_circulation_head",
        translation_key="massage_circulation_head",
        icon="mdi:head",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_circulation_head(),
        required_capability="supports_circulation_massage",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_circulation_leg",
        translation_key="massage_circulation_leg",
        icon="mdi:foot-print",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_circulation_leg(),
        required_capability="supports_circulation_massage",
    ),
    AdjustableBedButtonEntityDescription(
        key="massage_circulation_hip",
        translation_key="massage_circulation_hip",
        icon="mdi:human-handsdown",
        requires_massage=True,
        cancel_movement=True,
        press_fn=lambda ctrl: ctrl.massage_circulation_hip(),
        required_capability="supports_circulation_massage",
    ),
    # Light buttons
    AdjustableBedButtonEntityDescription(
        key="toggle_light",
        translation_key="toggle_light",
        icon="mdi:lightbulb",
        press_fn=lambda ctrl: ctrl.lights_toggle(),
        required_capability="supports_light_toggle_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="light_cycle",
        translation_key="light_cycle",
        icon="mdi:lightbulb-multiple",
        press_fn=lambda ctrl: ctrl.lights_on(),
        required_capability="supports_light_cycle",
    ),
    # Light/Sound therapy buttons (KSBT04C / Beautyrest Baselogic)
    AdjustableBedButtonEntityDescription(
        key="toggle_sound",
        translation_key="toggle_sound",
        icon="mdi:volume-high",
        press_fn=lambda ctrl: ctrl.sound_toggle(),
        required_capability="supports_sound_toggle",
    ),
    AdjustableBedButtonEntityDescription(
        key="toggle_light_and_sound",
        translation_key="toggle_light_and_sound",
        icon="mdi:lightbulb-group",
        press_fn=lambda ctrl: ctrl.light_and_sound_toggle(),
        required_capability="supports_therapy_modes",
    ),
    AdjustableBedButtonEntityDescription(
        key="therapy_mode_1",
        translation_key="therapy_mode_1",
        icon="mdi:numeric-1-circle",
        press_fn=lambda ctrl: ctrl.therapy_mode_one(),
        required_capability="supports_therapy_modes",
    ),
    AdjustableBedButtonEntityDescription(
        key="therapy_mode_2",
        translation_key="therapy_mode_2",
        icon="mdi:numeric-2-circle",
        press_fn=lambda ctrl: ctrl.therapy_mode_two(),
        required_capability="supports_therapy_modes",
    ),
    AdjustableBedButtonEntityDescription(
        key="therapy_mode_3",
        translation_key="therapy_mode_3",
        icon="mdi:numeric-3-circle",
        press_fn=lambda ctrl: ctrl.therapy_mode_three(),
        required_capability="supports_therapy_modes",
    ),
    # Utility buttons (Okin split-base sync / handset child lock). Both are
    # long holds, so cancel any running motor command like the other
    # long-running buttons.
    AdjustableBedButtonEntityDescription(
        key="sync_positions",
        translation_key="sync_positions",
        icon="mdi:sync",
        press_fn=lambda ctrl: cast(Any, ctrl).sync_positions(),
        cancel_movement=True,
        required_capability="supports_sync",
    ),
    AdjustableBedButtonEntityDescription(
        key="child_lock_toggle",
        translation_key="child_lock_toggle",
        icon="mdi:lock",
        press_fn=lambda ctrl: cast(Any, ctrl).child_lock_toggle(),
        cancel_movement=True,
        required_capability="supports_child_lock",
    ),
    # Motor movement buttons (for discrete motor control beds)
    AdjustableBedButtonEntityDescription(
        key="head_up",
        translation_key="head_up",
        icon="mdi:arrow-up",
        press_fn=lambda ctrl: ctrl.move_head_up(),
        cancel_movement=True,
        required_capability="has_discrete_motor_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="head_down",
        translation_key="head_down",
        icon="mdi:arrow-down",
        press_fn=lambda ctrl: ctrl.move_head_down(),
        cancel_movement=True,
        required_capability="has_discrete_motor_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="legs_up",
        translation_key="legs_up",
        icon="mdi:arrow-up",
        press_fn=lambda ctrl: ctrl.move_legs_up(),
        cancel_movement=True,
        required_capability="has_discrete_motor_control",
    ),
    AdjustableBedButtonEntityDescription(
        key="legs_down",
        translation_key="legs_down",
        icon="mdi:arrow-down",
        press_fn=lambda ctrl: ctrl.move_legs_down(),
        cancel_movement=True,
        required_capability="has_discrete_motor_control",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Adjustable Bed button entities."""
    coordinator: AdjustableBedCoordinator = hass.data[DOMAIN][entry.entry_id]
    has_massage = entry.data.get(CONF_HAS_MASSAGE, False)
    controller = coordinator.controller
    if controller is not None and controller.auto_enable_massage:
        has_massage = True

    if controller is not None:
        _async_migrate_massage_intensity_button_unique_ids(hass, coordinator)
        _async_remove_stale_button_entities(hass, coordinator, controller, has_massage)

    entities = []
    for description in BUTTON_DESCRIPTIONS:
        if not _should_add_button(description, controller, has_massage):
            continue
        entities.append(AdjustableBedButton(coordinator, description))

    async_add_entities(entities)


def _async_migrate_massage_intensity_button_unique_ids(
    hass: HomeAssistant,
    coordinator: AdjustableBedCoordinator,
) -> None:
    """Restore established intensity IDs while preserving 3.6 entity IDs."""
    registry = er.async_get(hass)
    for old_key, new_key in _MASSAGE_INTENSITY_BUTTON_KEY_MIGRATIONS:
        old_entity_id = registry.async_get_entity_id(
            "button",
            DOMAIN,
            f"{coordinator.address}_{old_key}",
        )
        if old_entity_id is None:
            continue

        new_unique_id = f"{coordinator.address}_{new_key}"
        if registry.async_get_entity_id("button", DOMAIN, new_unique_id) is not None:
            registry.async_remove(old_entity_id)
            continue

        registry.async_update_entity(old_entity_id, new_unique_id=new_unique_id)


def _should_add_button(
    description: AdjustableBedButtonEntityDescription,
    controller: BedController | None,
    has_massage: bool,
) -> bool:
    """Return whether the button should be exposed for the current controller."""
    if description.requires_massage and not has_massage:
        return False

    # Hide the manual Disconnect for beds that can't recover from it — e.g. LP
    # Comfort Connect only accepts a connection while in pairing mode. Beds that
    # stay connected but CAN reconnect on demand (e.g. Sleep Number MCR) keep it.
    if (
        description.key == "disconnect"
        and controller is not None
        and controller.manual_disconnect_strands_connection
    ):
        return False

    if description.key == "toggle_light" and controller is not None:
        if (
            controller.supports_discrete_light_control
            or controller.supports_light_color_control
        ):
            return False

    if description.required_capability is not None:
        if controller is None:
            return False
        if not getattr(controller, description.required_capability, False):
            return False

    if description.memory_slot is not None and controller is not None:
        if description.memory_slot > controller.memory_slot_count:
            return False

    if description.is_program_button and controller is not None:
        # Per-slot, not controller-wide: a bed can report some slots as locked
        # (Octo CAP_MEMINFO), and offering Save on those is a button the
        # hardware refuses.
        slot = description.memory_slot
        if slot is not None:
            if not controller.is_memory_slot_programmable(slot):
                return False
        elif not controller.supports_memory_programming:
            return False

    return True


def _async_remove_stale_button_entities(
    hass: HomeAssistant,
    coordinator: AdjustableBedCoordinator,
    controller: BedController,
    has_massage: bool,
) -> None:
    """Remove button entities that are no longer supported for this controller."""
    registry = er.async_get(hass)
    for description in BUTTON_DESCRIPTIONS:
        if _should_add_button(description, controller, has_massage):
            continue

        entity_id = registry.async_get_entity_id(
            "button",
            DOMAIN,
            f"{coordinator.address}_{description.key}",
        )
        if entity_id is not None:
            registry.async_remove(entity_id)


def _discovered_memory_slot_name(
    coordinator: AdjustableBedCoordinator,
    description: AdjustableBedButtonEntityDescription,
) -> str | None:
    """Return the bed-reported name for a memory button, if there is one."""
    slot = description.memory_slot
    controller = coordinator.controller
    if slot is None or controller is None:
        return None

    names = controller.memory_slot_names
    if slot > len(names):
        return None

    name = names[slot - 1]
    if not name:
        return None
    return f"Save {name}" if description.is_program_button else name


class AdjustableBedButton(AdjustableBedEntity, ButtonEntity):
    """Button entity for Adjustable Bed."""

    entity_description: AdjustableBedButtonEntityDescription

    def __init__(
        self,
        coordinator: AdjustableBedCoordinator,
        description: AdjustableBedButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.address}_{description.key}"
        controller = coordinator.controller
        self._attr_translation_key = (
            "massage_timer_step"
            if description.key == "massage_mode_step"
            and controller is not None
            and controller.massage_mode_step_is_timer
            else description.translation_key
        )

        # Beds that name their memory slots (Octo CAP_MEMINFO reports e.g.
        # Zero-G or Anti-Snore) are far more useful with that name than with
        # "Memory 3". Setting _attr_name overrides the translated name; the
        # translation still applies whenever the bed reports nothing.
        slot_name = _discovered_memory_slot_name(coordinator, description)
        if slot_name is not None:
            self._attr_name = slot_name

    async def async_press(self) -> None:
        """Handle button press."""
        _LOGGER.info(
            "Button pressed: %s (device: %s)",
            self.entity_description.key,
            self._coordinator.name,
        )

        # Handle coordinator-level actions (connect/disconnect/stop)
        if self.entity_description.is_coordinator_action:
            try:
                if self.entity_description.key == "disconnect":
                    await self._coordinator.async_disconnect(serialize_with_commands=True)
                    _LOGGER.info("Disconnected from bed - physical remote should now work")
                elif self.entity_description.key == "connect":
                    if not await self._coordinator.async_ensure_connected():
                        raise RuntimeError(f"Failed to connect to {self._coordinator.name}")
                    _LOGGER.info("Connected to bed")
            except Exception:
                _LOGGER.exception(
                    "Failed to execute coordinator action %s",
                    self.entity_description.key,
                )
                raise
            return

        # Stop button gets special handling - cancels current command immediately
        if self.entity_description.key == "stop":
            try:
                await self._coordinator.async_stop_command()
            except Exception:
                _LOGGER.exception("Failed to execute stop command")
                raise
            return

        try:
            _LOGGER.debug("Executing button action: %s", self.entity_description.key)
            if self.entity_description.press_fn is None:
                _LOGGER.warning(
                    "No press function defined for button: %s", self.entity_description.key
                )
                return
            tracked_preset = (
                self.entity_description.key in ("preset_flat", "preset_zero_g")
                and bool(self._coordinator.feedback_seek_axes)
            )
            operation = self._coordinator.async_execute_controller_command(
                self.entity_description.press_fn,
                cancel_running=self.entity_description.cancel_movement,
                expire_before_movement=tracked_preset,
            )
            if tracked_preset:
                await self._coordinator.async_track_bed_action(self.entity_description.key, operation)
            else:
                await operation
            _LOGGER.debug("Button action completed: %s", self.entity_description.key)
        except Exception:
            _LOGGER.exception(
                "Failed to execute button action %s",
                self.entity_description.key,
            )
            raise
