import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

project_folder = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_folder))
sys.path.insert(0, str(project_folder / "src"))

from data import SQLiteStorage
from pipeline import InventoryPipeline
from repository import GameRepository
from src.models import MiscItem


class InventoryPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp_folder = tempfile.TemporaryDirectory()
        folder = Path(self.temp_folder.name)
        storage = SQLiteStorage(
            folder / "gamevault.db",
            folder / "backup.db",
            folder / "missing.json",
        )
        self.repository = GameRepository(storage)
        self.repository.getHeroes()

    def tearDown(self):
        self.temp_folder.cleanup()

    def wait_until(self, condition, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(0.005)
        return condition()

    # Przy zamknięciu wszystkie wyprodukowane przedmioty trafiają do bazy.
    def test_pipeline_saves_all_produced_items_in_batches(self):
        pipeline = InventoryPipeline(
            self.repository, interval_seconds=0.002, producer_count=2,
            batch_size=8,
        )
        pipeline.start()
        self.assertTrue(self.wait_until(lambda: pipeline.snapshot()["produced"] >= 20))
        pipeline.stop()

        state = pipeline.snapshot()
        self.assertEqual(state["produced"], state["items_saved"])
        self.assertEqual(state["rejected"], 0)
        self.assertEqual(len(self.repository.getItems()), state["items_saved"])
        self.assertFalse(pipeline.is_alive())
        self.assertTrue(any("Zapisano paczkę" in text for text in pipeline.drain_alerts()))

    # Błędna rzadkość daje alert, ale nie zatrzymuje zapisu poprawnego elementu.
    def test_bad_item_is_reported_and_writer_keeps_running(self):
        pipeline = InventoryPipeline(self.repository, producer_count=0, batch_size=1)
        pipeline.start()
        self.assertTrue(pipeline.submit({
            "name": "Uszkodzony przedmiot",
            "weight_kg": 0.1,
            "gold_value": 4,
            "rarity": "Mythic",
        }))
        self.assertTrue(self.wait_until(lambda: pipeline.snapshot()["errors"] == 1))

        self.assertTrue(pipeline.submit({
            "name": "Poprawny przedmiot",
            "weight_kg": 0.1,
            "gold_value": 4,
            "rarity": "Common",
        }))
        self.assertTrue(self.wait_until(lambda: pipeline.snapshot()["items_saved"] == 1))
        pipeline.stop()

        state = pipeline.snapshot()
        alerts = pipeline.drain_alerts()
        self.assertEqual(state["produced"], 2)
        self.assertEqual(state["items_saved"] + state["rejected"], 2)
        self.assertTrue(any("nieznana rzadkość" in text for text in alerts))
        self.assertEqual([item.name for item in self.repository.getItems()], ["Poprawny przedmiot"])
        self.assertFalse(pipeline.is_alive())

    # Pełna kolejka odrzuca zlecenie z alertem zamiast blokować CLI.
    def test_full_queue_is_reported_and_does_not_lose_accepted_items(self):
        pipeline = InventoryPipeline(
            self.repository, producer_count=0, batch_size=1, queue_size=1,
        )
        release_writer = threading.Event()
        writer_started = threading.Event()
        original_save_batch = pipeline._save_batch

        def wait_before_save(connection, batch):
            writer_started.set()
            release_writer.wait(1.0)
            original_save_batch(connection, batch)

        pipeline._save_batch = wait_before_save
        pipeline.start()
        item = {
            "name": "Ruda testowa",
            "weight_kg": 0.1,
            "gold_value": 2,
            "rarity": "Common",
        }
        self.assertTrue(pipeline.submit(item))
        self.assertTrue(writer_started.wait(1.0))
        self.assertTrue(pipeline.submit(item))
        self.assertFalse(pipeline.submit(item, timeout=0))
        release_writer.set()
        pipeline.stop()

        state = pipeline.snapshot()
        alerts = pipeline.drain_alerts()
        self.assertEqual(state["produced"], 2)
        self.assertEqual(state["items_saved"], 2)
        self.assertTrue(any("Kolejka łupu jest pełna" in text for text in alerts))
        self.assertFalse(pipeline.is_alive())

    # Zapis z CLI nie może dostać ID użytego chwilę wcześniej przez kopalnię.
    def test_manual_item_avoids_id_created_by_pipeline(self):
        pipeline = InventoryPipeline(self.repository, producer_count=0, batch_size=1)
        stale_id = self.repository.getNextItemId()
        pipeline.start()
        self.assertTrue(pipeline.submit({
            "name": "Ruda",
            "weight_kg": 0.1,
            "gold_value": 3,
            "rarity": "Common",
        }))
        self.assertTrue(self.wait_until(lambda: pipeline.snapshot()["items_saved"] == 1))
        pipeline.stop()

        manual_item = MiscItem(stale_id, "Mikstura ręczna", 0.1, 5, "Common")
        self.repository.addItem(manual_item)
        items = self.repository.getItems()

        self.assertEqual(len(items), 2)
        self.assertEqual(len({item.item_id for item in items}), 2)


if __name__ == "__main__":
    unittest.main()
