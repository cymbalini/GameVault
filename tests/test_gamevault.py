import threading

import pytest

from crafting import CraftingRecipe
from pipeline import InventoryPipeline
from src.models import HeroInventoryManager, MiscItem
from services import GameVaultApp
from worker import ResourceMiningWorker


@pytest.mark.parametrize("rarity", ["Common", "Rare", "Epic", "Legendary"])
def test_item_with_allowed_rarity_is_saved(repository, rarity):
    item = MiscItem(0, "Przedmiot testowy", 0.5, 10, rarity)

    repository.addItem(item)

    saved_items = repository.getItems()
    assert len(saved_items) == 1
    assert saved_items[0].rarity == rarity


@pytest.mark.parametrize("rarity", ["Uncommon", "Mythic", ""])
def test_item_with_unknown_rarity_is_rejected(rarity):
    with pytest.raises(ValueError, match="Rzadkość"):
        MiscItem(0, "Błędny przedmiot", 0.5, 10, rarity)


@pytest.mark.parametrize(
    "weights, expected",
    [([], 0.0), ([0.1, 0.2], 0.3), ([1.5, 2.5], 4.0)],
    ids=["empty", "fractional", "whole-kilograms"],
)
def test_inventory_weight_sums_for_different_item_sets(weights, expected):
    inventory = HeroInventoryManager(10)
    for number, weight in enumerate(weights):
        inventory.add_item(
            MiscItem(number, f"Przedmiot {number}", weight, 1, "Common")
        )

    assert inventory.total_weight_kg == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize(
    "owned_count, expected",
    [(0, False), (1, False), (2, True)],
    ids=["none", "one-short", "enough"],
)
def test_recipe_checks_required_ingredients(owned_count, expected):
    inventory = HeroInventoryManager(10)
    for number in range(owned_count):
        inventory.add_item(MiscItem(number, "Drewno", 0.5, 1, "Common"))
    recipe = CraftingRecipe(
        {"Drewno": 2}, MiscItem(10, "Łuk", 1, 15, "Common")
    )

    assert recipe.can_craft(inventory) is expected


@pytest.mark.parametrize(
    "names, expected",
    [
        (["Ruda złota 1", "Ruda złota 1", "Ruda złota 2"], True),
        (["Ruda złota 1", "Ruda złota 2"], False),
        (["Ruda złota premium"] * 3, False),
    ],
    ids=["three-numbered-ores", "only-two-ores", "not-a-producer-number"],
)
def test_recipe_counts_numbered_mining_loot(names, expected):
    inventory = HeroInventoryManager(10)
    for number, name in enumerate(names):
        inventory.add_item(MiscItem(number, name, 0.1, 1, "Common"))
    recipe = CraftingRecipe(
        {"Ruda złota": 3}, MiscItem(10, "Sztabka złota", 0.5, 15, "Rare")
    )

    assert recipe.can_craft(inventory) is expected


def test_crafting_consumes_numbered_ores_but_keeps_other_names():
    inventory = HeroInventoryManager(10)
    inventory.add_item(MiscItem(1, "Ruda złota 1", 0.1, 1, "Common"))
    inventory.add_item(MiscItem(2, "Ruda złota 2", 0.1, 1, "Common"))
    inventory.add_item(MiscItem(3, "Ruda złota 1", 0.1, 1, "Common"))
    inventory.add_item(MiscItem(4, "Ruda złota premium", 0.1, 1, "Common"))
    recipe = CraftingRecipe(
        {"Ruda złota": 3}, MiscItem(5, "Sztabka złota", 0.5, 15, "Rare")
    )

    crafted_inventory = recipe.craft(inventory)

    assert [item.name for item in crafted_inventory.items] == [
        "Ruda złota premium", "Sztabka złota"
    ]


def test_crafting_consumes_ingredients_without_changing_original_inventory():
    inventory = HeroInventoryManager(10)
    inventory.add_item(MiscItem(1, "Drewno", 0.5, 1, "Common"))
    inventory.add_item(MiscItem(2, "Drewno", 0.5, 1, "Common"))
    inventory.add_item(MiscItem(3, "Kamień", 1, 2, "Common"))
    recipe = CraftingRecipe(
        {"Drewno": 2}, MiscItem(4, "Łuk", 1.5, 15, "Rare")
    )

    crafted_inventory = recipe.craft(inventory)

    assert [item.name for item in crafted_inventory.items] == ["Kamień", "Łuk"]
    assert len(inventory.items) == 3


def test_crafting_rejects_missing_ingredients():
    inventory = HeroInventoryManager(10)
    inventory.add_item(MiscItem(1, "Drewno", 0.5, 1, "Common"))
    recipe = CraftingRecipe(
        {"Drewno": 2}, MiscItem(2, "Łuk", 1, 15, "Common")
    )

    with pytest.raises(ValueError, match="Brakuje składników"):
        recipe.craft(inventory)


def test_crafting_checks_weight_limit_for_result():
    inventory = HeroInventoryManager(1)
    inventory.add_item(MiscItem(1, "Drewno", 0.25, 1, "Common"))
    recipe = CraftingRecipe(
        {"Drewno": 1}, MiscItem(2, "Ciężka zbroja", 1.1, 15, "Rare")
    )

    with pytest.raises(ValueError, match="udźwig"):
        recipe.craft(inventory)


def test_repository_crafting_saves_result_and_consumes_ingredients(repository):
    repository.addItem(MiscItem(0, "Zioła lecznicze", 0.1, 1, "Common"))
    repository.addItem(
        MiscItem(repository.getNextItemId(), "Zioła lecznicze", 0.1, 1, "Common")
    )
    recipe = CraftingRecipe(
        {"Zioła lecznicze": 2},
        MiscItem(-1, "Mikstura lecznicza", 0.2, 18, "Rare"),
    )

    result = repository.craft(recipe)

    assert result.name == "Mikstura lecznicza"
    assert [item.name for item in repository.getItems()] == ["Mikstura lecznicza"]
    assert repository.getItems()[0].rarity == "Rare"


@pytest.mark.parametrize(
    "item_names, choice, result_name",
    [
        (["Zioła lecznicze", "Zioła lecznicze"], "1", "Mikstura lecznicza"),
        (["Ruda złota 1", "Ruda złota 1", "Ruda złota 2"], "2", "Złoty sztylet"),
    ],
    ids=["herb-recipe", "numbered-gold-ore-recipe"],
)
def test_main_menu_option_crafts_a_recipe(
    repository, monkeypatch, capsys, item_names, choice, result_name
):
    for name in item_names:
        repository.addItem(
            MiscItem(repository.getNextItemId(), name, 0.1, 1, "Common")
        )
    app = GameVaultApp(repository)
    monkeypatch.setattr("builtins.input", lambda prompt: choice)

    assert app.handle_choice("20") is True

    output = capsys.readouterr().out
    assert result_name in output
    assert "można wykonać" in output
    assert [item.name for item in repository.getItems()] == [result_name]


def test_random_loot_is_controlled_with_monkeypatch(repository, wait_until, monkeypatch):
    import pipeline as pipeline_module

    monkeypatch.setattr(
        pipeline_module.random, "choice", lambda options: ("Zioła lecznicze", "Rare")
    )
    worker = ResourceMiningWorker(
        repository,
        interval_seconds=0.005,
        producer_count=1,
    )
    worker.start()
    try:
        assert wait_until(lambda: worker.snapshot()["items_saved"] >= 1)
    finally:
        worker.stop()

    assert any(item.rarity == "Rare" for item in repository.getItems())


def test_pipeline_writer_can_be_replaced_with_monkeypatch(repository, monkeypatch):
    pipeline = InventoryPipeline(repository, producer_count=0, batch_size=1)
    batch_saved = threading.Event()
    original_save_batch = pipeline._save_batch

    def save_and_notify(connection, batch):
        original_save_batch(connection, batch)
        batch_saved.set()

    monkeypatch.setattr(pipeline, "_save_batch", save_and_notify)
    pipeline.start()
    try:
        accepted = pipeline.submit({
            "name": "Ruda testowa",
            "weight_kg": 0.2,
            "gold_value": 4,
            "rarity": "Common",
        })
        assert accepted
        assert batch_saved.wait(1.0)
    finally:
        pipeline.stop()

    assert pipeline.snapshot()["items_saved"] == 1
