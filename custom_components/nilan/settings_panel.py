"""Show VP 18 M2 EK settings using Home Assistant's Lovelace renderer."""

from __future__ import annotations

from functools import partial
import logging
from pathlib import Path
from typing import Any

from homeassistant.components import frontend
from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_YAML
from homeassistant.components.lovelace.dashboard import LovelaceYAML
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_FILENAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import cached_json_fragment, json_fragment
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_PANEL_PATH = "nilan-settings"
_LAYOUT = Path(__file__).with_name("settings_vp18_m2_ek.yaml")


class NilanSettingsDashboard(LovelaceYAML):
    """Resolve layout references to the registered entities of each Nilan entry."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass, _PANEL_PATH, {CONF_FILENAME: str(_LAYOUT)})
        self.entries: dict[str, ConfigEntry] = {}

    async def async_load(self, force: bool) -> dict[str, Any]:
        template = await super().async_load(force)
        registry = er.async_get(self.hass)
        views = []
        for entry in self.entries.values():
            entity_ids = {
                f"{row.domain}.{row.unique_id}": row.entity_id
                for row in er.async_entries_for_config_entry(registry, entry.entry_id)
                if row.platform == DOMAIN and not row.disabled_by
            }
            view = template["views"][0]
            sections = []
            for section in view["sections"]:
                cards = [
                    resolved
                    for card in section["cards"]
                    if (resolved := _resolve_card(card, entity_ids)) is not None
                ]
                sections.append({**section, "cards": cards})
            views.append(
                {
                    **view,
                    "title": entry.title,
                    "path": entry.entry_id.lower(),
                    "sections": sections,
                }
            )

        if len(views) == 1:
            views[0]["path"] = "home"
        else:
            # Configure passes the entry ID as a query parameter. Lovelace does not
            # use the query parameter to select a tab, so start on a neutral view.
            views.insert(
                0,
                {
                    "title": "Nilan settings",
                    "path": "home",
                    "cards": [
                        {
                            "type": "markdown",
                            "content": "Select a Nilan unit from the tabs above.",
                        }
                    ],
                },
            )
        return {**template, "views": views}

    async def async_json(self, force: bool) -> json_fragment:
        return cached_json_fragment(await self.async_load(force))


_PANEL_DASHBOARD: HassKey[NilanSettingsDashboard] = HassKey("nilan_settings_dashboard")


def _resolve_card(card: dict[str, Any], entity_ids: dict[str, str]) -> dict[str, Any] | None:
    """Bind supported controls while leaving the manual text intact."""
    if "entity" in card:
        entity_id = entity_ids.get(card["entity"])
        return {**card, "entity": entity_id} if entity_id else None
    if card["type"] == "entities":
        rows = []
        for row in card["entities"]:
            if isinstance(row, str):
                if entity_id := entity_ids.get(row):
                    rows.append(entity_id)
            elif resolved := _resolve_card(row, entity_ids):
                rows.append(resolved)
        return {**card, "entities": rows} if rows else None
    if card["type"] == "vertical-stack":
        cards = [
            resolved
            for child in card["cards"]
            if (resolved := _resolve_card(child, entity_ids)) is not None
        ]
        if any(child["type"] != "markdown" for child in cards):
            return {**card, "cards": cards}
        return None
    return card


@callback
def async_register_settings_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register the admin panel and track the loaded entries it can display."""
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is None:
        return
    dashboard = hass.data.get(_PANEL_DASHBOARD)
    if dashboard is None:
        if _PANEL_PATH in lovelace.dashboards or frontend.async_panel_exists(
            hass, _PANEL_PATH
        ):
            _LOGGER.warning(
                "Cannot register Nilan settings at /%s: path in use", _PANEL_PATH
            )
            return
        dashboard = NilanSettingsDashboard(hass)
        lovelace.dashboards[_PANEL_PATH] = dashboard
        hass.data[_PANEL_DASHBOARD] = dashboard
        frontend.async_register_built_in_panel(
            hass,
            "lovelace",
            sidebar_title="Nilan settings",
            frontend_url_path=_PANEL_PATH,
            config={"mode": MODE_YAML},
            config_panel_domain=DOMAIN,
            require_admin=True,
            show_in_sidebar=False,
        )
    dashboard.entries[entry.entry_id] = entry
    entry.async_on_unload(partial(_async_remove_settings_entry, hass, entry.entry_id))


@callback
def _async_remove_settings_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Remove the settings panel when its final entry unloads."""
    dashboard = hass.data[_PANEL_DASHBOARD]
    dashboard.entries.pop(entry_id, None)
    if dashboard.entries:
        return
    del hass.data[_PANEL_DASHBOARD]
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is not None and lovelace.dashboards.get(_PANEL_PATH) is dashboard:
        frontend.async_remove_panel(hass, _PANEL_PATH, warn_if_unknown=False)
        del lovelace.dashboards[_PANEL_PATH]
