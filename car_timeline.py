"""
Per-car change log of the automobile.tn new-car catalog, behind the "Suivi modèle" page.

data/car_timeline.json holds every trim ever listed, each with a delta log:

    [scrape index, {field: value, ...}]  the full state first, then only what changed
    [scrape index, null]                 the trim left the catalog

Special keys in a delta:
    v          the site replaced the listing with a new version: "fl" (facelift), a model year, or "new"
    eq         full equipment list; eq+ / eq- are later additions and removals (indexes into "equipment")
    fix        silent corrections: the site or the parser changed, not the car
"""

import json
import re
import subprocess
import unicodedata

SPEC_FIELDS = [
    "cv_fiscal", "engine_cc", "cv_din", "torque_nm", "battery_kwh", "range_km",
    "top_speed_kmh", "acceleration_0_100", "consumption_mixed", "co2_emissions",
    "length_mm", "width_mm", "height_mm", "wheelbase_mm", "trunk_liters", "weight_kg",
    "body_type", "seats", "doors", "fuel_type", "transmission", "gearbox_speeds", "drivetrain",
    "warranty_years",
]
EQUIPMENT_FIELDS = [
    "equipment_safety", "equipment_driving_aids", "equipment_exterior",
    "equipment_audio", "equipment_interior", "equipment_functional",
]

# Changes that did not happen on the car
SILENT_CHANGES = {
    ("2026-04-20", "cv_fiscal"),       # read from unrelated page text when the spec is missing
    ("2026-12-26", "warranty_years"),  # the site moved the battery warranty to its own row
}
# Highest real value is 32 CV (Land Cruiser 300); 45 and 50 came from unrelated page text
MAX_CV_FISCAL = 40

# Labels the site reworded without changing the equipment
EQUIPMENT_ALIASES = {
    "connected drive": "services connectes",
    "cuir artificiel": "cuir synthetique",
}
EQUIPMENT_IGNORED = {"services connectes: bmw connecteddrive"}

# Fewer cars than this share of the current catalog means a partial scrape, not a mass withdrawal
MIN_CATALOG_RATIO = 0.8


def empty():
    return {"scraped_at": "", "scrapes": [], "equipment": [], "cars": {}}


def replay(uid, log):
    """State of a trim after its whole log, and whether it is still in the catalog."""
    state, listed = {"id": uid}, False
    for _, delta in log:
        listed = delta is not None
        if not listed:
            continue
        for key, value in {**delta, **delta.get("fix", {})}.items():
            if key == "eq":
                state["eq"] = set(value)
            elif key == "eq+":
                state["eq"] |= set(value)
            elif key == "eq-":
                state["eq"] -= set(value)
            elif key not in ("v", "fix"):
                state[key] = value
    return state, listed


def equipment_key(label):
    """Compare equipment labels regardless of accents, hyphens and inch marks."""
    text = unicodedata.normalize("NFKD", label.lower().replace("’", "'").replace("''", '"'))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"\s+", " ", text.replace("-", " ").replace('"', " pouces")).strip()
    for old, new in EQUIPMENT_ALIASES.items():
        text = text.replace(old, new)
    return text


def equipment_ids(car, labels, index):
    """Equipment of a car as a set of indexes into the shared label list (extended as needed)."""
    ids = set()
    for field in EQUIPMENT_FIELDS:
        for item in car.get(field) or []:
            name, _, values = item.partition(": ")
            for value in values.split(", "):
                label = f"{name}: {value}" if value not in ("", "●") else name
                key = equipment_key(label)
                if key in EQUIPMENT_IGNORED:
                    continue
                if key not in index:
                    index[key] = len(labels)
                    labels.append(label)
                ids.add(index[key])
    return ids


def snapshot(car, labels, index):
    # The photo is named after the site's own record number: big/2026/10/47673.png
    record = re.search(r"/(\d+)\.\w+(?:\?|$)", car.get("thumbnail") or "")
    state = {
        "id": car["id"], "name": car["full_name"], "url": car.get("url"),
        "rec": int(record.group(1)) if record else None, "price": car["price_tnd"],
        **{f: car.get(f) or None for f in SPEC_FIELDS},
    }
    if (state["cv_fiscal"] or 0) > MAX_CV_FISCAL:
        state["cv_fiscal"] = None
    state["eq"] = equipment_ids(car, labels, index)
    return state


def version_label(old_url, new_url):
    """The site marks new versions in the URL: .../1.0-tsi-ambition-fl, .../1.0-l-tce-2026"""
    old, new = ((u or "").rsplit("/", 1)[-1] for u in (old_url, new_url))
    if re.search(r"-fl(-|$)", new) and not re.search(r"-fl(-|$)", old):
        return "fl"
    year = re.search(r"-(20\d\d)(?=-|$)", new)
    if year and year.group(1) not in old:
        return year.group(1)
    return "new"


def diff(old, new, date):
    delta, fix = {}, {}
    for key, value in new.items():
        if key == "eq" or value == old.get(key):
            continue
        if value is None and key not in SPEC_FIELDS:
            continue
        silent = (date, key) in SILENT_CHANGES and old.get(key) is not None
        (fix if silent else delta)[key] = value
    if old.get("rec") and new["rec"] and old["rec"] != new["rec"]:
        delta["v"] = version_label(old.get("url"), new["url"])
    if "eq" not in old:
        if new["eq"]:
            delta["eq"] = sorted(new["eq"])
    # Losing half the list at once is a page the parser could not read
    elif len(new["eq"]) * 2 >= len(old["eq"]):
        if new["eq"] - old["eq"]:
            delta["eq+"] = sorted(new["eq"] - old["eq"])
        if old["eq"] - new["eq"]:
            delta["eq-"] = sorted(old["eq"] - new["eq"])
    if fix:
        delta["fix"] = fix
    return delta


def match(states, listed, snaps):
    """Pair scraped cars with known trims: same site record, else same name, else same page."""
    # Listed trims win over withdrawn ones when both claim a key
    order = sorted(states, key=lambda uid: listed[uid])
    pairs, taken = {}, set()
    for key in ("rec", "id", "url"):
        index = {states[uid].get(key): uid for uid in order if states[uid].get(key)}
        for i, snap in enumerate(snaps):
            uid = index.get(snap[key])
            if i not in pairs and uid and uid not in taken:
                pairs[i] = uid
                taken.add(uid)
    return pairs


def drop_last_scrape(timeline):
    last = len(timeline["scrapes"]) - 1
    for uid, car in list(timeline["cars"].items()):
        car["log"] = [e for e in car["log"] if e[0] < last]
        if not car["log"]:
            del timeline["cars"][uid]
    timeline["scrapes"].pop()


def update(timeline, data, brand_name=lambda b: b):
    """Add a scrape to the log. Known scrapes are ignored; a second one on the same day replaces the first."""
    timeline = timeline or empty()
    cars, scraped_at = data.get("cars") or [], data.get("scraped_at") or ""
    if not cars or scraped_at <= timeline["scraped_at"]:
        return timeline
    in_catalog = sum(1 for c in timeline["cars"].values() if c["log"][-1][1] is not None)
    if len(cars) < MIN_CATALOG_RATIO * in_catalog:
        print(f"::warning::car timeline: {len(cars)} cars against {in_catalog} listed, partial scrape ignored")
        return timeline

    date = scraped_at[:10]
    if timeline["scrapes"] and timeline["scrapes"][-1] == date:
        drop_last_scrape(timeline)
    timeline["scrapes"].append(date)
    timeline["scraped_at"] = scraped_at
    now, known = len(timeline["scrapes"]) - 1, timeline["cars"]

    labels = timeline["equipment"]
    index = {equipment_key(label): i for i, label in enumerate(labels)}
    snaps = [snapshot(c, labels, index) for c in cars]
    states, listed = {}, {}
    for uid, car in known.items():
        states[uid], listed[uid] = replay(uid, car["log"])
    pairs = match(states, listed, snaps)
    known_models = {(c["brand"], c["model"]) for c in known.values()}

    for i, (car, snap) in enumerate(zip(cars, snaps)):
        uid = pairs.get(i)
        if uid is None:
            uid = snap["id"]
            while uid in known:
                uid += "_"
            known[uid] = {"log": []}
        delta = diff(states.get(uid, {"id": uid}), snap, date)
        # A facelift can also come with renamed trims: new entries under a model we already follow
        if uid not in states and (brand_name(car["brand"]), car["model"]) in known_models:
            label = version_label(None, snap["url"])
            if label != "new":
                delta["v"] = label
        if delta or not listed.get(uid):
            known[uid]["log"].append([now, delta])
        known[uid].update(brand=brand_name(car["brand"]), model=car["model"], trim=car.get("trim"),
                          thumb=car.get("thumbnail") or known[uid].get("thumb"))
    for uid in set(states) - set(pairs.values()):
        if listed[uid]:
            known[uid]["log"].append([now, None])
    return timeline


def seed_from_git(path, brand_name=lambda b: b):
    """Rebuild the log from every committed version of the scraper output."""
    revs = subprocess.run(["git", "log", "--reverse", "--format=%h", "--", path], capture_output=True, text=True).stdout.split()
    print(f"Seeding car timeline from {len(revs)} commits...")
    timeline = empty()
    for rev in revs:
        raw = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True).stdout
        try:
            update(timeline, json.loads(raw), brand_name)
        except json.JSONDecodeError:
            continue
    return timeline


def count_models(timeline):
    return len({(c["brand"], c["model"]) for c in timeline["cars"].values()})
