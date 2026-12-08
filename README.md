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
- `ResourceMiningWorker` używa kilku producentów i konsumentów. Łup przechodzi przez ograniczoną kolejkę `queue.Queue(maxsize=100)`.
- Konsumenci zapisują przedmioty do SQLite paczkami (`executemany`). Współdzielony zapis chroni `threading.RLock`, a udźwig jest sprawdzany w tej samej transakcji co dodawanie przedmiotów.
- `stop()` ustawia `threading.Event`, czeka na producentów, wysyła konsumentom wartowniki `_STOP` i dołącza wszystkie wątki.
- Kopalnię można uruchomić, zatrzymać i podejrzeć z poziomu menu. Przedmioty, które przekroczyłyby udźwig, są pomijane.

Komunikaty workerów trafiają do kolejki i są wyświetlane po powrocie do menu. Baza używa pliku `src/data/gamevault.db`.

## Testy

```text
python src/tests/test_database.py
python src/tests/test_manager.py
python src/tests/test_models.py
python test_worker.py
```
