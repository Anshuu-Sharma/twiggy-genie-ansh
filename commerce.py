"""The same guarded operations serve HTTP, MCP and group carts."""

import json
import math
import os
import time

from pydantic import BaseModel

from store import CITIES, DATA, Problem, Profile, connect, key, meal_rules, user


EXTRA_APPROVAL_LIMIT = 2000


def catalog(name, count):
    rows = json.loads((DATA / f"{name}.json").read_text(encoding="utf8"))
    result = {row["id"]: row for row in rows}
    if len(result) != count:
        raise RuntimeError(f"Invalid {name} count")
    return result


restaurants = catalog("restaurants", 120)
dishes = catalog("dishes", 3000)
menus = {rid: [] for rid in restaurants}
for d in dishes.values():
    if d["price"] <= 0 or not isinstance(d["allergens"], list):
        raise RuntimeError("Incomplete dish " + d["id"])
    menus[d["restaurant_id"]].append(d)
if any(len(rows) != 25 for rows in menus.values()):
    raise RuntimeError("Incomplete menu")


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    price: int
    rating: float
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    eta: int
    quantity: int = 1


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    eta: int
    min_price: int


class Results(BaseModel):
    restaurants: list[Restaurant]
    dishes: list[Dish]


class Cart(BaseModel):
    version: int
    restaurant: str | None
    items: list[Dish]
    total: int
    eta: int
    budget: int | None
    needs_extra_confirmation: bool


class Preview(Cart):
    confirmation_id: str
    expires_at: float
    address: str
    city: str


class Order(BaseModel):
    order_id: str
    created: float
    status: str
    cart: Cart
    address: str
    city: str


STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def status(row):
    if row["cancelled"]:
        return "CANCELLED"
    age = max(0, time.time() - row["created"])
    return STAGES[min(4, int(age / max(1, float(os.getenv("STAGE_SECONDS", "20")))))]


def receipt(row):
    return Order(
        order_id=row["id"],
        created=row["created"],
        status=status(row),
        **json.loads(row["snapshot"]),
    )


def history(uid):
    with connect() as db:
        return read_history(db, uid)


def read_history(db, uid):
    return [
        receipt(r)
        for r in db.execute(
            "SELECT * FROM orders WHERE owner=? ORDER BY created DESC LIMIT 50",
            (uid,),
        )
    ]


def travel(r, p):
    a, b = CITIES[p["city"]] if p["lat"] is None else (p["lat"], p["lng"])
    x, y = map(math.radians, (a, r["lat"]))
    h = (
        math.sin((y - x) / 2) ** 2
        + math.cos(x) * math.cos(y) * math.sin(math.radians(r["lng"] - b) / 2) ** 2
    )
    return math.ceil(12742 * math.asin(math.sqrt(min(1, h))) * 60 / 24)


def compatible(d, diet, avoid):
    if set(avoid).intersection(d["allergens"]):
        return False
    kind = d["veg_type"]
    return {
        "veg": kind == "veg",
        "nonveg": True,
        "eggetarian": kind in ("veg", "egg"),
        "jain": kind == "veg" and d["jain_friendly"],
    }.get(diet, False)


def menu_item(d, p, qty=1):
    r = restaurants[d["restaurant_id"]]
    return Dish(**d, quantity=qty, eta=d["prep_minutes"] + travel(r, p))


def search(
    uid,
    restaurant_id=None,
    city=None,
    cuisine=None,
    query="",
    veg=False,
    diet=None,
    allergens=None,
    max_price=None,
    min_rating=0,
    max_eta=None,
    min_spice=1,
    max_spice=5,
    quantity=1,
    limit=60,
    for_addition=False,
    replace_id=None,
    **_,
):
    with connect() as db:
        current = user(db, uid)
        p = current["profile"]
        rules = meal_rules(db, uid)
    if replace_id and replace_id not in current["cart"]:
        raise Problem("Select an existing cart item to replace.")
    retained = (
        {k: v for k, v in current["cart"].items() if k != replace_id}
        if for_addition
        else {}
    )
    subtotal = sum(dishes[k]["price"] * n for k, n in retained.items())
    if retained:
        try:
            validate_meal(build_cart(current | {"cart": retained}), rules)
        except Problem:
            # No addition can repair a conflicting line. A replacement may.
            return Results(restaurants=[], dishes=[])
    require_declared_ingredients(rules)
    if city and city.casefold() != p["city"].casefold():
        raise Problem("Change the delivery city in your profile first.")
    avoid = sorted(
        set(Profile(allergens=allergens or []).allergens)
        | set(rules.get("allergens", []))
    )
    hits, places = [], []
    if restaurant_id and restaurant_id not in restaurants:
        raise Problem("Unknown restaurant")
    for rid, r in restaurants.items():
        if restaurant_id and rid != restaurant_id:
            continue
        if r["city"] != p["city"] or (not r["is_open"] and not restaurant_id):
            continue
        if (
            cuisine
            and cuisine.lower() not in r["cuisine"].lower()
            or r["rating"] < min_rating
        ):
            continue
        eligible = []
        if retained and rid != dishes[next(iter(retained))]["restaurant_id"]:
            continue
        for d in menus[rid]:
            if retained.get(d["id"], 0) + quantity > 99:
                continue
            if not compatible(d, p["diet"], p["allergens"]) or not compatible(
                d, diet or "nonveg", avoid
            ):
                continue
            if veg and d["veg_type"] != "veg":
                continue
            if not compatible(d, rules.get("diet", "nonveg"), []):
                continue
            if not min_spice <= d["spice_level"] <= max_spice:
                continue
            if any(
                subtotal + d["price"] * quantity > v
                for v in (p["budget"], max_price, rules.get("max_price"))
                if v is not None
            ):
                continue
            searchable = " ".join(
                [d["name"], r["name"], r["cuisine"], d["id"], rid]
            ).lower()
            if not all(word in searchable for word in query.lower().split()):
                continue
            item = menu_item(d, p, quantity)
            if all(
                item.eta <= v for v in (max_eta, rules.get("max_eta")) if v is not None
            ):
                eligible.append(item)
        if eligible or restaurant_id:
            places.append(
                Restaurant(
                    **r,
                    eta=min((d.eta for d in eligible), default=0),
                    min_price=min((d.price for d in eligible), default=0),
                )
            )
            hits += eligible
    hits.sort(key=lambda d: (-d.rating, d.eta, d.price))
    return Results(
        restaurants=sorted(places, key=lambda r: -r.rating), dishes=hits[:limit]
    )


def build_cart(u, *, check_diet=True):
    p = u["profile"]
    items = []
    for did, quantity in u["cart"].items():
        d = dishes.get(did)
        if not d or not 1 <= quantity <= 99:
            raise Problem("Unknown dish or invalid quantity")
        r = restaurants[d["restaurant_id"]]
        if not r["is_open"] or r["city"] != p["city"]:
            raise Problem("Restaurant is closed or outside your city.")
        if check_diet and not compatible(d, p["diet"], p["allergens"]):
            raise Problem("This dish conflicts with your diet or allergen preferences.")
        if items and items[0].restaurant_id != r["id"]:
            raise Problem(
                "Your cart contains another restaurant. Clear it first or choose from that menu."
            )
        items.append(menu_item(d, p, quantity))
    total = sum(i.price * i.quantity for i in items)
    if p["budget"] is not None and total > p["budget"]:
        raise Problem(
            "This exceeds your ₹%s budget. Change the budget explicitly in Preferences."
            % p["budget"]
        )
    return Cart(
        version=u["version"],
        items=items,
        restaurant=r["name"] if items else None,
        total=total,
        budget=p["budget"],
        eta=max((i.eta for i in items), default=0),
        needs_extra_confirmation=total > EXTRA_APPROVAL_LIMIT,
    )


def view(uid):
    with connect() as db:
        # A newly declared allergy can conflict with a line already in the bag.
        # Keep it visible so its owner can remove it. Checkout rechecks every line.
        return build_cart(user(db, uid), check_diet=False)


def require_declared_ingredients(rules):
    if rules.get("unverified"):
        terms = ", ".join(rules["unverified"])
        raise Problem(
            f"The catalog cannot verify this restriction: {terms}. Clarify the ingredient or clear the bag to start a different meal."
        )


def validate_meal(cart, rules):
    require_declared_ingredients(rules)
    if any(
        not compatible(
            dishes[line.id], rules.get("diet", "nonveg"), rules.get("allergens", [])
        )
        for line in cart.items
    ):
        raise Problem(
            "This cart conflicts with the diet or allergens specified for this meal."
        )
    if cart.total > rules.get("max_price", float("inf")):
        raise Problem("The full cart exceeds the budget specified for this meal.")
    if cart.eta > rules.get("max_eta", float("inf")):
        raise Problem("This cart exceeds the delivery time specified for this meal.")


def save_cart(db, u, *, check_diet=True):
    u["version"] += 1
    result = build_cart(u, check_diet=check_diet)
    db.execute(
        "UPDATE users SET cart=?,version=? WHERE id=?",
        (json.dumps(u["cart"]), u["version"], u["id"]),
    )
    return result


def edit(
    uid,
    dish_id,
    quantity=1,
    action="add",
    expected_version=None,
    replace_id=None,
    max_total=None,
    max_eta=None,
    diet=None,
    allergens=None,
    restaurant_id=None,
    group=None,
):
    with connect(True) as db:
        u = user(db, uid)
        if group is not None and u["group_key"] != group:
            raise Problem("Link expired")
        if expected_version is not None and u["version"] != expected_version:
            raise Problem("Your cart changed. Review it before editing.")
        lines = u["cart"]
        previous_quantity = lines.get(dish_id, 0)
        if action == "clear":
            lines.clear()
        elif action == "remove":
            if dish_id not in lines:
                raise Problem("Item is no longer in the cart")
            del lines[dish_id]
        else:
            if action == "replace":
                if replace_id not in lines:
                    raise Problem("Select the item to replace.")
                del lines[replace_id]
            if (
                restaurant_id
                and dishes.get(dish_id, {}).get("restaurant_id") != restaurant_id
            ):
                raise Problem("Dish does not belong to this restaurant")
            lines[dish_id] = quantity + (
                lines.get(dish_id, 0) if action in ("add", "replace") else 0
            )
        reducing = action in ("clear", "remove") or (
            action == "set" and quantity < previous_quantity
        )
        result = save_cart(db, u, check_diet=not reducing)
        if action == "clear":
            db.execute("DELETE FROM meal_rules WHERE owner=?", (uid,))
        elif not reducing:
            validate_meal(result, meal_rules(db, uid))
        if max_total is not None and result.total > max_total:
            raise Problem("The full cart exceeds your requested amount.")
        if max_eta is not None and result.eta > max_eta:
            raise Problem("This cart would arrive too late.")
        if any(
            not compatible(
                dishes[i.id],
                diet or "nonveg",
                Profile(allergens=allergens or []).allergens,
            )
            for i in result.items
        ):
            raise Problem("Cart conflicts with the requested diet or exclusions.")
        return result


def withdraw(uid, confirmation_id):
    """A declined chat review must also stop working through MCP."""
    with connect(True) as db:
        db.execute(
            "UPDATE quotes SET expires=0 WHERE owner=? AND id=?", (uid, confirmation_id)
        )


def preview(uid):
    with connect(True) as db:
        u = user(db, uid)
        cart = build_cart(u)
        if not cart.items:
            raise Problem("Add a dish first.")
        validate_meal(cart, meal_rules(db, uid))
        code, expiry = key(), time.time() + 300
        db.execute(
            "INSERT INTO quotes(id,owner,version,total,expires) VALUES(?,?,?,?,?)",
            (code, uid, cart.version, cart.total, expiry),
        )
        return Preview(
            **cart.model_dump(),
            confirmation_id=code,
            expires_at=expiry,
            address=u["profile"]["address"],
            city=u["profile"]["city"],
        )


class SecondApproval(Problem):
    message = "SECOND_CONFIRMATION_REQUIRED: Ask the user again before placing this order above ₹2,000."

    def __init__(self):
        super().__init__(self.message)


def place(uid, confirmation_id, confirm_high_value=False):
    with connect(True) as db:
        u = user(db, uid)
        quote = db.execute(
            "SELECT * FROM quotes WHERE owner=? AND id=?", (uid, confirmation_id)
        ).fetchone()
        if (
            not quote
            or quote["expires"] <= time.time()
            or quote["version"] != u["version"]
        ):
            raise Problem("Invalid, expired or stale confirmation. Preview again.")
        cart = build_cart(u)
        if not cart.items or quote["total"] != cart.total:
            raise Problem("Bill changed. Preview again.")
        validate_meal(cart, meal_rules(db, uid))
        if cart.total > EXTRA_APPROVAL_LIMIT and (
            not quote["extra"] or not confirm_high_value
        ):
            if not quote["extra"]:
                db.execute(
                    "UPDATE quotes SET extra=1 WHERE id=? AND owner=?",
                    (confirmation_id, uid),
                )
        else:
            snapshot = {
                "cart": cart.model_dump(),
                "address": u["profile"]["address"],
                "city": u["profile"]["city"],
            }
            oid = "TG-" + key()[:10]
            db.execute(
                "INSERT INTO orders VALUES(?,?,?,?,?,NULL)",
                (oid, uid, confirmation_id, time.time(), json.dumps(snapshot)),
            )
            db.execute(
                "UPDATE users SET cart='{}',version=version+1,group_key=NULL WHERE id=?",
                (uid,),
            )
            db.execute("DELETE FROM meal_rules WHERE owner=?", (uid,))
            return receipt(
                db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
            )
    # Commit the first approval before returning the challenge to the client.
    raise SecondApproval()


def order(uid, order_id, cancel=False):
    with connect(cancel) as db:
        row = db.execute(
            "SELECT * FROM orders WHERE owner=? AND id=?", (uid, order_id)
        ).fetchone()
        if not row:
            raise Problem("Order not found")
        if cancel:
            if status(row) not in STAGES[:2]:
                raise Problem("Cancellation is available only before preparation.")
            db.execute(
                "UPDATE orders SET cancelled=? WHERE id=?", (time.time(), order_id)
            )
            return receipt(dict(row) | {"cancelled": time.time()})
        return receipt(row)
