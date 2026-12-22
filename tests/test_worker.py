import threading
import time

from worker import ResourceMiningWorker


def test_worker_starts_and_stops_during_long_wait(repository):
    worker = ResourceMiningWorker(
        repository,
        interval_seconds=5.0,
        producer_count=1,
    )
    worker.start()
    try:
        assert worker.is_alive()
        assert worker.snapshot()["is_running"]

        started = time.monotonic()
        assert worker.stop()
        elapsed = time.monotonic() - started

        assert elapsed < 0.5
        assert not worker.is_alive()
    finally:
        worker.stop()


def test_producers_send_loot_to_inventory_keeper(repository, wait_until):
    worker = ResourceMiningWorker(
        repository,
        interval_seconds=0.01,
        producer_count=2,
    )
    worker.start()
    try:
        assert wait_until(lambda: worker.snapshot()["items_saved"] >= 4)
    finally:
        worker.stop()

    items = repository.getItems()
    assert len(items) >= 4
    assert all(
        item.name.startswith(("Ruda złota", "Zioła lecznicze"))
        for item in items
    )
    assert worker.snapshot()["total_cycles"] > 0


def test_shared_counter_snapshots_stay_consistent(repository, wait_until):
    worker = ResourceMiningWorker(
        repository,
        interval_seconds=0.001,
        producer_count=3,
    )
    errors = []
    worker.start()
    try:
        assert wait_until(lambda: worker.snapshot()["items_saved"] >= 5)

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
    finally:
        worker.stop()

    assert errors == []
    assert len(repository.getItems()) == worker.snapshot()["items_saved"]


def test_batch_writer_rejects_items_over_backpack_limit(repository, storage):
    state = storage.load()
    state["max_weight_kg"] = 0.5
    storage.save(state, make_backup=False)

    worker = ResourceMiningWorker(repository, producer_count=0)
    worker.start()
    try:
        for number in range(3):
            accepted = worker.submit({
                "name": f"Ruda {number + 1}",
                "weight_kg": 0.25,
                "gold_value": 3,
                "rarity": "Common",
            })
            assert accepted
    finally:
        worker.stop()

    state = worker.snapshot()
    assert state["items_saved"] == 2
    assert state["rejected"] == 1
    assert len(repository.getItems()) == 2
