import queue
import sqlite3
import threading


class InventoryMonitor:
    """Sprawdza w tle, czy plecak zbliża się do limitu wagi."""

    WARNING_LEVEL = 0.8

    def __init__(self, repository, interval_seconds=5):
        self.repository = repository
        self.interval_seconds = interval_seconds
        self.messages = queue.Queue()
        self._stop_event = threading.Event()
        self._reported_heroes = set()
        self._thread = threading.Thread(
            target=self._check_loop,
            name="GameVaultInventoryMonitor",
            daemon=True,
        )

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread.is_alive():
            self._thread.join()

    def _check_loop(self):
        while not self._stop_event.is_set():
            try:
                self._check_heroes()
            except sqlite3.Error as error:
                self.messages.put({"type": "database_error", "message": str(error)})

            # Event.wait pozwala natychmiast zatrzymać pętlę po sygnale stop.
            self._stop_event.wait(self.interval_seconds)

    def _check_heroes(self):
        heroes = self.repository.getHeroSummaries()
        current_warnings = set()

        for hero in heroes:
            ratio = hero["total_weight_kg"] / hero["max_weight_kg"]
            hero_id = hero["inventory_id"]
            if ratio >= self.WARNING_LEVEL:
                current_warnings.add(hero_id)
                if hero_id not in self._reported_heroes:
                    self.messages.put({
                        "type": "weight_warning",
                        "hero_id": hero_id,
                        "character_name": hero["character_name"],
                        "total_weight_kg": hero["total_weight_kg"],
                        "max_weight_kg": hero["max_weight_kg"],
                    })

        # Kolejne ostrzeżenie pojawi się dopiero po zejściu poniżej progu
        # i ponownym zbliżeniu się do limitu.
        self._reported_heroes = current_warnings
