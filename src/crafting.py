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
        return all(
            sum(
                self._matches_ingredient(item.name, name)
                for item in inventory.items
            ) >= amount
            for name, amount in self.ingredients.items()
        )

    def craft(self, inventory):
        if not self.can_craft(inventory):
            raise ValueError("Brakuje składników do wykonania przepisu.")

        remaining_items = inventory.items
        for name, amount in self.ingredients.items():
            kept_items = []
            removed = 0
            for item in remaining_items:
                if self._matches_ingredient(item.name, name) and removed < amount:
                    removed += 1
                else:
                    kept_items.append(item)
            remaining_items = kept_items

        crafted_inventory = HeroInventoryManager(inventory.max_weight_kg)
        for item in remaining_items:
            crafted_inventory.add_item(item)
        crafted_inventory.add_item(self.result)
        return crafted_inventory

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
