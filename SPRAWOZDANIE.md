# Sprawozdanie z Zadania 6 – GameVault

**Przedmiot:** Programowanie w języku Python (`IwIK-S1`)  
**Temat:** Profilowanie i optymalizacja  
**Autor:** Krzysztof Nowak  
**Data:** 22.12.2026

## 1. Cel zadania

Celem zadania było zmierzenie działania wybranej części GameVault, znalezienie wolnej operacji i poprawienie jej bez zmiany wyniku. Dodatkowo sprawdzono wykorzystanie indeksów SQLite przez `EXPLAIN QUERY PLAN` i zabezpieczono zmiany testami pytest.

## 2. Zmiana algorytmu receptur

Przed optymalizacją receptura osobno przechodziła po całej liście przedmiotów dla każdego wymaganego składnika. Dla `n` przedmiotów i `m` składników wymagało to O(n × m) sprawdzeń.

Teraz `CraftingRecipe` tworzy zbiór nazw składników i słownik ich liczników, a przedmioty sprawdza jednym przebiegiem. Zużywanie składników w `craft()` również odbywa się w jednym przebiegu. Łączna złożoność tej części wynosi O(n + m). Zachowana jest obsługa starszych nazw łupu, na przykład `Ruda złota 1`.

## 3. Benchmark i profilowanie

Skrypt `benchmark.py` tworzy 5000 przedmiotów za pomocą `random.Random(42)`. Porównuje wolną wersję referencyjną z aktualną metodą `can_craft()`. Najpierw sprawdza, czy obie wersje zwracają ten sam wynik, potem wykonuje pięć pomiarów `time.perf_counter()` i pokazuje mediany. `cProfile` i `pstats` raportują wywołania funkcji, czas własny i czas łączny wolnej wersji.

Przykładowy wynik uruchomienia:

| Wersja | Mediana | Wynik |
| --- | ---: | --- |
| Referencyjna, O(n × m) | 612.332 ms | True |
| Zoptymalizowana, O(n + m) | 2.612 ms | True |
| Przyspieszenie | 234.42x | wyniki zgodne |

Pomiar zależy od komputera. Wyciąg z `cProfile` dla wolnej wersji:

```text
ncalls    tottime    cumtime    function
1         0.001 s    2.362 s    slow_can_craft
250       0.270 s    2.361 s    sum
1,250,000 0.669 s    0.942 s    _matches_ingredient
```

Duża liczba wywołań `_matches_ingredient` wskazała wielokrotne skanowanie listy. Zliczanie składników w słowniku usunęło te powtórzenia.

## 4. Indeksy SQLite i plan zapytań

W `SQLiteStorage` dodano indeksy `idx_inventory_items_inventory_id` oraz `idx_inventory_items_rarity`. Benchmark przed pomiarem usuwa te indeksy z tymczasowej bazy, pobiera plan, tworzy indeksy i ponownie pobiera plan.

| Warunek zapytania | Przed indeksem | Po indeksie |
| --- | --- | --- |
| `inventory_id = ?` | `SCAN inventory_items` | `SEARCH ... USING COVERING INDEX idx_inventory_items_inventory_id` |
| `rarity = ?` | `SCAN inventory_items` | `SEARCH ... USING COVERING INDEX idx_inventory_items_rarity` |

Raport zbiorczy bohaterów używa pojedynczego zapytania `LEFT JOIN` z `GROUP BY` i `COALESCE`. Nie wykonuje oddzielnego zapytania dla każdego bohatera, więc unika problemu N+1.

## 5. Testy i uruchomienie

Dodano test zgodności wyniku receptury oraz test obecności obu indeksów. Dotychczasowe testy zadania nadal sprawdzają receptury, bazę danych, modele i potok.

Wynik pełnego zestawu: **58 testów zaliczonych**.

Uruchamianie z katalogu głównego projektu:

```text
python -m pytest -v
python benchmark.py
```
