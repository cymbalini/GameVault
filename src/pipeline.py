import math
import queue
import sqlite3
import threading


_STOP = object()


class InventoryKeeper(threading.Thread):
    """Konsument, który jest jedynym wątkiem zapisującym do bazy łupu."""

    def __init__(self, pipeline):
        super().__init__(name="inventory-keeper", daemon=False)
        self.pipeline = pipeline

    def run(self):
        self.pipeline._write_items()


class InventoryPipeline:
    """Producenci przekazują łup kolejką do wątku InventoryKeeper."""

    RARITIES = {"Common", "Rare", "Epic", "Legendary"}
    MINES = [
        ("Ruda złota", "Common"),
        ("Zioła lecznicze", "Rare"),
    ]

    def __init__(self, repository, inventory_id=None, interval_seconds=5.0,
                 gold_per_cycle=5, loot_weight_kg=0.25, producer_count=2,
                 batch_size=10, queue_size=100, flush_every=0.1):
        if producer_count < 0 or batch_size < 1 or queue_size < 1:
            raise ValueError("Liczba producentów, paczka i kolejka mają niepoprawny rozmiar.")
        if interval_seconds < 0 or flush_every <= 0:
            raise ValueError("Odstępy czasu nie mogą być ujemne ani równe zero.")

        self.repository = repository
        self.inventory_id = inventory_id or repository.active_inventory_id
        self.interval_seconds = interval_seconds
        self.gold_per_cycle = gold_per_cycle
        self.loot_weight_kg = loot_weight_kg
        self.producer_count = producer_count
        self.batch_size = batch_size
        self.flush_every = flush_every

        self._inbox = queue.Queue(maxsize=queue_size)
        self._alerts = queue.Queue(maxsize=100)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._producers = []
        self._writer_thread = None
        self._produced = 0
        self._saved = 0
        self._rejected = 0
        self._errors = 0
        self._gold_value_saved = 0.0

    def start(self):
        if self.is_alive():
            return

        self._stop_event.clear()
        self._writer_thread = InventoryKeeper(self)
        self._producers = [
            threading.Thread(
                target=self._produce,
                args=(number,),
                name=f"resource-miner-{number + 1}",
                daemon=False,
            )
            for number in range(self.producer_count)
        ]
        self._writer_thread.start()
        for producer in self._producers:
            producer.start()

    def submit(self, item, timeout=0.1):
        """Dodaje przedmiot do potoku. False oznacza pełną kolejkę."""
        if self._stop_event.is_set() or self._writer_thread is None:
            return False
        try:
            with self._lock:
                self._inbox.put(item, timeout=timeout)
                self._produced += 1
            return True
        except queue.Full:
            self._add_error("Kolejka łupu jest pełna; przedmiot nie został przyjęty.")
            return False

    def stop(self):
        if self._writer_thread is None:
            return True

        self._stop_event.set()
        for producer in self._producers:
            producer.join()

        # Wartownik jest dodany po producentach, więc kolejka najpierw się opróżni.
        self._inbox.put(_STOP)
        self._inbox.join()
        self._writer_thread.join()
        self._writer_thread = None
        return not self.is_alive()

    def is_alive(self):
        threads = self._producers[:]
        if self._writer_thread is not None:
            threads.append(self._writer_thread)
        return any(thread.is_alive() for thread in threads)

    def set_inventory_id(self, inventory_id):
        if self.is_alive():
            raise ValueError("Zatrzymaj potok przed zmianą bohatera.")
        self.inventory_id = int(inventory_id)

    def snapshot(self):
        with self._lock:
            return {
                "inventory_id": self.inventory_id,
                "total_cycles": self._produced,
                "produced": self._produced,
                "items_saved": self._saved,
                "rejected": self._rejected,
                "errors": self._errors,
                "gold_value_saved": self._gold_value_saved,
                "queue_size": self._inbox.qsize(),
                "producer_count": self.producer_count,
                "consumer_count": 1,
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
        mine_name, rarity = self.MINES[producer_number % len(self.MINES)]
        while not self._stop_event.wait(self.interval_seconds):
            item = {
                "name": f"{mine_name} {producer_number + 1}",
                "weight_kg": self.loot_weight_kg,
                "gold_value": self.gold_per_cycle,
                "rarity": rarity,
            }
            self.submit(item)

    def _write_items(self):
        # Połączenie SQLite powstaje i jest używane tylko w tym wątku.
        connection = None
        try:
            connection = self.repository.storage._connect()
            connection.execute("PRAGMA journal_mode = WAL")
            while True:
                try:
                    item = self._inbox.get(timeout=self.flush_every)
                except queue.Empty:
                    continue

                if item is _STOP:
                    try:
                        return
                    finally:
                        self._inbox.task_done()

                batch = [item]
                got_stop = False
                while len(batch) < self.batch_size:
                    try:
                        item = self._inbox.get(timeout=self.flush_every)
                    except queue.Empty:
                        break
                    if item is _STOP:
                        try:
                            got_stop = True
                        finally:
                            self._inbox.task_done()
                        break
                    batch.append(item)

                try:
                    self._save_batch(connection, batch)
                except Exception as error:
                    self._add_error(f"Nie udało się zapisać paczki: {error}")
                finally:
                    for _ in batch:
                        self._inbox.task_done()

                if got_stop:
                    return
        except Exception as error:
            self._add_error(f"Wątek zapisu SQLite zakończył pracę z błędem: {error}")
            self._discard_until_stop()
        finally:
            if connection is not None:
                connection.close()

    def _discard_until_stop(self):
        """Zapewnia task_done także wtedy, gdy nie można otworzyć bazy."""
        while True:
            item = self._inbox.get()
            try:
                if item is _STOP:
                    return
            finally:
                self._inbox.task_done()

    def _save_batch(self, connection, batch):
        with self.repository.storage.write_lock:
            with connection:
                hero = connection.execute(
                    "SELECT max_weight_kg FROM inventories WHERE inventory_id = ?",
                    (self.inventory_id,)
                ).fetchone()
                if hero is None:
                    raise ValueError("Nie znaleziono bohatera dla potoku.")

                current_weight = connection.execute(
                    """SELECT COALESCE(SUM(weight_kg), 0.0)
                       FROM inventory_items WHERE inventory_id = ?""",
                    (self.inventory_id,)
                ).fetchone()[0]
                next_id = connection.execute(
                    "SELECT COALESCE(MAX(item_id), -1) + 1 FROM inventory_items"
                ).fetchone()[0]

                rows = []
                rejected = 0
                saved_value = 0.0
                for item in batch:
                    try:
                        problem = self._get_item_problem(item)
                        if problem:
                            raise ValueError(problem)
                        if current_weight + item["weight_kg"] > hero["max_weight_kg"]:
                            raise ValueError(
                                f"Pominięto {item['name']}: przekroczono udźwig plecaka."
                            )
                    except Exception as error:
                        rejected += 1
                        self._add_error(str(error))
                        continue

                    rows.append((
                        next_id, self.inventory_id, "other", item["name"],
                        item["weight_kg"], item["gold_value"], item["rarity"], 1,
                        None, None, None, None, None, None, None,
                    ))
                    current_weight += item["weight_kg"]
                    saved_value += item["gold_value"]
                    next_id += 1

                if rows:
                    connection.executemany(
                        """INSERT INTO inventory_items
                           (item_id, inventory_id, item_type, name, weight_kg,
                            gold_value, rarity, quantity, base_damage, hit_multiplier,
                            durability_percent, defense_class, equipment_slot,
                            magic_resistance, healing_power)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        rows,
                    )

        with self._lock:
            self._saved += len(rows)
            self._rejected += rejected
            self._gold_value_saved += saved_value
        if rows:
            self._put_alert(f"Zapisano paczkę łupu: {len(rows)} przedmiotów.")

    def _get_item_problem(self, item):
        if not isinstance(item, dict):
            return "Odrzucono łup, który nie jest słownikiem."
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            return "Odrzucono łup bez nazwy."
        if item.get("rarity") not in self.RARITIES:
            return f"Odrzucono {item.get('name')}: nieznana rzadkość."
        for field in ("weight_kg", "gold_value"):
            value = item.get(field)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                return f"Odrzucono {item.get('name')}: błędna wartość {field}."
        return None

    def _add_error(self, message):
        with self._lock:
            self._errors += 1
        self._put_alert(message)

    def _put_alert(self, message):
        try:
            self._alerts.put_nowait(message)
        except queue.Full:
            pass
