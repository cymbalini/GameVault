import threading

from pipeline import InventoryPipeline
from src.models import MiscItem


def test_pipeline_saves_all_produced_items_in_batches(repository, wait_until):
    pipeline = InventoryPipeline(
        repository,
        interval_seconds=0.002,
        producer_count=2,
        batch_size=8,
    )
    pipeline.start()
    try:
        assert wait_until(lambda: pipeline.snapshot()["produced"] >= 20)
    finally:
        pipeline.stop()

    state = pipeline.snapshot()
    assert state["produced"] == state["items_saved"]
    assert state["rejected"] == 0
    assert len(repository.getItems()) == state["items_saved"]
    assert not pipeline.is_alive()
    assert any("Zapisano paczkę" in text for text in pipeline.drain_alerts())


def test_bad_item_is_reported_and_writer_keeps_running(repository, wait_until):
    pipeline = InventoryPipeline(repository, producer_count=0, batch_size=1)
    pipeline.start()
    try:
        assert pipeline.submit({
            "name": "Uszkodzony przedmiot",
            "weight_kg": 0.1,
            "gold_value": 4,
            "rarity": "Mythic",
        })
        assert wait_until(lambda: pipeline.snapshot()["errors"] == 1)

        assert pipeline.submit({
            "name": "Poprawny przedmiot",
            "weight_kg": 0.1,
            "gold_value": 4,
            "rarity": "Common",
        })
        assert wait_until(lambda: pipeline.snapshot()["items_saved"] == 1)
    finally:
        pipeline.stop()

    state = pipeline.snapshot()
    alerts = pipeline.drain_alerts()
    assert state["produced"] == 2
    assert state["items_saved"] + state["rejected"] == 2
    assert any("nieznana rzadkość" in text for text in alerts)
    assert [item.name for item in repository.getItems()] == ["Poprawny przedmiot"]
    assert not pipeline.is_alive()


def test_full_queue_is_reported_and_accepted_items_are_saved(
    repository, monkeypatch
):
    pipeline = InventoryPipeline(
        repository,
        producer_count=0,
        batch_size=1,
        queue_size=1,
    )
    release_writer = threading.Event()
    writer_started = threading.Event()
    original_save_batch = pipeline._save_batch

    def wait_before_save(connection, batch):
        writer_started.set()
        release_writer.wait(1.0)
        original_save_batch(connection, batch)

    monkeypatch.setattr(pipeline, "_save_batch", wait_before_save)
    pipeline.start()
    item = {
        "name": "Ruda testowa",
        "weight_kg": 0.1,
        "gold_value": 2,
        "rarity": "Common",
    }
    try:
        assert pipeline.submit(item)
        assert writer_started.wait(1.0)
        assert pipeline.submit(item)
        assert not pipeline.submit(item, timeout=0)
    finally:
        release_writer.set()
        pipeline.stop()

    state = pipeline.snapshot()
    alerts = pipeline.drain_alerts()
    assert state["produced"] == 2
    assert state["items_saved"] == 2
    assert any("Kolejka łupu jest pełna" in text for text in alerts)
    assert not pipeline.is_alive()


def test_manual_item_avoids_id_created_by_pipeline(repository, wait_until):
    pipeline = InventoryPipeline(repository, producer_count=0, batch_size=1)
    stale_id = repository.getNextItemId()
    pipeline.start()
    try:
        assert pipeline.submit({
            "name": "Ruda",
            "weight_kg": 0.1,
            "gold_value": 3,
            "rarity": "Common",
        })
        assert wait_until(lambda: pipeline.snapshot()["items_saved"] == 1)
    finally:
        pipeline.stop()

    manual_item = MiscItem(stale_id, "Mikstura ręczna", 0.1, 5, "Common")
    repository.addItem(manual_item)
    items = repository.getItems()

    assert len(items) == 2
    assert len({item.item_id for item in items}) == 2
