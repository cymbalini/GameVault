import hashlib
import json
import math
import shutil
import sqlite3
import threading
from pathlib import Path


class SQLiteStorage:

    SECRET_SALT = "GameVault_RPG_Salt_123!"

    def __init__(self, file_path="data/gamevault.db",
                 backup_path="data/backup/gamevault.db.bak",
                 legacy_json_path="data/inventory.json"):
        source_folder = Path(__file__).resolve().parent
        self.file_path = self._absolute_path(file_path, source_folder)
        self.backup_path = self._absolute_path(backup_path, source_folder)
        self.legacy_json_path = self._absolute_path(legacy_json_path, source_folder)
        self.write_lock = threading.RLock()

    def create_batch_writer(self):
        return ThreadSafeBatchWriter(self)

    def _absolute_path(self, path, source_folder):
        path = Path(path)
        return path if path.is_absolute() else source_folder / path

    def _gold_hash(self, gold):
        try:
            number = float(gold)
            if number.is_integer():
                gold = int(number)
        except (TypeError, ValueError):
            pass
        value = f"{gold}{self.SECRET_SALT}"
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _connect(self):
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        # Każda metoda tworzy i zamyka własne połączenie w swoim wątku.
        connection = sqlite3.connect(self.file_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _create_tables(self, connection):
        connection.execute("""
            CREATE TABLE IF NOT EXISTS inventories (
                inventory_id INTEGER PRIMARY KEY,
                character_name TEXT NOT NULL,
                max_weight_kg REAL NOT NULL CHECK (max_weight_kg > 0),
                gold REAL NOT NULL DEFAULT 0,
                gold_hash TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS inventory_items (
                item_id INTEGER PRIMARY KEY,
                inventory_id INTEGER NOT NULL,
                item_type TEXT NOT NULL,
                name TEXT NOT NULL,
                weight_kg REAL NOT NULL CHECK (weight_kg >= 0),
                gold_value REAL NOT NULL CHECK (gold_value >= 0),
                rarity TEXT NOT NULL CHECK (rarity IN ('Common', 'Rare', 'Epic', 'Legendary')),
                quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
                base_damage REAL,
                hit_multiplier REAL,
                durability_percent REAL,
                defense_class INTEGER,
                equipment_slot TEXT,
                magic_resistance REAL,
                healing_power INTEGER,
                FOREIGN KEY (inventory_id) REFERENCES inventories(inventory_id) ON DELETE CASCADE
            )
        """)

    def load(self, inventory_id=1):
        connection = self._connect()
        try:
            self._create_tables(connection)
            row = connection.execute(
                "SELECT COUNT(*) AS amount FROM inventories"
            ).fetchone()
            if row["amount"] == 0 and inventory_id == 1:
                self._migrate_into_database(connection)
            self._remove_old_tables(connection)

            state_row = connection.execute(
                "SELECT * FROM inventories WHERE inventory_id = ?", (inventory_id,)
            ).fetchone()
            if state_row is None:
                if inventory_id != 1 or row["amount"] != 0:
                    raise ValueError(f"Nie znaleziono bohatera o ID {inventory_id}.")
                state = {"gold": 0, "inventory": [], "max_weight_kg": 200,
                         "character_name": "Bohater"}
                with connection:
                    self._write_state(connection, state, inventory_id)
                state_row = connection.execute(
                    "SELECT * FROM inventories WHERE inventory_id = ?", (inventory_id,)
                ).fetchone()

            state = {
                "gold": state_row["gold"], "gold_hash": state_row["gold_hash"],
                "max_weight_kg": state_row["max_weight_kg"],
                "character_name": state_row["character_name"], "inventory": [],
            }
            rows = connection.execute(
                "SELECT * FROM inventory_items WHERE inventory_id = ? ORDER BY item_id",
                (inventory_id,)
            ).fetchall()
            for row in rows:
                item = {"item_id": row["item_id"], "type": row["item_type"],
                        "name": row["name"], "weight_kg": row["weight_kg"],
                        "gold_value": row["gold_value"], "rarity": row["rarity"]}
                if row["quantity"] != 1:
                    item["count"] = row["quantity"]
                for field in ("base_damage", "hit_multiplier", "durability_percent",
                              "defense_class", "equipment_slot", "magic_resistance",
                              "healing_power"):
                    if row[field] is not None:
                        item[field] = row[field]
                state["inventory"].append(item)
        finally:
            connection.close()

        if state["gold_hash"] != self._gold_hash(state["gold"]):
            print("UWAGA: Wykryto zmianę złota. Złoto zostaje wyzerowane.")
            state["gold"] = 0
            self.save(state, make_backup=False, inventory_id=inventory_id)
        return state

    def get_heroes(self):
        connection = self._connect()
        try:
            self._create_tables(connection)
            rows = connection.execute(
                "SELECT inventory_id, character_name, max_weight_kg, gold "
                "FROM inventories ORDER BY inventory_id"
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def create_hero(self, character_name, max_weight_kg):
        character_name = str(character_name).strip()
        max_weight_kg = float(max_weight_kg)
        if not character_name:
            raise ValueError("Nazwa bohatera nie może być pusta.")
        if not math.isfinite(max_weight_kg) or max_weight_kg <= 0:
            raise ValueError("Udźwig musi być większy od zera.")

        connection = self._connect()
        try:
            self._create_tables(connection)
            with self.write_lock:
                with connection:
                    cursor = connection.execute(
                        """INSERT INTO inventories
                           (character_name, max_weight_kg, gold, gold_hash)
                           VALUES (?, ?, ?, ?)""",
                        (character_name, max_weight_kg, 0, self._gold_hash(0))
                    )
                    return cursor.lastrowid
        finally:
            connection.close()

    def get_next_item_id(self):
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT COALESCE(MAX(item_id), -1) + 1 AS next_id FROM inventory_items"
            ).fetchone()
            return row["next_id"]
        finally:
            connection.close()

    def _migrate_into_database(self, connection):
        old_state = None
        old_tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
        ).fetchall()}
        if "game_state" in old_tables:
            row = connection.execute("SELECT gold FROM game_state WHERE id = ?", (1,)).fetchone()
            if row is not None:
                items = []
                if "items" in old_tables:
                    for old_item in connection.execute("SELECT * FROM items").fetchall():
                        item = dict(old_item)
                        item["type"] = item.get("item_type", "other")
                        items.append(item)
                old_state = {"gold": row["gold"], "inventory": items}
        if old_state is None:
            old_state = self._read_legacy_json()
        if old_state is None:
            return

        try:
            with connection:
                self._write_state(connection, old_state)
                if "items" in old_tables:
                    connection.execute("DROP TABLE items")
                if "game_state" in old_tables:
                    connection.execute("DROP TABLE game_state")
            if self.legacy_json_path.exists():
                archive = self.legacy_json_path.with_suffix(self.legacy_json_path.suffix + ".bak")
                if not archive.exists():
                    shutil.copy2(self.legacy_json_path, archive)
        except (sqlite3.Error, OSError, KeyError, TypeError, ValueError) as error:
            print(f"Nie udało się przenieść starego zapisu: {error}")

    def _remove_old_tables(self, connection):
        """Czyści stary schemat po przeniesieniu danych do nowych tabel."""
        inventory_exists = connection.execute(
            "SELECT 1 FROM inventories WHERE inventory_id = ?", (1,)
        ).fetchone()
        if inventory_exists is None:
            return
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
        ).fetchall()}
        with connection:
            if "items" in tables:
                connection.execute("DROP TABLE items")
            if "game_state" in tables:
                connection.execute("DROP TABLE game_state")

    def _write_state(self, connection, state, inventory_id=1):
        gold = state.get("gold", 0)
        connection.execute(
            """INSERT INTO inventories
               (inventory_id, character_name, max_weight_kg, gold, gold_hash)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(inventory_id) DO UPDATE SET
               character_name=excluded.character_name,
               max_weight_kg=excluded.max_weight_kg,
               gold=excluded.gold, gold_hash=excluded.gold_hash""",
            (inventory_id, state.get("character_name", "Bohater"),
             float(state.get("max_weight_kg", 200)), gold, self._gold_hash(gold))
        )
        connection.execute("DELETE FROM inventory_items WHERE inventory_id = ?", (inventory_id,))
        for item in state.get("inventory", []):
            self._insert_item(connection, item, inventory_id)

    def save(self, state, make_backup=True, inventory_id=1):
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.write_lock:
            if make_backup and self.file_path.exists():
                self.backup_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(self.file_path, self.backup_path)
                except OSError:
                    print("Nie udało się utworzyć kopii bazy SQLite.")
            connection = self._connect()
            try:
                self._create_tables(connection)
                with connection:
                    self._write_state(connection, state, inventory_id)
            finally:
                connection.close()

    def get_inventory_statistics(self, inventory_id=1, min_total_gold=0):
        """Zwraca statystyki ekwipunku pogrupowane według rzadkości."""
        connection = self._connect()
        try:
            rows = connection.execute(
                """SELECT inventory_items.rarity,
                          COUNT(inventory_items.item_id) AS item_count,
                          COALESCE(SUM(inventory_items.weight_kg), 0.0) AS total_weight_kg,
                          COALESCE(SUM(inventory_items.gold_value), 0.0) AS total_gold_value,
                          COALESCE(AVG(inventory_items.gold_value), 0.0) AS average_gold_value
                   FROM inventories
                   LEFT JOIN inventory_items
                     ON inventory_items.inventory_id = inventories.inventory_id
                   WHERE inventories.inventory_id = ?
                   GROUP BY inventory_items.rarity
                   HAVING COALESCE(SUM(inventory_items.gold_value), 0.0) >= ?
                   ORDER BY inventory_items.rarity""",
                (inventory_id, min_total_gold)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def get_hero_summaries(self, min_total_gold=0):
        """Raportuje wagę, wartość i wolny udźwig każdego bohatera."""
        connection = self._connect()
        try:
            rows = connection.execute(
                """SELECT inventories.inventory_id,
                          inventories.character_name,
                          inventories.max_weight_kg,
                          COALESCE(SUM(inventory_items.weight_kg), 0.0) AS total_weight_kg,
                          COALESCE(SUM(inventory_items.gold_value), 0.0) AS total_gold_value,
                          inventories.max_weight_kg -
                              COALESCE(SUM(inventory_items.weight_kg), 0.0) AS free_weight_kg
                   FROM inventories
                   LEFT JOIN inventory_items
                     ON inventory_items.inventory_id = inventories.inventory_id
                   GROUP BY inventories.inventory_id, inventories.character_name,
                            inventories.max_weight_kg
                   HAVING COALESCE(SUM(inventory_items.gold_value), 0.0) >= ?
                       OR COALESCE(SUM(inventory_items.weight_kg), 0.0) >
                          inventories.max_weight_kg
                   ORDER BY inventories.inventory_id""",
                (min_total_gold,)
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def search_items(self, inventory_id, phrase, rarity, min_gold_value, sort_by):
        """Wyszukuje przedmioty. Dane użytkownika są zawsze parametrami SQL."""
        allowed_sort_columns = {
            "name": "name",
            "weight_kg": "weight_kg",
            "gold_value": "gold_value",
            "rarity": "rarity",
            "item_type": "item_type",
        }
        if sort_by not in allowed_sort_columns:
            raise ValueError("Niedozwolona kolumna sortowania.")

        sql = """SELECT item_id, item_type AS type, name, weight_kg, gold_value,
                        rarity, base_damage, hit_multiplier, durability_percent,
                        defense_class, equipment_slot, magic_resistance, healing_power,
                        quantity AS count
                 FROM inventory_items
                 WHERE inventory_id = :inventory_id
                   AND name LIKE :pattern
                   AND gold_value >= :min_gold_value"""
        parameters = {
            "inventory_id": inventory_id,
            "pattern": f"%{phrase}%",
            "min_gold_value": min_gold_value,
        }
        if rarity is not None:
            sql += " AND rarity = :rarity"
            parameters["rarity"] = rarity
        sql += f" ORDER BY {allowed_sort_columns[sort_by]} ASC"

        connection = self._connect()
        try:
            rows = connection.execute(sql, parameters).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def transfer_item(self, item_id, source_inventory_id, target_inventory_id):
        """Przenosi przedmiot atomowo i cofa operację, jeśli nie mieści się w plecaku."""
        if source_inventory_id == target_inventory_id:
            raise ValueError("Wybierz innego bohatera jako cel transferu.")

        connection = self._connect()
        try:
            with self.write_lock:
                with connection:
                    item = connection.execute(
                        """SELECT weight_kg FROM inventory_items
                           WHERE item_id = ? AND inventory_id = ?""",
                        (item_id, source_inventory_id)
                    ).fetchone()
                    target = connection.execute(
                        "SELECT max_weight_kg FROM inventories WHERE inventory_id = ?",
                        (target_inventory_id,)
                    ).fetchone()
                    if item is None:
                        raise ValueError("Nie znaleziono przedmiotu w aktywnym ekwipunku.")
                    if target is None:
                        raise ValueError("Nie znaleziono bohatera docelowego.")

                    connection.execute(
                        """UPDATE inventory_items SET inventory_id = ?
                           WHERE item_id = ? AND inventory_id = ?""",
                        (target_inventory_id, item_id, source_inventory_id)
                    )
                    target_weight = connection.execute(
                        """SELECT COALESCE(SUM(weight_kg), 0.0)
                           FROM inventory_items WHERE inventory_id = ?""",
                        (target_inventory_id,)
                    ).fetchone()[0]
                    if target_weight > target["max_weight_kg"]:
                        raise ValueError("Przedmiot przekroczyłby udźwig bohatera docelowego.")
        finally:
            connection.close()

    def _insert_item(self, connection, item, inventory_id=1):
        item_type = str(item.get("type", item.get("item_type", "other"))).lower()
        if item_type in {"item", "miscitem"}:
            item_type = "other"
        values = (item.get("item_id", item.get("id")), inventory_id, item_type, item["name"],
                  item.get("weight_kg", item.get("weight")),
                  item.get("gold_value", item.get("value")), item["rarity"],
                  int(item.get("quantity", item.get("count", 1))),
                  item.get("base_damage", item.get("damage")), item.get("hit_multiplier", 1.0),
                  item.get("durability_percent", 100),
                  item.get("defense_class", item.get("defense")), item.get("equipment_slot"),
                  item.get("magic_resistance"), item.get("healing_power"))
        connection.execute(
            """INSERT INTO inventory_items
               (item_id, inventory_id, item_type, name, weight_kg, gold_value,
                rarity, quantity, base_damage, hit_multiplier, durability_percent,
                defense_class, equipment_slot, magic_resistance, healing_power)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            values
        )

    def _read_legacy_json(self):
        if not self.legacy_json_path.exists():
            return None
        try:
            with open(self.legacy_json_path, "r", encoding="utf-8") as file:
                state = json.load(file)
            return state if type(state) is dict else None
        except (json.JSONDecodeError, OSError):
            print("Nie udało się odczytać starego zapisu JSON.")
            return None

    def recover(self):
        if self.backup_path.exists():
            try:
                shutil.copy2(self.backup_path, self.file_path)
                print("Przywrócono bazę z kopii zapasowej.")
                return self.load()
            except OSError:
                print("Nie udało się przywrócić kopii bazy SQLite.")
        return self.load()


class ThreadSafeBatchWriter:
    """Współdzielone połączenie SQLite do paczkowego zapisu łupu z wątków."""

    def __init__(self, storage):
        self.storage = storage
        self._lock = storage.write_lock
        self._connection = sqlite3.connect(
            storage.file_path, timeout=5, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        storage._create_tables(self._connection)
        self._connection.commit()

    def add_mined_items(self, inventory_id, items):
        """Zapisuje to, co mieści się w plecaku, w jednej transakcji."""
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                hero = self._connection.execute(
                    "SELECT max_weight_kg FROM inventories WHERE inventory_id = ?",
                    (inventory_id,)
                ).fetchone()
                if hero is None:
                    raise ValueError("Nie znaleziono bohatera dla pracownika kopalni.")

                current_weight = self._connection.execute(
                    """SELECT COALESCE(SUM(weight_kg), 0.0)
                       FROM inventory_items WHERE inventory_id = ?""",
                    (inventory_id,)
                ).fetchone()[0]
                next_id = self._connection.execute(
                    "SELECT COALESCE(MAX(item_id), -1) + 1 FROM inventory_items"
                ).fetchone()[0]

                rows = []
                rejected = 0
                saved_value = 0.0
                for item in items:
                    if current_weight + item["weight_kg"] > hero["max_weight_kg"]:
                        rejected += 1
                        continue
                    rows.append((
                        next_id, inventory_id, "other", item["name"],
                        item["weight_kg"], item["gold_value"], "Common", 1,
                        None, None, None, None, None, None, None,
                    ))
                    next_id += 1
                    current_weight += item["weight_kg"]
                    saved_value += item["gold_value"]

                if rows:
                    self._connection.executemany(
                        """INSERT INTO inventory_items
                           (item_id, inventory_id, item_type, name, weight_kg,
                            gold_value, rarity, quantity, base_damage, hit_multiplier,
                            durability_percent, defense_class, equipment_slot,
                            magic_resistance, healing_power)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        rows
                    )
                self._connection.commit()
                return len(rows), rejected, saved_value
            except Exception:
                self._connection.rollback()
                raise

    def close(self):
        with self._lock:
            self._connection.close()
