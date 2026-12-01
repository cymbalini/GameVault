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

    def wait_until(self, condition, timeout=1.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return True
            threading.Event().wait(0.005)
        return condition()

    # 1. Start: is_alive() potwierdza, że start() uruchomił osobny wątek.
    # 4. Event: mimo interwału 5 s stop() ma zakończyć wątek w czasie < 0,5 s.
    def test_worker_starts_and_stops_immediately_during_long_wait(self):
        worker = ResourceMiningWorker(self.repository, interval_seconds=5.0)
        worker.start()
        self.assertTrue(worker.is_alive())
        self.assertTrue(worker.snapshot()["is_running"])

        started = time.monotonic()
        stopped = worker.stop()
        elapsed = time.monotonic() - started

        self.assertTrue(stopped)
        self.assertLess(elapsed, 0.5)
        self.assertFalse(worker.is_alive())
        self.assertFalse(worker.snapshot()["is_running"])

    # 2. Praca w tle: worker generuje łup i przekazuje logi przez queue.Queue.
    def test_worker_collects_loot_and_sends_queue_messages(self):
        worker = ResourceMiningWorker(
            self.repository, interval_seconds=0.01, gold_per_cycle=3
        )
        worker.start()
        self.assertTrue(self.wait_until(lambda: worker.snapshot()["total_cycles"] >= 2))

        messages = worker.drain_alerts()
        state = worker.snapshot()
        worker.stop()

        self.assertTrue(any("Wydobyto rudę" in message for message in messages))
        self.assertEqual(state["pending_gold"], state["total_cycles"] * 3)
        self.assertAlmostEqual(state["pending_weight_kg"], state["total_cycles"] * 0.25)

    # 3. Race condition: kilka wątków czyta stan, gdy worker aktualizuje licznik.
    # Lock powinien zapewnić spójność złota, masy łupu i liczby cykli.
    def test_shared_counter_snapshots_stay_consistent(self):
        worker = ResourceMiningWorker(
            self.repository, interval_seconds=0.001, gold_per_cycle=2
        )
        worker.start()
        self.assertTrue(self.wait_until(lambda: worker.snapshot()["total_cycles"] >= 1))

        errors = []

        def read_state_many_times():
            for _ in range(500):
                state = worker.snapshot()
                if state["pending_gold"] != state["total_cycles"] * 2:
                    errors.append("Niepoprawna suma złota")
                expected_weight = state["total_cycles"] * 0.25
                if abs(state["pending_weight_kg"] - expected_weight) > 0.000001:
                    errors.append("Niepoprawna masa łupu")

        readers = [threading.Thread(target=read_state_many_times) for _ in range(4)]
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
        worker.stop()

        self.assertEqual(errors, [])

if __name__ == "__main__":
    unittest.main()
