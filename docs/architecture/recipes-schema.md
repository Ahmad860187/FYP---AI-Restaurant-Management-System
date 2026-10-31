# Recipes and costing (SCRUM-41)

Jira: [SCRUM-41](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-41) — define a dish
as a recipe of ingredients and sub-recipes so that its cost is calculated, not estimated.
Follows [ADR-0001](ADR-0001-application-stack.md) and the tenant rules of the
[ordering schema](ordering-schema.md). Source of truth: `backend/app/models.py`, migration
`0002` and `backend/app/recipes.py`.

```mermaid
erDiagram
    restaurants ||--o{ ingredients : buys
    restaurants ||--o{ recipes : has
    menu_items |o--o| recipes : "dish recipe"
    recipes ||--o{ recipe_components : "made of"
    ingredients ||--o{ recipe_components : "used as"
    recipes ||--o{ recipe_components : "used as sub-recipe"
```

## Model

| Table | Meaning |
|---|---|
| `ingredients` | Name, `base_unit` (`g`, `ml` or `piece`), `unit_cost` per base unit (`NUMERIC(14, 6)`, because a gram often costs under a cent), allergen labels (used by SCRUM-43). The cost currency must be the restaurant's menu currency (FK to `restaurants (id, menu_currency)`). |
| `recipes` | A **dish recipe** when `menu_item_id` is set (at most one per menu item), otherwise a **sub-recipe** such as a sauce. `yield_quantity` + `yield_unit` is what one batch makes: `1 piece` for a portion, `500 g` for a sauce. |
| `recipe_components` | Exactly one of `ingredient_id` / `sub_recipe_id`, with `quantity`, `unit` and `yield_percent` (usable share of what is bought, `(0, 100]`, default 100). |

AC1 mapping: each component has a quantity, a unit and a yield; a sub-recipe's cost flows into
every dish that uses it because costs are **computed on read** from current ingredient costs and
never stored.

## Costing rule (`app/recipes.py`)

```text
component cost = quantity in the ingredient's base unit (or the sub-recipe's yield unit)
                 / (yield_percent / 100)
                 x unit cost (ingredient) or batch cost / yield quantity (sub-recipe)
recipe cost    = sum of component costs; per-unit cost = batch cost / yield quantity
```

Exact `Decimal` arithmetic throughout. Only the reported per-unit cost is rounded half up to
cents; the unrounded batch cost is returned with it. A worked example with hand-checked numbers is
at the top of `backend/tests/test_recipes.py`.

## Derived allergens (SCRUM-43)

A dish's allergen set is the union of its ingredients' labels, through sub-recipes, de-duplicated
and sorted (`recipe_allergens`).

**Completion policy (migration `0003`):** the chef marks a recipe finished
(`mark_recipe_complete`, `recipes.is_complete`). Only when a dish recipe **and every sub-recipe it
uses** are complete does the derived set replace `menu_items.allergens`; until then the dish keeps
its hand-entered labels, so a half-entered recipe can never hide a declared allergen. Once finished,
the recipe is the single source, so a removed ingredient tag also disappears from the dish.

Saving a component or marking a recipe complete calls `sync_dish_allergens` for that recipe only:
it touches the dishes that are or use it, never unrelated dishes. Call `sync_dish_allergens` with no
recipe after changing an ingredient's allergens. Menu items without a recipe keep their
hand-entered labels; past orders keep their snapshot. Labels are matched exactly as entered
(`Sesame` ≠ `sesame`) and never inferred by AI.

## Enforced where

| Rule | Where |
|---|---|
| Tenant isolation: components only reference the same restaurant's recipes and ingredients | Composite FKs (database) |
| Every recipe, including a sub-recipe with no menu item, belongs to an existing restaurant | Direct `restaurant_id` FK (database) |
| One component kind, positive quantity, known unit, yield in `(0, 100]`, not directly its own sub-recipe | CHECK constraints (database) |
| A used ingredient or sub-recipe cannot be deleted; deleting a recipe removes its components | `RESTRICT` / `CASCADE` FKs (database) |
| Component unit matches the ingredient's or sub-recipe's dimension (no g ↔ ml) | `add_component` (service) |
| No sub-recipe cycles (A → B → A) | `add_component`, and costing raises `RecipeCycleError` if one exists anyway |
| Derived allergens replace typed ones only for complete recipes, and only for affected dishes | `sync_dish_allergens` (service) |

## Not in this change

| Question | State |
|---|---|
| HTTP endpoints and frontend screens for editing recipes | Follow-up; needs an API contract addition (Ahmad's area) |
| Ingredient price history and recalculation on price change | SCRUM-42 (costs are already recomputed on read) |
| Modifier effects on ingredients | SCRUM-29 |
| Stock depletion | SCRUM-44 |
| Mass ↔ volume conversion (density), LBP purchase costs, supplier pack sizes | Not modelled |
| Concurrent edits creating a cycle | Cycle check runs per request without locking; costing still detects and reports a cycle |
