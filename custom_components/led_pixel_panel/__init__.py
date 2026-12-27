"""Bluetooth LED panels that normally use the iPixel Color app."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ANIMATION, CONF_HEIGHT, CONF_IDLE, CONF_OFF_AT, CONF_ON_AT, CONF_TRANSITION, CONF_TRANSITION_SECONDS, CONF_WIDTH, DEFAULTS,
)
from .auto_brightness import AutoBrightness
from .panel import Panel
from .sources import Pictures

PLATFORMS = [Platform.BINARY_SENSOR, Platform.IMAGE, Platform.LIGHT, Platform.NUMBER, Platform.SELECT, Platform.SWITCH]


@dataclass
class Data:
    panel: Panel
    pictures: Pictures
    auto: AutoBrightness


type PanelEntry = ConfigEntry[Data]


async def async_setup_entry(hass: HomeAssistant, entry: PanelEntry) -> bool:
    o = DEFAULTS | entry.options
    panel = Panel(
        hass, entry.data[CONF_ADDRESS], entry.title, entry.data[CONF_WIDTH], entry.data[CONF_HEIGHT], o[CONF_ANIMATION], o[CONF_IDLE],
        o[CONF_TRANSITION], o[CONF_TRANSITION_SECONDS],
    )
    # What the panel keeps in its storage, so that a panel that already starts black is not written to again.
    store: Store[dict[str, str]] = Store(hass, 1, f"led_pixel_panel.{entry.entry_id}")
    panel.stored = ((await store.async_load()) or {}).get("stored")
    panel.on_stored = lambda value: store.async_delay_save(lambda: {"stored": value}, 1)
    pictures = Pictures(hass, panel, o)
    entry.runtime_data = Data(panel, pictures, AutoBrightness(hass, panel, o))
    on_at, off_at = (dt_util.parse_time(str(o.get(key) or "")) for key in (CONF_ON_AT, CONF_OFF_AT))
    if on_at and off_at:
        _keep_hours(hass, entry, panel, on_at, off_at)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, panel.run(), f"led_pixel_panel {entry.title}")
    entry.async_on_unload(entry.runtime_data.auto.start())
    entry.async_on_unload(pictures.start())
    return True


def in_hours(now: time, on_at: time, off_at: time) -> bool:
    """Also across midnight, such as on at 07:00 and off at 01:00. The same time twice: always on."""
    if on_at == off_at:
        return True
    return on_at <= now < off_at if on_at < off_at else now >= on_at or now < off_at


def _time_now() -> time:
    return dt_util.now().time().replace(microsecond=0)


@callback
def _keep_hours(hass: HomeAssistant, entry: PanelEntry, panel: Panel, on_at: time, off_at: time) -> None:
    @callback
    def look(_now=None) -> None:
        panel.set_hours(in_hours(_time_now(), on_at, off_at))

    for at in (on_at, off_at):
        entry.async_on_unload(async_track_time_change(hass, look, hour=at.hour, minute=at.minute, second=at.second))
    look()


async def async_unload_entry(hass: HomeAssistant, entry: PanelEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: PanelEntry) -> None:
    """A deleted panel leaves no file behind."""
    await Store(hass, 1, f"led_pixel_panel.{entry.entry_id}").async_remove()
