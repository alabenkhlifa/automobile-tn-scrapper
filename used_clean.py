"""
Clean 9annas.tn listings: price, mileage, brand and model.

Sellers write "62" for 62 000 DT and "160" for 160 000 km, put a phone number or a dummy value where the
price goes, and pick the nearest brand or model when theirs is not in the site's list ("Arosa" for an Arona).
The seller's own values stay in the *_listed fields, so the rules can change and run again on old listings.
"""

import json
import re
import unicodedata
from collections import Counter, defaultdict

PRICE_RANGE = (3000, 990000)   # TND
KM_RANGE = (1000, 500000)
IN_THOUSANDS = (10, 400)       # a price of 62 means 62 000 DT
KM_IN_THOUSANDS = (20, 500)    # a mileage of 160 means 160 000 km
MIN_KM_PER_YEAR = 3000         # below this, a mileage read in thousands is doubtful
MIN_SAME_NAME = 3              # listings needed before a typed model name counts as a real one

NOT_A_CAR = re.compile(
    r"^(\d{1,2} |les |divers |a vendre |av |vente |lot )?(pieces?|pneus?|jantes?|phares?|feux?|pare chocs?|pare brise|capot|moteur|boite (de )?vitesses?|sieges?|"
    r"barres?|aspirateur|autoradio|poste|housses?|tapis|batteries?|calculateur|epave|kit (de )?(securite|distribution|embrayage)|porte bagages?|malle|cric)\b"
    r"|^(je |nlawej je )?(cherche|recherche|achat)\b|^(\w+ )?location\b|\blocation (de|des|avec|par|pour|mensuelle|voitures?)\b|\b(a louer|je cherche|epaviste|pieces de rechange|pour pieces)\b")
LEASE = re.compile(r"\b(leasing|lising|laising|lesinge?|passation|transfert (de |du )?(dossier|leasing|credit))\b")

BRAND_ALIASES = {
    "peugoet": "peugeot", "mercedes": "mercedes benz", "gwm": "great wall", "haval": "great wall", "gac": "gac motor", "rover": "land rover",
    "omoda": "omoda jaecoo", "jaecoo": "omoda jaecoo", "vw": "volkswagen", "wolswagen": "volkswagen", "range rover": "land rover",
    "pegout": "peugeot", "peugeout": "peugeot", "hundai": "hyundai", "huyndai": "hyundai", "scoda": "skoda", "cherry": "chery", "citroin": "citroen",
}
# First entries of the site's brand list, picked by sellers who did not look for theirs
PLACEHOLDER_BRANDS = {"ac", "acrea", "acura", "autres"}
# Sold used but never new on automobile.tn
OTHER_BRANDS = ("Tesla", "Lexus", "Lada", "Lancia", "Daewoo", "Daihatsu", "Infiniti", "Soueast", "Vinfast", "Smart", "DS", "Abarth", "Iveco", "Isuzu", "Mazda", "Dodge", "Hummer", "Cadillac")
# Brands that are also ordinary words: "Golf 7 Smart line", "mini SUV"
AMBIGUOUS_BRANDS = {"smart", "mini", "bako", "lada", "tata"}
# Model names people write differently from automobile.tn, or for want of the right entry
MODEL_ALIASES = {
    "hyundai": {"i 10": "grand i 10", "gi 10": "grand i 10", "grande i 10": "grand i 10", "tuscon": "tucson"},
    "dacia": {"stepway": "sandero stepway", "stepawy": "sandero stepway"},
    "suzuki": {"jimmy": "jimny", "jemny": "jimny"},
    "toyota": {"hi ace": "hiace", "rav 4": "rav 4"},
    "great wall": {"jolion": "haval jolion", "jolian": "haval jolion", "h 6": "haval h 6"},
    "peugeot": {"k 9": "partner"},
    "renault": {"capture": "captur", "19": "r 19"},
    "mahindra": {"k 8": "kuv 100", "kuv": "kuv 100", "hover": "", "scorpion": "scorpio"},
    "seat": {"arouna": "arona"},
    "land rover": {"evoque": "range rover evoque", "range evoque": "range rover evoque", "velar": "range rover velar", "range rover vogue": "range rover"},
    "mg": {"rx 5": "rx 5", "gs": "gs", "one": "one", "e zs": "zs", "ehs": "e hs"},
    "geely": {"gx 3": "gx 3", "gk gl": "", "gk gs": "", "mk gt": ""},
    "volkswagen": {"passat cc": "passat cc", "t roc": "t roc", "troc": "t roc", "tcross": "t cross"},
    "chery": {"tigo": "tiggo", "exceed": "exceed"},
}
# "C180", "320d": the number names the engine, the first character the model
MODEL_CODES = {
    "mercedes benz": (re.compile(r"\b(?:classe? )?([abces]) ?(?:classe? )?(?:1[6-9]0|2[0-9]0|3[0-9]0|4[0-9]0|5[0-9]0|3[5]|4[35]|63)(?: ?[a-z]{1,3})?\b"), "classe "),
    "bmw": (re.compile(r"\b(?:serie )?([1-8])(?:1[4-8]|2[0358]|3[05]|4[05]|50)(?= |$)"), "serie "),
}
BODIES = ("gran coupe", "grand coupe", "coupe", "sportback", "berline", "sedan", "simple cabine", "double cabine", "3 portes", "5 portes", "5 p", "combi", "van", "cargo", "fourgon")
# Dropped from model names: listings never say them
NOISE = re.compile(r"\b(populaire|calligraphy|\d+ places|classe|class|hybride?|hybrid|phev|hev|plug in|electric|electrique)\b")


def words(text):
    """Lowercase ASCII words, with letters and digits apart: "GX3 Pro" -> "gx 3 pro"."""
    text = unicodedata.normalize("NFKD", (text or "").replace("+", " ")).lower()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", text)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


PHONE = re.compile(r"(?<!\d)(\+?216[\s.]?)?[2-9]\d(([\s.\-/]?\d{3}){2}|([\s.\-/]\d\d){3})(?!\d)")


def without_phones(text):
    return PHONE.sub(" ", unicodedata.normalize("NFKC", text or ""))


def title_words(title):
    """Words of a title without phone numbers, engine sizes and the car wanted in exchange."""
    title = re.sub(r"(?<![\d.,])[0-6][.,]\d(?!\d)\s*[lL]?\b", " ", without_phones(title))
    return re.sub(r"\bechange (contre|avec|par|vers|pour)\b.*", " ", words(title))


def body_of(name):
    return next((b for b in BODIES if re.search(rf"\b{b}\b", name)), None)


def base_of(name):
    """Model name without body or powertrain: "tucson hybride" -> "tucson"."""
    base = NOISE.sub(" ", name)
    for body in BODIES:
        base = re.sub(rf"\b{body}\b", " ", base)
    base = " ".join(base.split())
    # "Classe C" keeps its word: a lone letter matches anything
    if len(base) == 1 and base.isalpha():
        return f"classe {base}" if re.search(r"\bclasse?\b", name) else ""
    return base


# --- Price and mileage --------------------------------------------------------------------------

AMOUNT = r"(\d{2,3})(?:[\s.,]?(\d{3}))?"
LABELLED_PRICE = re.compile(rf"(?i)\bprix\b[^\d\n]{{0,20}}{AMOUNT}(?![\d.,]*\d|\s?(?:k(?:l)?m|\d\d))")
CURRENCY_PRICE = re.compile(rf"(?i)(?<![\d.,])(?<!\d\s){AMOUNT}\s*(?:(?:m|mille?s?|000)?\s*(?:dt|tnd|dinars?)\b|mille?s?\s+(?:dt|dinars?)|\$)")
BARE_PRICE = re.compile(r"(?i)(?<!km )(?<!klm )(?<!kilometrage )(?<!kilométrage )(?<![\d.,])(?<!\d\s)(\d{2,3})[.\s](\d{3})(?![.,]?\d|\s?\d|\s?(?:k(?:l)?m|m?kl?m))")


def in_range(value, bounds):
    return value is not None and bounds[0] <= value <= bounds[1]


def believable_price(price, typed=False):
    """Asking prices are round: 22 907 is a phone number, 12 345 a dummy. The price field gets more trust than text."""
    round_enough = price is not None and (price % 100 in (0, 50, 90, 95, 98, 99) or typed and price % 10 == 0)
    return round_enough and in_range(price, PRICE_RANGE)


def read_price(price, title="", description=""):
    """Asking price in TND: the price field, else an amount the text clearly calls a price."""
    if in_range(price, IN_THOUSANDS):
        price *= 1000
    if believable_price(price, typed=True):
        return price
    title, text = without_phones(title), without_phones(description).split("Kilométrage:")[0]
    for regex, source in ((LABELLED_PRICE, title), (CURRENCY_PRICE, title), (LABELLED_PRICE, text), (CURRENCY_PRICE, text), (BARE_PRICE, title)):
        for m in regex.finditer(source):
            amount = int(m.group(1)) * 1000 + int(m.group(2) or 0)
            if believable_price(amount):
                return amount
    return None


def read_mileage(km, year, listed_in):
    """Mileage in km of a car listed in a given year, or None when the number cannot be one."""
    age = listed_in - year if year else 0
    if in_range(km, KM_IN_THOUSANDS) and age >= 2:
        km *= 1000
        return km if km >= MIN_KM_PER_YEAR * age else None
    return km if in_range(km, KM_RANGE) else None


# --- Brand and model ----------------------------------------------------------------------------

def finder(name, brand_words):
    """Regex for a model name inside a title. Short numbers and years need the brand right before."""
    body = r"\s?".join(re.escape(w) for w in name.split())
    brand = "|".join(re.escape(b).replace(r"\ ", r"\s?") for b in brand_words)
    after = r"(?![a-z0-9])"
    if name[-1].isdigit():
        after += r"(?! ?\d{3}\b| ?(?:km|klm|mkm|mklm|000|ch|cv|dt|mdt)\b)"
    if name.startswith("classe "):
        after += r"(?! (?:vendre|echange))"
    if re.fullmatch(r"\d{1,2}|(19|20)\d\d", name):
        return re.compile(rf"(?:{brand})\s?({body}){after}")
    return re.compile(rf"(?<![a-z0-9])(?:(?:{brand})\s?)?({body}){after}")


class Namer:
    """Finds the real brand and model of a listing from its title, then from the seller's choice."""

    def __init__(self, new_cars, listings):
        """new_cars: (brand, model) names of automobile.tn; listings: dicts with the seller's brand and model"""
        self.brand_labels, self.labels, self.names = {}, {}, defaultdict(set)
        spellings, fields = defaultdict(Counter), defaultdict(Counter)
        for brand, _ in new_cars:
            self.brand_labels[self.brand_key(brand)] = brand
        for brand in OTHER_BRANDS:
            self.brand_labels.setdefault(words(brand), brand)
        for car in listings:
            raw = " ".join((car["brand_listed"] or "").split())
            spellings[self.brand_key(raw)][raw] += 1
        for key, seen in spellings.items():
            if key and key not in PLACEHOLDER_BRANDS and (sum(seen.values()) >= MIN_SAME_NAME):
                self.brand_labels.setdefault(key, max(seen, key=lambda s: (seen[s], s[:1].isupper())))
        self.coupes = {(self.brand_key(b), base_of(words(m))) for b, m in new_cars if "coupe" in words(m)}
        for car in listings:
            brand, model = self.brand_key(car["brand_listed"]), self.field(car["model_listed"])
            if model:
                if "coupe" in model:
                    self.coupes.add((brand, base_of(model)))
                fields[brand, base_of(model)][self.tidy(car["model_listed"])] += 1
        for (brand, base), seen in fields.items():
            # A date or a lone engine number in the model box is not a name
            junk = re.fullmatch(r"\d{3}", base) and brand in ("mercedes benz", "bmw") and base != "190" or re.search(r"\b(19|20)\d\d\b", base) and base not in ("2008", "3008", "5008")
            if brand in self.brand_labels and sum(seen.values()) >= MIN_SAME_NAME and not junk and (len(base) > 1 or base.isdigit()):
                self.names[brand].add(base)
                plain = {s: n for s, n in seen.items() if words(s) == base or words(s) == f"classe {base}"} or seen
                self.labels[brand, base] = max(plain, key=lambda s: (plain[s], s))
        for brand, model in sorted(new_cars, key=lambda bm: -len(bm[1])):
            brand, name = self.brand_key(brand), words(model)
            base = base_of(name)
            if base:
                self.names[brand].add(base)
                self.labels[brand, base] = self.strip_label(model, base)
        for brand, aliases in MODEL_ALIASES.items():
            for alias, base in aliases.items():
                if base:
                    self.names[brand].add(base)
                    self.labels.setdefault((brand, base), re.sub(r"(?<=[A-Z]) (?=\d)", "", base.upper()) if len(base) <= 5 else base.title())
                elif alias in self.names[brand]:
                    self.names[brand].discard(alias)
        self.finders = {}
        for brand, names in self.names.items():
            spoken = [brand] + [a for a, b in BRAND_ALIASES.items() if b == brand]
            aliases = MODEL_ALIASES.get(brand, {})
            self.finders[brand] = [(finder(n, spoken), n) for n in names if n not in aliases] + [(finder(a, spoken), b) for a, b in aliases.items() if b]
        spoken = [b for b in [*self.brand_labels, *BRAND_ALIASES] if len(b) > 2 and b not in PLACEHOLDER_BRANDS] + ["mg", "vw"]
        self.brand_finder = re.compile(r"\b(" + "|".join(re.escape(b) for b in sorted(spoken, key=len, reverse=True)) + r")\b")
        # Model names that belong to one brand only and cannot be an ordinary word
        owners = defaultdict(set)
        for brand, names in self.names.items():
            for n in names:
                owners[n].add(brand)
        self.owners = {n: next(iter(b)) for n, b in owners.items() if len(b) == 1}
        self.distinctive = {n: next(iter(b)) for n, b in owners.items() if len(b) == 1 and re.match(r"[a-z]{4,}", n) and n.split()[0] not in COMMON_WORDS}

    @staticmethod
    def tidy(text):
        """The site's own typos: "over.Range Rover", "Renault.Clio"; whole ads typed in the box are no name"""
        text = " ".join((text or "").split(".")[-1].split())
        return text if len(text) <= 30 and words(text) not in ("autre", "autres") else ""

    def field(self, text):
        return words(self.tidy(text))

    @staticmethod
    def strip_label(label, base):
        """Shortest start of a label that still spells the model: "Tucson Hybride" -> "Tucson" """
        parts = label.split()
        for n in range(1, len(parts) + 1):
            if words(" ".join(parts[:n])) in (base, f"classe {base}"):
                return " ".join(parts[:n])
        return label

    def brand_key(self, raw):
        key = words(raw)
        key = BRAND_ALIASES.get(key, key)
        if key in self.brand_labels or not self.brand_labels:
            return key
        # Some ads carry their whole text in the brand box
        return next((b for b in sorted(self.brand_labels, key=len, reverse=True) if key.startswith(b + " ")), key)

    def in_title(self, brand, title):
        found = [(m.start(1), -len(m.group(1)), base) for regex, base in self.finders.get(brand, []) if (m := regex.search(title))]
        code, prefix = MODEL_CODES.get(brand, (None, ""))
        if code and (m := code.search(title)):
            found.append((m.start(1), 0, prefix + m.group(1)))
        return min(found)[2] if found else ""

    def identify(self, car):
        """(brand key, model base name) of a listing; empty strings when unknown"""
        title = title_words(car["full_name"])
        brand, model = self.brand_key(car["brand_listed"]), base_of(self.field(car["model_listed"]))
        model = MODEL_ALIASES.get(brand, {}).get(model, model)
        if brand in PLACEHOLDER_BRANDS:
            brand, model = "", ""
        spoken = [BRAND_ALIASES.get(b, b) for b in self.brand_finder.findall(title)]
        named = self.in_title(brand, title) if brand else ""
        others = [b for b in spoken if not brand or b not in AMBIGUOUS_BRANDS]
        if others and brand not in spoken:
            other = self.in_title(others[0], title)
            # "Renault Duster" filed under Dacia is a Dacia
            if other or not named:
                brand, model, named = others[0], "", other
        if not named and not spoken:
            other = [(m.start(), -len(n), b, n) for n, b in self.distinctive.items() if b != brand and (m := re.search(rf"\b{re.escape(n)}\b", title))]
            if other:
                _, _, brand, named = min(other)
        if not brand and title in self.owners:
            brand, named = self.owners[title], title
        # "Golf 1.5 TSI" filed under "Golf 8" is a Golf 8
        if named and f" {named} " not in f" {model} ":
            model = named
        if (brand, model) == ("hyundai", "grand i 10") and (car["year"] or 9999) < 2014 and "grand" not in title:
            model = "i 10"
        return brand, model

    def label(self, brand, base, car):
        """Names to show: ("Haval", "Jolion"), ("Mercedes-Benz", "GLC Coupé")"""
        brand_label = self.brand_labels.get(brand) or self.tidy(car["brand_listed"] if brand and len(brand) < 20 else "")
        if brand_label.islower():
            brand_label = brand_label.title()
        model = self.labels.get((brand, base), "") if base != brand else ""
        if (brand, base) == ("hyundai", "i 10"):
            model = "i10"
        if not model and base:
            model = "" if base == brand else self.tidy(car["model_listed"]) if base == base_of(self.field(car["model_listed"])) else base.title()
        said = f'{title_words(car["full_name"])} {self.field(car["model_listed"])}'
        if model and (brand, base) in self.coupes and re.search(r"\bcoupe\b", said) and "coupe" not in words(model):
            model += " Gran Coupé" if re.search(r"\bgrand? coupe\b", said) else " Coupé"
        if brand == "great wall" and (base.startswith("haval") or "haval" in words(car["brand_listed"])):
            brand_label, model = "Haval", re.sub(r"(?i)^haval ", "", model)
        return brand_label, model


COMMON_WORDS = {"express", "partner", "expert", "combo", "cargo", "city", "sport", "fusion", "classe", "serie", "one", "cooper", "super", "prado", "master", "boxer",
                "transit", "tepee", "spark", "ranger", "commander", "compass", "trooper", "daily", "note", "focus", "space", "range", "scenic", "rapid", "scala", "galaxy", "venue",
                "seal", "dolphin", "phantom", "smart", "standard", "premier", "active", "bongo", "pick", "landwind", "aveo", "pro", "urban", "elite", "track", "grand", "tiger", "captain",
                "utilitaire", "voiture", "autre", "autres", "camion", "camionnette", "break", "coupe", "cabriolet"}


# --- Whole listings -----------------------------------------------------------------------------

def new_car_names(path="data/car_timeline.json"):
    """(brand, model) of every new car seen on automobile.tn, the reference for spelling"""
    try:
        with open(path, encoding="utf-8") as f:
            return sorted({(c["brand"], c["model"]) for c in json.load(f)["cars"].values()})
    except (OSError, ValueError, KeyError):
        return []


def keep_listed(car):
    """Give a listing saved before the *_listed fields existed its seller's values, less the prices misread at the time."""
    if "price_listed" not in car:
        car.update(brand_listed=car["brand"], model_listed=car["model"], mileage_listed=car["mileage_km"],
                   price_listed=car["price_tnd"] if believable_price(car["price_tnd"]) else None)
    return car


def clean_listings(cars, new_cars):
    """Clean listing dicts in place from their *_listed fields; returns those that are cars for sale."""
    namer, kept, seen = Namer(new_cars, cars), [], set()
    for car in cars:
        title = words(car["full_name"])
        brand, model = namer.identify(car)
        car["brand"], car["model"] = namer.label(brand, model, car)
        listed_in = int((car["listing_date"] or car["scraped_at"])[:4])
        if car["year"] and not 1950 <= car["year"] <= listed_in + 1:
            car["year"] = None
        car["mileage_km"] = read_mileage(car["mileage_listed"], car["year"], listed_in)
        price = car["price_listed"]
        # A price equal to the mileage is the mileage; a lease transfer is not the price of the car
        car["price_tnd"] = price if price not in (car["mileage_listed"], car["mileage_km"]) and not LEASE.search(title) else None
        if not car["brand"] or NOT_A_CAR.search(title):
            continue
        # The same car is often posted several times under different titles
        same = tuple(car[k] for k in ("brand", "model", "year", "price_tnd", "mileage_km"))
        if all(same):
            if same in seen:
                continue
            seen.add(same)
        kept.append(car)
    return kept
