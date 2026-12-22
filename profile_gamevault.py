"""Prosty pomiar zapytań i raportów GameVault."""

import cProfile
import pstats
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from data import SQLiteStorage


def prepare_database(storage, item_count=3000):
    """Tworzy małą, tymczasową bazę z przykładowymi przedmiotami."""
    connection = storage._connect()
    try:
        storage._create_tables(connection)
        with connection:
            for hero_number in range(1, 4):
                connection.execute(
                    """INSERT INTO inventories
                       (inventory_id, character_name, max_weight_kg, gold, gold_hash)
                       VALUES (?, ?, ?, ?, ?)""",
                    (hero_number, f"Bohater {hero_number}", 10000, 0,
                     storage._gold_hash(0)),
                )

            for item_number in range(item_count):
                item = {
                    "item_id": item_number,
                    "name": f"Przedmiot {item_number}",
                    "type": "other",
                    "weight_kg": 0.1,
                    "gold_value": item_number % 100,
                    "rarity": "Common",
                }
                storage._insert_item(connection, item, item_number % 3 + 1)
    finally:
        connection.close()


def run_profile(storage, repeats=100):
    """Powtarza typowe raporty, żeby pomiar był czytelniejszy."""
    for _ in range(repeats):
        storage.get_hero_summaries()
        storage.search_items(1, "Przedmiot", "Common", 10, "gold_value")


def main():
    with tempfile.TemporaryDirectory() as temporary_folder:
        database_path = Path(temporary_folder) / "profile.db"
        storage = SQLiteStorage(database_path)
        prepare_database(storage)

        profiler = cProfile.Profile()
        start = time.perf_counter()
        profiler.runcall(run_profile, storage)
        elapsed = time.perf_counter() - start

        print(f"Czas pomiaru: {elapsed:.4f} s")
        print("Top functions by cumulative time:")
        pstats.Stats(profiler).strip_dirs().sort_stats("cumulative").print_stats(15)


if __name__ == "__main__":
    main()
