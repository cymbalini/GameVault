
import cProfile
import io
import random
import statistics
import sys
import tempfile
import time
import pstats
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from crafting import CraftingRecipe
from data import SQLiteStorage
from models import HeroInventoryManager, MiscItem


def slow_can_craft(items, ingredients):
    """Wersja referencyjna: osobno skanuje listę dla każdego składnika."""
    for ingredient_name, required_amount in ingredients.items():
        found = sum(
            CraftingRecipe._matches_ingredient(item.name, ingredient_name)
            for item in items
        )
        if found < required_amount:
            return False
    return True


def measure_ms(function, *args, repeats=5):
    """Zwraca medianę czasu kilku pomiarów."""
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        function(*args)
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples)


def profile_call(function, *args, top=8):
    profiler = cProfile.Profile()
    profiler.runcall(function, *args)
    output = io.StringIO()
    pstats.Stats(profiler, stream=output).sort_stats("cumtime").print_stats(top)
    return output.getvalue()


def make_sample_inventory(seed=42, item_count=5000):
    """Tworzy powtarzalny zestaw danych dla testu receptur."""
    rng = random.Random(seed)
    inventory = HeroInventoryManager(item_count + 10)
    for item_id in range(item_count):
        material_number = rng.randrange(300)
        # Część nazw przypomina starszy łup z numerem producenta.
        suffix = f" {rng.randint(1, 2)}" if item_id % 4 == 0 else ""
        name = f"Material {material_number:03d}{suffix}"
        item = MiscItem(item_id, name, 0.1, 5, "Common")
        inventory.add_item(item)
    return inventory


def prepare_database(storage, seed=42, item_count=5000):
    """Wypełnia tymczasową bazę deterministycznymi rekordami."""
    rng = random.Random(seed)
    connection = storage._connect()
    try:
        storage._create_tables(connection)
        with connection:
            connection.execute(
                """INSERT INTO inventories
                   (inventory_id, character_name, max_weight_kg, gold, gold_hash)
                   VALUES (1, 'Testowy bohater', 10000, 0, ?)""",
                (storage._gold_hash(0),),
            )
            for item_id in range(item_count):
                storage._insert_item(connection, {
                    "item_id": item_id,
                    "name": f"Przedmiot {item_id}",
                    "type": "other",
                    "weight_kg": 0.1,
                    "gold_value": rng.randint(1, 100),
                    "rarity": rng.choice(("Common", "Rare", "Epic", "Legendary")),
                })
    finally:
        connection.close()


def explain_plans(storage):
    """Pokazuje skan przed indeksem i wyszukanie po jego utworzeniu."""
    connection = storage._connect()
    try:
        connection.execute("DROP INDEX IF EXISTS idx_inventory_items_inventory_id")
        connection.execute("DROP INDEX IF EXISTS idx_inventory_items_rarity")
        before_inventory = connection.execute(
            "EXPLAIN QUERY PLAN SELECT item_id FROM inventory_items WHERE inventory_id = ?",
            (1,),
        ).fetchall()
        before_rarity = connection.execute(
            "EXPLAIN QUERY PLAN SELECT item_id FROM inventory_items WHERE rarity = ?",
            ("Rare",),
        ).fetchall()

        connection.execute(
            "CREATE INDEX idx_inventory_items_inventory_id "
            "ON inventory_items(inventory_id)"
        )
        connection.execute(
            "CREATE INDEX idx_inventory_items_rarity ON inventory_items(rarity)"
        )
        connection.execute("ANALYZE")
        after_inventory = connection.execute(
            "EXPLAIN QUERY PLAN SELECT item_id FROM inventory_items WHERE inventory_id = ?",
            (1,),
        ).fetchall()
        after_rarity = connection.execute(
            "EXPLAIN QUERY PLAN SELECT item_id FROM inventory_items WHERE rarity = ?",
            ("Rare",),
        ).fetchall()
        return before_inventory, after_inventory, before_rarity, after_rarity
    finally:
        connection.close()


def main():
    inventory = make_sample_inventory()
    ingredients = {f"Material {number:03d}": 1 for number in range(250)}
    result = MiscItem(5000, "Testowy przedmiot", 0.1, 10, "Rare")
    recipe = CraftingRecipe(ingredients, result)
    items = inventory.items

    # Szybsza wersja musi zwracać dokładnie ten sam wynik co wersja referencyjna.
    slow_result = slow_can_craft(items, ingredients)
    fast_result = recipe.can_craft(inventory)
    assert slow_result == fast_result

    slow_ms = measure_ms(slow_can_craft, items, ingredients)
    fast_ms = measure_ms(recipe.can_craft, inventory)

    print("Recipe benchmark: 5000 items, 250 ingredients, seed=42")
    print(f"Reference result: {slow_result}")
    print(f"Optimized result: {fast_result}")
    print(f"Median before: {slow_ms:.3f} ms")
    print(f"Median after: {fast_ms:.3f} ms")
    if fast_ms > 0:
        print(f"Speedup: {slow_ms / fast_ms:.2f}x")
    print("\ncProfile before optimization (sorted by cumtime):")
    print(profile_call(slow_can_craft, items, ingredients))

    print("\ncProfile after optimization (sorted by cumtime):")
    print(profile_call(recipe.can_craft, inventory))

    with tempfile.TemporaryDirectory() as folder:
        storage = SQLiteStorage(
            Path(folder) / "benchmark.db",
            Path(folder) / "backup.db",
            Path(folder) / "missing.json",
        )
        prepare_database(storage)
        plans = explain_plans(storage)
        labels = ("inventory_id before", "inventory_id after",
                  "rarity before", "rarity after")
        print("SQLite plans (SCAN before index, SEARCH with index):")
        for label, rows in zip(labels, plans):
            print(f"{label}: {rows[0][-1]}")


if __name__ == "__main__":
    main()
