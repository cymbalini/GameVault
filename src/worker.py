import queue
import threading


_STOP = object()


class ResourceMiningWorker:
    """Wątki producentów tworzą łup, a konsumenci zapisują go paczkami."""

    def __init__(self, repository, inventory_id=None, interval_seconds=5,
                 gold_per_cycle=5, loot_weight_kg=0.25,
                 producer_count=2, consumer_count=2, batch_size=10):
        self.repository = repository
        self.inventory_id = inventory_id or repository.active_inventory_id
        self.interval_seconds = interval_seconds
        self.gold_per_cycle = gold_per_cycle
        self.loot_weight_kg = loot_weight_kg
        self.producer_count = producer_count
        self.consumer_count = consumer_count
        self.batch_size = batch_size

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._items = queue.Queue(maxsize=100)
        self._alerts = queue.Queue(maxsize=100)
        self._producers = []
        self._consumers = []
        self._writer = None
        self._total_cycles = 0
        self._items_saved = 0
        self._gold_value_saved = 0.0

    def start(self):
        if self.is_alive():
            return

        self._stop_event.clear()
        self._writer = self.repository.storage.create_batch_writer()
        self._consumers = [
            threading.Thread(
                target=self._consume,
                name=f"mining-consumer-{number}",
                daemon=False,
            )
            for number in range(self.consumer_count)
        ]
        self._producers = [
            threading.Thread(
                target=self._produce,
                args=(number,),
                name=f"mining-producer-{number}",
                daemon=False,
            )
            for number in range(self.producer_count)
        ]
        for thread in self._consumers + self._producers:
            thread.start()

    def stop(self):
        self._stop_event.set()
        for producer in self._producers:
            producer.join()

        # Wartowniki są wysyłane dopiero po zatrzymaniu producentów.
        for _ in self._consumers:
            self._items.put(_STOP)
        for consumer in self._consumers:
            consumer.join()

        if self._writer is not None:
            self._writer.close()
            self._writer = None
        return not self.is_alive()

    def is_alive(self):
        return any(thread.is_alive() for thread in self._producers + self._consumers)

    def set_inventory_id(self, inventory_id):
        if self.is_alive():
            raise ValueError("Zatrzymaj wydobycie przed zmianą bohatera.")
        self.inventory_id = int(inventory_id)

    def snapshot(self):
        with self._lock:
            return {
                "inventory_id": self.inventory_id,
                "total_cycles": self._total_cycles,
                "items_saved": self._items_saved,
                "gold_value_saved": self._gold_value_saved,
                "queue_size": self._items.qsize(),
                "producer_count": self.producer_count,
                "consumer_count": self.consumer_count,
                "is_running": self.is_alive(),
            }

    def drain_alerts(self):
        messages = []
        while True:
            try:
                messages.append(self._alerts.get_nowait())
            except queue.Empty:
                return messages

    def _produce(self, producer_number):
        while not self._stop_event.wait(self.interval_seconds):
            item = {
                "name": f"Ruda z kopalni {producer_number + 1}",
                "weight_kg": self.loot_weight_kg,
                "gold_value": self.gold_per_cycle,
            }
            try:
                with self._lock:
                    # The cycle count is updated before a consumer can save this item.
                    self._items.put(item, timeout=0.1)
                    self._total_cycles += 1
            except queue.Full:
                self._put_alert("Kolejka łupu jest pełna; pominięto cykl wydobycia.")

    def _consume(self):
        while True:
            first = self._items.get()
            if first is _STOP:
                self._items.task_done()
                return

            batch = [first]
            found_stop = False
            while len(batch) < self.batch_size:
                try:
                    item = self._items.get_nowait()
                except queue.Empty:
                    break
                if item is _STOP:
                    self._items.task_done()
                    found_stop = True
                    break
                batch.append(item)

            try:
                saved, rejected, saved_value = self._writer.add_mined_items(
                    self.inventory_id, batch
                )
                with self._lock:
                    self._items_saved += saved
                    self._gold_value_saved += saved_value
                if saved:
                    self._put_alert(f"Zapisano paczkę łupu: {saved} przedmiotów.")
                if rejected:
                    self._put_alert(
                        f"Pominięto {rejected} przedmiotów: przekroczony udźwig plecaka."
                    )
            except Exception as error:
                # Błąd jednego zapisu nie kończy po cichu pracy konsumenta.
                self._put_alert(f"Nie udało się zapisać paczki łupu: {error}")
            finally:
                for _ in batch:
                    self._items.task_done()

            if found_stop:
                return

    def _put_alert(self, message):
        try:
            self._alerts.put_nowait(message)
        except queue.Full:
            pass
