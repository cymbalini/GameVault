from pipeline import InventoryPipeline


class ResourceMiningWorker:
    """Uproszczone API kopalni używane przez menu programu."""

    def __init__(self, repository, inventory_id=None, interval_seconds=5,
                 gold_per_cycle=5, loot_weight_kg=0.25,
                 producer_count=2, batch_size=10):
        # InventoryKeeper jest jednym dedykowanym konsumentem i wątkiem zapisu.
        self.pipeline = InventoryPipeline(
            repository,
            inventory_id=inventory_id,
            interval_seconds=interval_seconds,
            gold_per_cycle=gold_per_cycle,
            loot_weight_kg=loot_weight_kg,
            producer_count=producer_count,
            batch_size=batch_size,
        )

    def start(self):
        self.pipeline.start()

    def stop(self):
        return self.pipeline.stop()

    def is_alive(self):
        return self.pipeline.is_alive()

    def set_inventory_id(self, inventory_id):
        self.pipeline.set_inventory_id(inventory_id)

    def snapshot(self):
        return self.pipeline.snapshot()

    def drain_alerts(self):
        return self.pipeline.drain_alerts()

    def submit(self, item, timeout=0.1):
        return self.pipeline.submit(item, timeout)
