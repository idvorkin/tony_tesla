# ABOUTME: Tests the tony, storage and bus command lines with their services mocked.
# ABOUTME: Covers that each one starts, and what storage writes back to the journal.
import importlib
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner


@pytest.fixture
def container():
    """storage.py connects to Cosmos DB when imported, so it is imported here"""
    with patch("azure.cosmos.cosmos_client.CosmosClient") as cosmos:
        storage = importlib.reload(importlib.import_module("storage"))
        database = cosmos.return_value.get_database_client.return_value
        yield storage, database.get_container_client.return_value


@pytest.fixture
def server_journal():
    """A journal as tony_server.py creates it"""
    return {
        "id": "1",
        "content": "2025-01-05 09:30: walked\n",
        "type": "journal",
        "created_at": "2025-01-05T09:30:00-08:00",
    }


@pytest.mark.parametrize("name", ["tony", "bus"])
def test_cli_starts(name):
    result = CliRunner().invoke(importlib.import_module(name).app, ["--help"])
    assert result.exit_code == 0, result.output


def test_last_transcript_without_calls():
    tony = importlib.import_module("tony")
    with (
        patch.dict("os.environ", {"VAPI_API_KEY": "test"}),
        patch("httpx.get", return_value=SimpleNamespace(json=lambda: [])),
    ):
        result = CliRunner().invoke(tony.app, ["last-transcript"])
    assert result.exit_code == 0
    assert "No calls found" in result.output


def test_bus_library_without_a_prediction_uses_the_schedule():
    bus = importlib.import_module("bus")
    arrival = SimpleNamespace(
        route_short_name="48",
        trip_headsign="Mt Baker",
        predicted_arrival_time=0,
        scheduled_arrival_time=1736099100000,
    )
    entry = SimpleNamespace(arrivals_and_departures=[arrival])
    response = SimpleNamespace(data=SimpleNamespace(entry=entry))
    with patch("onebusaway.OnebusawaySDK") as sdk:
        sdk.return_value.arrival_and_departure.list.return_value = response
        result = CliRunner().invoke(bus.app, ["library"])
    # The clock is local; the minutes are the schedule's :45 plus the 2 minute buffer
    assert ":47 " in result.output


def test_read_journal_the_server_created(container, server_journal):
    storage, journal = container
    journal.read_all_items.return_value = [server_journal]
    result = CliRunner().invoke(storage.app, ["read-journal"])
    assert "walked" in result.output


def test_replace_journal_keeps_the_other_fields(
    container, server_journal, tmp_path, monkeypatch
):
    storage, journal = container
    journal.read_all_items.return_value = [server_journal]
    monkeypatch.chdir(tmp_path)  # the backup is written to the current folder
    (tmp_path / "new.txt").write_text("a whole new journal")
    result = CliRunner().invoke(
        storage.app, ["replace-journal", "--new-journal-path", "new.txt"]
    )
    assert result.exit_code == 0, result.output
    journal.upsert_item.assert_called_once_with(
        {**server_journal, "content": "a whole new journal"}
    )
    (backup,) = tmp_path.glob("backup.journal.*")
    assert backup.read_text() == server_journal["content"]
