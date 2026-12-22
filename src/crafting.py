from src.models import HeroInventoryManager


class CraftingRecipe:
    """Przepis tworzy nowy plecak po zużyciu wymaganych składników."""

    def __init__(self, ingredients, result):
        if not isinstance(ingredients, dict) or not ingredients:
            raise ValueError("Przepis musi zawierać składniki.")
        for name, amount in ingredients.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Nazwa składnika nie może być pusta.")
            if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
                raise ValueError("Liczba składników musi być dodatnią liczbą całkowitą.")

        self.ingredients = dict(ingredients)
        self.result = result

    def can_craft(self, inventory):
        counts = self._count_ingredients(inventory.items)
        return all(counts[name] >= amount for name, amount in self.ingredients.items())

    def craft(self, inventory):
        if not self.can_craft(inventory):
            raise ValueError("Brakuje składników do wykonania przepisu.")

        remaining_to_remove = dict(self.ingredients)
        remaining_items = []
        ingredient_names = set(self.ingredients)
        for item in inventory.items:
            name = self._find_ingredient_name(item.name, ingredient_names)
            if name is not None and remaining_to_remove[name] > 0:
                remaining_to_remove[name] -= 1
            else:
                remaining_items.append(item)

        crafted_inventory = HeroInventoryManager(inventory.max_weight_kg)
        for item in remaining_items:
            crafted_inventory.add_item(item)
        crafted_inventory.add_item(self.result)
        return crafted_inventory

    def _count_ingredients(self, items):
        counts = {name: 0 for name in self.ingredients}
        ingredient_names = set(self.ingredients)
        for item in items:
            name = self._find_ingredient_name(item.name, ingredient_names)
            if name is not None:
                counts[name] += 1
        return counts

    @classmethod
    def _find_ingredient_name(cls, item_name, ingredient_names):
        if item_name in ingredient_names:
            return item_name
        base_name, separator, producer_number = item_name.rpartition(" ")
        if separator and producer_number.isdigit() and base_name in ingredient_names:
            return base_name
        return None

    @staticmethod
    def _matches_ingredient(item_name, ingredient_name):
        if item_name == ingredient_name:
            return True

        prefix = ingredient_name + " "
        if not item_name.startswith(prefix):
            return False

        # Starsze łupy kopalni miały końcówkę z numerem producenta.
        producer_number = item_name[len(prefix):]
        return producer_number.isdigit()
