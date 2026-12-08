# GameVault

Konsolowy ekwipunek RPG zapisujący bohaterów i przedmioty w relacyjnej bazie SQLite.

## Uruchomienie

```text
python src/main.py
```

SQLite jest częścią biblioteki standardowej Pythona. Nie trzeba instalować osobnego serwera bazy.

## Funkcje

- Bohaterowie mają osobne ekwipunki, limity udźwigu i złoto.
- Można wyszukiwać przedmioty oraz generować raporty SQL.
- Transfer między bohaterami odbywa się w transakcji; przekroczenie udźwigu wycofuje zmianę.
- Monitor w tle co 5 sekund sprawdza plecaki i kolejkuje ostrzeżenia po osiągnięciu 80% udźwigu.
- Wątek kończy pracę po ustawieniu `threading.Event`; `join()` czeka na jego zatrzymanie.
- Monitor wykonuje operacje SQLite przez własne połączenie, nie współdzielone z wątkiem CLI.
- `ResourceMiningWorker` uruchamia dwie kopalnie (rudę złota i zioła), które przekazują łup do `InventoryKeeper`.
- Potok używa ograniczonej kolejki `queue.Queue(maxsize=100)`. Wątek zapisu sam tworzy połączenie SQLite, używa `timeout=5.0`, włącza WAL i zapisuje paczki przez `executemany` w transakcji.
- `threading.RLock` koordynuje zapis potoku z innymi zapisami aplikacji. `task_done()` i `Queue.join()` pozwalają opróżnić kolejkę przed zamknięciem.
- Błędna rzadkość, pełna kolejka, przekroczony udźwig i błędy bazy są zgłaszane przez kolejkę alertów. Licznik błędów chroni `threading.Lock`.
- `stop()` zatrzymuje producentów, a potem wysyła `_STOP` do wątku zapisu. Wątek kończy po zapisaniu oczekujących przedmiotów.
- Kopalnię można uruchomić, zatrzymać i podejrzeć z poziomu menu. Przedmioty, które przekroczyłyby udźwig, są pomijane.

Komunikaty workerów trafiają do kolejki i są wyświetlane po powrocie do menu. Baza używa pliku `src/data/gamevault.db`.

## Testy

```text
python src/tests/test_database.py
python src/tests/test_manager.py
python src/tests/test_models.py
python test_worker.py
python test_pipeline.py
```
