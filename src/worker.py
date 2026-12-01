import queue
import sqlite3
import threading


class ResourceMiningWorker:
    """W tle zbiera rudę, pilnując wolnego miejsca w plecaku bohatera."""

    def __init__(self, repository, inventory_id=None, interval_seconds=5,
                 gold_per_cycle=5, loot_weight_kg=0.25):
        self.repository = repository
        self.inventory_id = inventory_id or repository.active_inventory_id
        self.interval_seconds = interval_seconds
        self.gold_per_cycle = gold_per_cycle
        self.loot_weight_kg = loot_weight_kg

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._alerts = queue.Queue(maxsize=100)
        self._thread = None
        self._pending_gold = 0
        self._pending_weight_kg = 0.0
        self._total_cycles = 0
        self._full_alert_active = False

    def start(self):
        """Uruchamia pojedynczy wątek wydobywający zasoby."""
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="resource-mining-worker",
            daemon=False,
        )
        self._thread.start()

    def stop(self):
        """Wysyła sygnał stop i czeka krótko na zakończenie wątku."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=0.4)
        return not self.is_alive()

    def is_alive(self):
        """Informuje, czy wątek wydobycia nadal działa."""
        return self._thread is not None and self._thread.is_alive()

    def set_inventory_id(self, inventory_id):
        if self._thread is not None and self._thread.is_alive():
            raise ValueError("Zatrzymaj wydobycie przed zmianą bohatera.")
        with self._lock:
            if self._pending_gold and int(inventory_id) != self.inventory_id:
                raise ValueError("Najpierw odbierz zebrane złoto.")
            self.inventory_id = int(inventory_id)

    def snapshot(self):
        """Zwraca spójny podgląd stanu chroniony blokadą."""
        with self._lock:
            return {
                "inventory_id": self.inventory_id,
                "pending_gold": self._pending_gold,
                "pending_weight_kg": self._pending_weight_kg,
                "total_cycles": self._total_cycles,
                "is_running": self.is_alive(),
            }

    def drain_alerts(self):
        messages = []
        while True:
            try:
                messages.append(self._alerts.get_nowait())
            except queue.Empty:
                return messages

    def collect_gold(self):
        """Przenosi zebrane złoto do bohatera i zwalnia miejsce na nowy łup."""
        with self._lock:
            amount = self._pending_gold
            self._pending_gold = 0
            self._pending_weight_kg = 0.0
            self._full_alert_active = False
        return amount

    def _run(self):
        while not self._stop_event.wait(self.interval_seconds):
            try:
                self._mine_once()
            except (sqlite3.Error, ValueError) as error:
                self._put_alert(f"Wydobycie wstrzymane: {error}")

    def _mine_once(self):
        heroes = self.repository.getHeroSummaries()
        hero = next(
            (row for row in heroes if row["inventory_id"] == self.inventory_id),
            None,
        )
        if hero is None:
            raise ValueError("Nie znaleziono bohatera dla pracownika kopalni.")

        with self._lock:
            pending_weight = self._pending_weight_kg
            fits = (
                hero["total_weight_kg"] + pending_weight + self.loot_weight_kg
                <= hero["max_weight_kg"]
            )
            if fits:
                self._pending_gold += self.gold_per_cycle
                self._pending_weight_kg += self.loot_weight_kg
                self._total_cycles += 1
                self._full_alert_active = False
                message = (
                    f"Wydobyto rudę: +{self.gold_per_cycle} zlota, "
                    f"masa łupu {self.loot_weight_kg:.2f} kg."
                )
            elif not self._full_alert_active:
                self._full_alert_active = True
                message = "Kopalnia wstrzymała wydobycie: brak wolnego miejsca w plecaku."
            else:
                return

        self._put_alert(message)

    def _put_alert(self, message):
        try:
            self._alerts.put_nowait(message)
        except queue.Full:
            # Stare powiadomienia nie mogą zatrzymać pracy wątku.
            pass
