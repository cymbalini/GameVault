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
from repository import GameRepository
from worker import ResourceMiningWorker


class ResourceMiningWorkerTests(unittest.TestCase):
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

    # 1. start() uruchamia wątki, a Event pozwala przerwać długi interwał.
    def test_worker_starts_and_stops_immediately_during_long_wait(self):
        worker = ResourceMiningWorker(
            self.repository, interval_seconds=5.0, producer_count=1
        )
        worker.start()
        self.assertTrue(worker.is_alive())
        self.assertTrue(worker.snapshot()["is_running"])

        started = time.monotonic()
        stopped = worker.stop()
        elapsed = time.monotonic() - started

        self.assertTrue(stopped)
        self.assertLess(elapsed, 0.5)
        self.assertFalse(worker.is_alive())

    # 2. Dwóch producentów przekazuje łup przez kolejkę do InventoryKeeper.
    def test_producers_send_loot_through_queue_to_consumers(self):
        worker = ResourceMiningWorker(
            self.repository, interval_seconds=0.01,
            producer_count=2,
        )
        worker.start()
        self.assertTrue(self.wait_until(lambda: worker.snapshot()["items_saved"] >= 4))
        worker.stop()

        items = self.repository.getItems()
        self.assertGreaterEqual(len(items), 4)
        self.assertTrue(any("Ruda złota" in item.name for item in items))
        self.assertGreater(worker.snapshot()["total_cycles"], 0)

    # 3. Lock zapewnia spójny odczyt liczników podczas wielu zapisów.
    def test_shared_counter_snapshots_stay_consistent(self):
        worker = ResourceMiningWorker(
            self.repository, interval_seconds=0.001,
            producer_count=3,
        )
        worker.start()
        self.assertTrue(self.wait_until(lambda: worker.snapshot()["items_saved"] >= 5))

        errors = []

        def read_state_many_times():
            previous_cycles = 0
            for _ in range(500):
                state = worker.snapshot()
                if state["total_cycles"] < previous_cycles:
                    errors.append("Licznik cykli zmalał")
                if state["items_saved"] > state["total_cycles"]:
                    errors.append("Zapisano więcej przedmiotów niż wyprodukowano")
                previous_cycles = state["total_cycles"]

        readers = [threading.Thread(target=read_state_many_times) for _ in range(4)]
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
        worker.stop()

        saved_count = len(self.repository.getItems())
        self.assertEqual(errors, [])
        self.assertEqual(saved_count, worker.snapshot()["items_saved"])

    # 4. Konsument pilnuje limitu udźwigu również przy zapisie całej paczki.
    def test_batch_writer_rejects_items_over_backpack_limit(self):
        state = self.repository.storage.load()
        state["max_weight_kg"] = 0.5
        self.repository.storage.save(state, make_backup=False)

        worker = ResourceMiningWorker(self.repository, producer_count=0)
        worker.start()
        for number in range(3):
            accepted = worker.submit({
                "name": f"Ruda {number + 1}",
                "weight_kg": 0.25,
                "gold_value": 3,
                "rarity": "Common",
            })
            self.assertTrue(accepted)
        worker.stop()

        state = worker.snapshot()
        self.assertEqual(state["items_saved"], 2)
        self.assertEqual(state["rejected"], 1)
        self.assertEqual(len(self.repository.getItems()), 2)


if __name__ == "__main__":
    unittest.main()
