import json
import sqlite3

import pytest

from data import SQLiteStorage
from repository import GameRepository
from src.models import Weapon


def test_schema_and_foreign_key_constraints(storage, database_connection):
    storage.load()
    database_connection.row_factory = sqlite3.Row
    tables = {
        row[0] for row in database_connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
        )
    }
    foreign_key = database_connection.execute(
        "PRAGMA foreign_key_list(inventory_items)"
    ).fetchone()
    row = database_connection.execute(
        "SELECT * FROM inventories WHERE inventory_id = ?", (1,)
    ).fetchone()

    assert {"inventories", "inventory_items"}.issubset(tables)
    assert foreign_key[2] == "inventories"
    assert foreign_key[6].upper() == "CASCADE"
    assert isinstance(row, sqlite3.Row)
    assert "character_name" in dict(row)

    with pytest.raises(sqlite3.IntegrityError):
        database_connection.execute(
            """INSERT INTO inventory_items
               (item_id, inventory_id, item_type, name, weight_kg,
                gold_value, rarity) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (1, 999, "weapon", "Miecz", 1, 10, "Rare"),
        )
    with pytest.raises(sqlite3.IntegrityError):
        database_connection.execute(
            """INSERT INTO inventory_items
               (item_id, inventory_id, item_type, name, weight_kg,
                gold_value, rarity) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (2, 1, "weapon", "Miecz", 1, 10, "Uncommon"),
        )


def test_repository_saves_and_reads_inventory(storage):
    item = Weapon(3, "Miecz", 2, 25, "Rare", 12)
    storage.save({
        "gold": 15,
        "max_weight_kg": 40,
        "inventory": [item.to_dict()],
    }, make_backup=False)
    repository = GameRepository(storage)

    loaded = repository.getInventory()
    assert loaded.max_weight_kg == pytest.approx(40)
    assert loaded.items[0].name == "Miecz"
    assert loaded.items[0].item_type == "Weapon"
    assert repository.getGold() == 15


def test_sql_injection_text_is_saved_as_a_name(storage, database_connection):
    strange_name = "Miecz'); DROP TABLE inventory_items;--"
    item = Weapon(4, strange_name, 1, 15, "Common", 4)
    storage.save({"gold": 0, "inventory": [item.to_dict()]}, make_backup=False)
    repository = GameRepository(storage)

    assert repository.getItems()[0].name == strange_name
    tables = {
        row[0] for row in database_connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
        )
    }
    assert "inventory_items" in tables
    found = repository.searchItems(strange_name, None, 0, "name")
    assert [item.name for item in found] == [strange_name]
    assert repository.searchItems("' OR '1'='1", None, 0, "name") == []


def test_search_filters_and_sort_whitelist(storage):
    items = [
        Weapon(1, "Miecz krótki", 1, 10, "Common", 2).to_dict(),
        Weapon(2, "Miecz runiczny", 2, 80, "Epic", 12).to_dict(),
        Weapon(3, "Topór", 3, 25, "Rare", 6).to_dict(),
    ]
    storage.save({"gold": 0, "inventory": items}, make_backup=False)
    repository = GameRepository(storage)

    found = repository.searchItems("miecz", "Epic", 50, "gold_value")
    sorted_items = repository.searchItems("miecz", None, 0, "gold_value")

    assert [item.name for item in found] == ["Miecz runiczny"]
    assert [item.name for item in sorted_items] == ["Miecz krótki", "Miecz runiczny"]
    with pytest.raises(ValueError):
        repository.searchItems("miecz", None, 0, "name; DROP TABLE inventory_items")


def test_statistics_join_and_group_items_by_rarity(storage):
    items = [
        Weapon(1, "Miecz", 1, 10, "Common", 5).to_dict(),
        Weapon(2, "Topór", 2, 20, "Common", 8).to_dict(),
        Weapon(3, "Łuk", 3, 100, "Epic", 12).to_dict(),
    ]
    storage.save({"gold": 0, "inventory": items}, make_backup=False)
    statistics = GameRepository(storage).getInventoryStatistics()
    common = next(row for row in statistics if row["rarity"] == "Common")

    assert common["item_count"] == 2
    assert common["total_weight_kg"] == pytest.approx(3)
    assert common["total_gold_value"] == pytest.approx(30)
    assert common["average_gold_value"] == pytest.approx(15)


def test_heroes_can_be_added_and_selected_separately(repository):
    default_hero = repository.getHeroes()[0]
    repository.addItem(Weapon(0, "Miecz", 2, 20, "Rare", 7))
    repository.addGold(30)

    new_hero_id = repository.createHero("Luna", 25)
    repository.selectHero(new_hero_id)
    assert repository.getInventory().max_weight_kg == pytest.approx(25)
    assert repository.getItems() == []
    assert repository.getGold() == 0
    repository.addItem(Weapon(repository.getNextItemId(), "Łuk", 1, 15, "Common", 5))

    repository.selectHero(default_hero["inventory_id"])
    assert [item.name for item in repository.getItems()] == ["Miecz"]
    assert repository.getGold() == 30
    repository.selectHero(new_hero_id)
    assert [item.name for item in repository.getItems()] == ["Łuk"]


def test_transfer_rolls_back_when_target_would_be_overloaded(storage, repository):
    storage.save({
        "gold": 0,
        "max_weight_kg": 10,
        "inventory": [Weapon(1, "Ciężki miecz", 2, 20, "Rare", 7).to_dict()],
    }, make_backup=False)
    target_id = storage.create_hero("Lekki bohater", 1)

    with pytest.raises(ValueError, match="udźwig"):
        repository.transferItem(1, target_id)

    repository.selectHero(1)
    assert [item.name for item in repository.getItems()] == ["Ciężki miecz"]
    repository.selectHero(target_id)
    assert repository.getItems() == []


def test_transfer_succeeds_when_target_has_capacity(storage, repository):
    storage.save({
        "gold": 0,
        "inventory": [Weapon(1, "Lekki miecz", 1, 20, "Rare", 7).to_dict()],
    }, make_backup=False)
    target_id = storage.create_hero("Silny bohater", 5)

    repository.transferItem(1, target_id)

    repository.selectHero(1)
    assert repository.getItems() == []
    repository.selectHero(target_id)
    assert [item.name for item in repository.getItems()] == ["Lekki miecz"]


def test_hero_summary_uses_zero_for_empty_inventory(repository):
    rows = repository.getHeroSummaries()

    assert len(rows) == 1
    assert rows[0]["total_weight_kg"] == pytest.approx(0)
    assert rows[0]["total_gold_value"] == pytest.approx(0)
    assert rows[0]["free_weight_kg"] == pytest.approx(200)


def test_deleting_inventory_cascades_to_items(storage, database_connection):
    storage.save({
        "gold": 0,
        "inventory": [Weapon(1, "Topór", 2, 10, "Common", 5).to_dict()],
    }, make_backup=False)
    database_connection.execute(
        "DELETE FROM inventories WHERE inventory_id = ?", (1,)
    )
    remaining = database_connection.execute(
        "SELECT COUNT(*) FROM inventory_items"
    ).fetchone()[0]

    assert remaining == 0


def test_json_migration_runs_once_and_keeps_backup(tmp_path):
    json_path = tmp_path / "inventory.json"
    old_data = {"gold": 50, "inventory": [{
        "item_id": 8,
        "type": "weapon",
        "name": "Stary miecz",
        "weight_kg": 1,
        "gold_value": 20,
        "rarity": "Epic",
        "base_damage": 9,
    }]}
    json_path.write_text(json.dumps(old_data), encoding="utf-8")
    storage = SQLiteStorage(
        tmp_path / "gamevault.db",
        tmp_path / "backup.db",
        json_path,
    )

    migrated = storage.load()
    assert migrated["gold"] == 50
    assert migrated["inventory"][0]["name"] == "Stary miecz"
    assert json_path.with_suffix(".json.bak").exists()

    json_path.write_text(json.dumps({"gold": 2, "inventory": []}), encoding="utf-8")
    loaded_again = storage.load()
    assert loaded_again["gold"] == 50
    assert len(loaded_again["inventory"]) == 1
