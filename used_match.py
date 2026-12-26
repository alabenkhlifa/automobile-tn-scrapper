"""
Average price and mileage of the 9annas.tn listings of each automobile.tn new-car model.

Listings are cleaned and named by used_clean.py; here fuel and body tell apart the versions automobile.tn
sells as separate models (Tucson / Tucson Hybride, A3 Berline / A3 Sportback).
"""

import re
import statistics
from collections import defaultdict

from used_clean import BRAND_ALIASES, LEASE, MODEL_ALIASES, base_of, title_words, words

MAX_AGE = 8            # model years kept in the by-year table
RECENT_AGE = 5         # model years behind the headline average
MIN_LISTINGS = 3       # below this an average means nothing
PRICE_BAND = (0.6, 1.6)  # share of the typical price for that year; the rest is parts, leasing or typos
MAX_OVER_NEW = 1.3       # no used car is worth more than this share of its most expensive new trim
MIN_NEARLY_NEW = 0.5     # nor less than this share of the cheapest one in its first two years

ELECTRIFIED = re.compile(r"\b(hybride?|hybrid|phev|hev|plug in|rechargeable|gte|tfsi e|e hybrid|e tech|dm i|ehs)\b")
# Words that name a body, not a model. A plain sibling (GLC / GLC Coupé) makes them mandatory in the title
BODIES = {
    "gran coupe": "grand? coupe", "coupe": "(?<!gran )(?<!grand )coupe", "sportback": "sportback|hatchback", "berline": "berline|sedan|limousine",
    "sedan": "berline|sedan|limousine", "simple cabine": "simple cabine", "double cabine": "double cabine",
    "3 portes": "3 portes", "5 portes": "5 portes", "combi": "combi", "van": "van|fourgon", "cargo": "cargo", "fourgon": "van|fourgon",
}
# Sold with a licence or at another price than the car alone
SPECIAL = re.compile(r"\b(taxi|louage|hard top)\b")


def powertrain(title, fuel):
    fuel = words(fuel)
    if ELECTRIFIED.search(title) or "hybrid" in fuel:
        return "hybrid"
    return "electric" if fuel.startswith("elec") else "thermal"


def model_id(brand, model):
    """Same key for a new car and its listings: ("great wall", "haval h 6")"""
    brand, base = words(brand), base_of(words(model))
    brand = BRAND_ALIASES.get(brand, brand)
    return brand, MODEL_ALIASES.get(brand, {}).get(base, base)


def body_of(name):
    return next((b for b in BODIES if re.search(rf"\b{b}\b", name)), None)


def average_by_year(cars, this_year):
    """Average price and mileage per model year, leaving out prices far from the typical one."""
    by_year = defaultdict(list)
    for car in cars:
        by_year[car["year"]].append(car)
    kept = defaultdict(list)
    for year, group in by_year.items():
        near = group if len(group) >= 5 else [c for y in (year - 1, year, year + 1) for c in by_year.get(y, [])]
        typical = statistics.median(c["price"] for c in near)
        kept[year] = [c for c in group if PRICE_BAND[0] * typical <= c["price"] <= PRICE_BAND[1] * typical]

    def summary(group):
        kms = [c["km"] for c in group if c["km"]]
        return {
            "n": len(group),
            "price": int(round(statistics.mean(c["price"] for c in group), -2)),
            "km": int(round(statistics.mean(kms), -3)) if len(kms) >= MIN_LISTINGS else None,
        }

    # Recent cars are the closest to the one sold new; older ones only when there is nothing else
    for age in (RECENT_AGE, MAX_AGE):
        recent = [c for y, g in kept.items() if y > this_year - age for c in g]
        if len(recent) >= MIN_LISTINGS:
            break
    else:
        return None
    years = [{"year": y, **summary(g)} for y, g in sorted(kept.items(), reverse=True) if y > this_year - MAX_AGE and len(g) >= MIN_LISTINGS]
    return {"since": min(c["year"] for c in recent), **summary(recent), "years": years}


def match(models, listings, this_year):
    """models: {(brand, model): {"electric": bool, "battery": bool, "prices": [new prices]}} -> {(brand, model): averages}"""
    parsed = {}
    for (brand, model), info in models.items():
        name = words(model)
        kind = "electric" if info["electric"] else "hybrid" if ELECTRIFIED.search(name) else "thermal"
        parsed[brand, model] = (model_id(brand, model), body_of(name), kind)

    pools = defaultdict(list)
    for car in listings:
        title = f'{title_words(car["full_name"])} {words(car["model"])} {words(car["model_listed"])}'
        if not SPECIAL.search(title) and not LEASE.search(title):
            pools[model_id(car["brand"], car["model"])].append({
                "id": car["id"], "year": car["year"], "price": car["price_tnd"], "km": car["mileage_km"],
                "power": powertrain(title, car.get("fuel_type")),
                "bodies": {b for b, pattern in BODIES.items() if re.search(rf"\b({pattern})\b", title)},
            })

    out, used = {}, {}
    for key, (ident, body, kind) in parsed.items():
        siblings = {b for other, (i, b, _) in parsed.items() if other != key and i == ident}
        pool, prices = [], models[key]["prices"]
        for car in pools.get(ident, []):
            if car["price"] > MAX_OVER_NEW * max(prices) or (this_year - car["year"] <= 1 and car["price"] < MIN_NEARLY_NEW * min(prices)):
                continue
            # Hybrids without the word in their name (BYD Song Plus) are listed as petrol
            if car["power"] != kind and not (models[key]["battery"] and kind == "thermal" and car["power"] == "hybrid"):
                continue
            said = car["bodies"]
            if body:
                needed = None in siblings or "coupe" in body
                if (needed and body not in said) or (said and body not in said):
                    continue
            elif said & siblings:
                continue
            pool.append(car)
        stats = average_by_year(pool, this_year)
        if stats:
            out[key], used[key] = stats, {c["id"] for c in pool}
    # Listings rarely say "Populaire" or "5 portes": name the models averaged from the same ads
    for key in out:
        out[key]["shared"] = sorted(model for (brand, model) in out if brand == key[0] and model != key[1] and used[brand, model] & used[key])
    return out
