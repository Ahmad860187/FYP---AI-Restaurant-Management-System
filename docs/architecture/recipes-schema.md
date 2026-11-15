# Recipes and costing (SCRUM-41)

Jira: [SCRUM-41](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-41) — define a dish
as a recipe of ingredients and sub-recipes so that its cost is calculated, not estimated.
Follows [ADR-0001](ADR-0001-application-stack.md) and the tenant rules of the
[ordering schema](ordering-schema.md). Source of truth: `backend/app/models.py`, migration
`0002` and `backend/app/recipes.py`.

```mermaid
erDiagram
    restaurants ||--o{ ingredients : buys
    ingredients ||--o{ ingredient_cost_changes : "price history"
    ingredients ||--o{ stock_movements : "stock ledger"
    order_items ||--o{ stock_movements : "sold, used"
    restaurants ||--o{ recipes : has
    menu_items |o--o| recipes : "dish recipe"
    recipes ||--o{ recipe_components : "made of"
    ingredients ||--o{ recipe_components : "used as"
    recipes ||--o{ recipe_components : "used as sub-recipe"
    menu_items ||--o{ modifiers : offers
    modifiers ||--o{ modifier_effects : "changes recipe by"
    ingredients ||--o{ modifier_effects : "adds or removes"
    recipes ||--o{ modifier_effects : "adds or removes sub-recipe"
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

## Price changes (SCRUM-42, migration `0012`)

`change_ingredient_cost` (`app/recipes.py`) is the one way to change an ingredient's
`unit_cost`. In the caller's transaction it locks the ingredient row, writes the new cost and an
append-only `ingredient_cost_changes` row (old cost, new cost, `changed_by` staff user or NULL,
`changed_at`), and returns every **dish** that uses the ingredient, directly or through
sub-recipes, with its cost before and after (`DishCostChange`, sorted by name).

AC2 mapping: costs are computed on read, so recording the new cost is the recalculation; the
before/after list is the evidence a chef or owner sees. Menu prices are **never** changed (no
automatic repricing). Setting the same cost again records nothing; a negative cost, a float, a
cost of 100,000,000 or more, or more than 6 decimals is rejected before anything is written. The
row lock also refreshes an ingredient the session already holds, so a price another user
committed meanwhile is the recorded old cost. History is deleted with its
ingredient, which can only happen once no recipe uses it.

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

## Stock depletion (SCRUM-44, migration `0016`)

`stock_movements` is an append-only ledger per ingredient in its base unit; on-hand stock is the
sum (`app/stock.py: stock_on_hand`). Kinds: `sale` (negative, linked to an order line),
`delivery` (positive) and `adjustment` (a count correction, either sign).

AC4 mapping: `create_order` calls `record_sale` inside the order's transaction. For each order
line, one dish uses its recipe's components divided by the recipe's yield, through sub-recipes and
their yields, times the line quantity; chosen modifiers drop a removed component of the dish's own
recipe or add their per-dish quantity. One `sale` row per line and ingredient, rounded half up to
0.001 of the base unit, with a unique index so a line is never deducted twice. Every processed
line also gets a `stock_processed_order_lines` row (`restaurant_id`, `order_item_id`), even when it
used nothing (no recipe, an empty or fully removed recipe, usage rounding to zero), so a retry
skips it and never deducts a past sale against a recipe changed since.

Stock never blocks a sale: levels may go negative, and a failed deduction is rolled back to a
savepoint and logged (any error, including quantities too large to round) while the order is
still saved. A dish with no recipe deducts nothing. Order
lines do not record chosen modifiers yet (contract follow-up), so live orders pass none until
then; `deplete_stock_for_order` already accepts them.

## Modifiers (SCRUM-29, migration `0005`)

A **modifier** belongs to one dish (`modifiers.menu_item_id`), e.g. "No bread" or "Extra
halloumi". What it does is recorded as **effects** (`modifier_effects`), never as a label:

| Effect | Meaning |
|---|---|
| `add` | An ingredient or sub-recipe put on the dish, with `quantity` + `unit` **per dish** |
| `remove` | One of the dish recipe's **own** components taken off whole (no quantity) |

A replacement ("halloumi instead of bread") is a `remove` plus an `add`. `modifier_impact`
(`app/modifiers.py`) computes, from the current recipe and ingredient costs:

- **Cost delta per dish** = added costs − removed component costs / the dish recipe's yield,
  rounded half up to cents (negative when cheaper).
- **Allergens added / removed**, following the SCRUM-43 rule: when the dish recipe and all its
  sub-recipes are complete, the set is re-derived without the removed components and with the
  added ones; otherwise the typed labels are the baseline and a modifier can only **add**. An
  allergen stays when another component still brings it (removing a sauce keeps Sesame if tahini
  is also on the plate).

Choosing modifiers on an order line, modifier prices and showing their allergens to the guest and
kitchen are follow-ups (they change the API contract).

## Enforced where

| Rule | Where |
|---|---|
| Tenant isolation: components only reference the same restaurant's recipes and ingredients | Composite FKs (database) |
| Every recipe, including a sub-recipe with no menu item, belongs to an existing restaurant | Direct `restaurant_id` FK (database) |
| One component kind, positive quantity, known unit, yield in `(0, 100]`, not directly its own sub-recipe | CHECK constraints (database) |
| A used ingredient or sub-recipe cannot be deleted; deleting a recipe removes its components | `RESTRICT` / `CASCADE` FKs (database) |
| Component unit matches the ingredient's or sub-recipe's dimension (no g ↔ ml) | `add_component` (service) |
| No sub-recipe cycles (A → B → A) | `add_component`, and costing raises `RecipeCycleError` if one exists anyway |
| Modifier effects: tenant FKs, known action and unit, quantity only on `add`, one ingredient or sub-recipe | FKs and CHECK constraints (database) |
| A removal names a component of the dish's own recipe; an addition has the right unit and never contains the dish | `add_modifier_effect` (service) |
| Derived allergens replace typed ones only for complete recipes, and only for affected dishes | `sync_dish_allergens` (service) |
| Cost history: same-restaurant ingredient, costs not negative, old ≠ new | Composite FK and CHECK constraints (database) |
| Every price change is recorded with who and when; exact `Decimal` with at most 6 decimals | `change_ingredient_cost` (service) |

## Not in this change

| Question | State |
|---|---|
| HTTP endpoints and frontend screens for editing recipes | Follow-up; needs an API contract addition (Ahmad's area) |
| HTTP endpoint and screen for changing an ingredient price | Follow-up; needs an API contract addition (Ahmad's area) |
| Modifiers on order lines, modifier prices, guest and kitchen display | Follow-up; needs an API contract addition |
| Recording chosen modifiers on order lines (so live sales deduct them) | Follow-up; needs an API contract addition |
| Screens for deliveries, stock counts and stock levels | Follow-up; `record_stock_change` and `stock_on_hand` exist |
| Mass ↔ volume conversion (density), LBP purchase costs, supplier pack sizes | Not modelled |
| Concurrent edits creating a cycle | Cycle check runs per request without locking; costing still detects and reports a cycle |
