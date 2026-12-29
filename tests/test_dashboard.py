"""Eigenes Dashboard in der Seitenleiste."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.components.frontend import (
    async_panel_exists,
    async_register_built_in_panel,
)
from homeassistant.components.lovelace import LovelaceData
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.util.yaml import load_yaml_dict
import pytest

from custom_components.gartenbewaesserung import dashboard
from custom_components.gartenbewaesserung.const import DASHBOARD_URL


@pytest.fixture
def lovelace(plant):
    """Dashboard-Verwaltung ohne Oberfläche."""
    data = LovelaceData(
        resource_mode="storage", dashboards={}, resources=None, yaml_dashboards={}
    )
    plant.hass.data[LOVELACE_DATA] = data
    return data


def _title(hass):
    return hass.data["frontend_panels"][DASHBOARD_URL].sidebar_title


async def test_dashboard_erscheint_und_laesst_sich_laden(plant, lovelace):
    """Nach der Einrichtung steht das Dashboard mit allen Ansichten bereit."""
    await plant.setup()
    assert async_panel_exists(plant.hass, DASHBOARD_URL)
    config = await lovelace.dashboards[DASHBOARD_URL].async_load(False)
    tabs = [view["title"] for view in config["views"] if not view.get("subview")]
    assert tabs == ["Bewässerung", "Einstellungen"]
    assert config == load_yaml_dict("dashboard/gartenbewaesserung.yaml")


async def test_dashboard_folgt_den_einstellungen(plant, lovelace):
    """Name, Abwahl, Deaktivieren und Löschen wirken auf das Dashboard."""
    hass = plant.hass
    entry = await plant.setup()

    async def general(**changes):
        section = {**entry.options["allgemein"], **changes}
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "allgemein": section}
        )
        await plant.settle()

    await general(name="Hinterhof")
    assert _title(hass) == "Hinterhof"
    await general(dashboard=False)
    assert not async_panel_exists(hass, DASHBOARD_URL)
    assert DASHBOARD_URL not in lovelace.dashboards
    await general(dashboard=True)
    assert async_panel_exists(hass, DASHBOARD_URL)

    await hass.config_entries.async_set_disabled_by(
        entry.entry_id, ConfigEntryDisabler.USER
    )
    await plant.settle()
    assert not async_panel_exists(hass, DASHBOARD_URL)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await plant.settle()
    assert async_panel_exists(hass, DASHBOARD_URL)
    await hass.config_entries.async_remove(entry.entry_id)
    await plant.settle()
    assert not async_panel_exists(hass, DASHBOARD_URL)


async def test_dashboard_bleibt_beim_neuladen_stehen(plant, lovelace):
    """Die offene Seite verschwindet beim Speichern der Einstellungen nicht."""
    entry = await plant.setup()
    with patch(
        "homeassistant.components.frontend.async_remove_panel", autospec=True
    ) as remove:
        assert await plant.hass.config_entries.async_reload(entry.entry_id)
        await plant.settle()
    remove.assert_not_called()


async def test_fremdes_dashboard_bleibt_unberuehrt(plant, lovelace):
    """Ein vorhandenes Dashboard unter derselben Adresse wird nie ersetzt."""
    other = object()
    lovelace.dashboards[DASHBOARD_URL] = other
    async_register_built_in_panel(
        plant.hass, "lovelace", sidebar_title="Meins", frontend_url_path=DASHBOARD_URL
    )
    entry = await plant.setup()
    assert lovelace.dashboards[DASHBOARD_URL] is other
    assert await plant.hass.config_entries.async_remove(entry.entry_id)
    assert lovelace.dashboards[DASHBOARD_URL] is other
    assert _title(plant.hass) == "Meins"


async def test_fehler_im_dashboard_haelt_nichts_auf(plant, lovelace, caplog):
    """Die Steuerung startet auch, wenn das Dashboard scheitert."""
    with patch.object(dashboard, "_update", side_effect=ImportError("weg")):
        entry = await plant.setup()
    assert entry.state is ConfigEntryState.LOADED
    assert "die Steuerung läuft normal" in caplog.text
