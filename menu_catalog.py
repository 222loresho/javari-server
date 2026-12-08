import re
import unicodedata
from html.parser import HTMLParser
from urllib.request import Request, urlopen

from extensions import db
from models.category import Category
from models.product import Product

# Customer menu (qr-menu) items that are not yet on the POS, grouped by category.
# Synonyms of products that already exist in the POS are intentionally omitted:
# Crunchy Slim Fries, Masala Fries, Poussin Fries, Samosas, Beef Sausages,
# Margarita, Long Island Iced Tea.
MENU_CATALOG = [
    ("Chips and sides", [
        ("Garlic Fries", 400),
        ("Pepper Fries", 400),
        ("Mashed Potatoes", 400),
        ("Potato Wedges", 400),
        ("Saute Potatoes", 400),
        ("Maru Bhajia", 400),
        ("Roast Potatoes", 400),
        ("Ugali", 100),
        ("Vegetable Rice", 200),
        ("Plain Rice", 320),
        ("Matoke", 300),
    ]),
    ("Bitings", [
        ("Fish Fingers", 400),
        ("Chicken Nuggets", 300),
        ("2 Choma Sausages and Fries", 400),
        ("Chilli Beef Strips", 320),
    ]),
    ("Mains & Grills", [
        ("BBQ and Bacon Burger", 400),
        ("Butter Chicken", 400),
        ("Paneer Butter Masala", 400),
        ("Sweet and Sour Chicken", 400),
        ("Chicken Tikka", 400),
        ("Chicken Wings", 800),
        ("Grilled Beef 1kg", 1000),
        ("Grilled Beef 1/2kg", 650),
        ("Goat Choma 1kg", 1400),
        ("Goat Choma 1/2kg", 700),
        ("Grilled Chicken Full", 1400),
        ("1/2 BBQ Chicken", 700),
        ("Kienyeji Chicken Choma Full", 1800),
        ("Beef Dry Fry 1kg", 1550),
        ("Chicken Dry Fry Full", 1600),
        ("Dry Fried Chicken Half", 850),
        ("Fish & Ugali", 700),
        ("Chicken & Rice", 600),
        ("Beef & Rice", 650),
    ]),
    ("Soups", [
        ("Chicken Soup", 300),
        ("Beef Soup", 300),
        ("Goat Soup", 350),
        ("Mushroom Soup", 300),
        ("Vegetable Soup", 250),
    ]),
    ("Juices", [
        ("Carrot Juice", 350),
        ("Pineapple Juice", 300),
        ("Berry Blast Antioxidant", 380),
        ("Detoxifying Green Juice", 320),
        ("Cleansing Green Elixir With Sugarcane Juice", 320),
    ]),
    ("Hot Drinks", [
        ("Espresso", 200),
        ("Coffee with Milk", 250),
        ("Black Tea", 150),
        ("Purple Tea", 180),
        ("White Tea", 850),
    ]),
    ("Cocktail", [
        ("Dawa", 850),
        ("Mojito", 650),
        ("Strawberry Daiquiri", 700),
        ("Pina Colada", 750),
        ("Aperol Spritz", 850),
        ("Passion Mojito", 850),
    ]),
]


GITHUB_MENU_PAGES = (
    "https://raw.githubusercontent.com/222loresho/QR-MENU/main/menu.html",
    "https://raw.githubusercontent.com/222loresho/QR-MENU/main/drinks.html",
)
MENU_SOURCE_ALIASES = {
    "detoxyfying green juice": "Detoxifying Green Juice",
    "piña colada": "Pina Colada",
}
MENU_SOURCE_OMISSIONS = {
    "Crunchy Slim Fries", "Masala Fries", "Poussin Fries", "Beef Sausages",
    "Samosas", "Margarita", "Long Island Iced Tea",
}


def _norm(name):
    value = unicodedata.normalize("NFKD", str(name or "").lower())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", value.replace("&", " and ")).strip()


def _source_category(heading):
    heading = _norm(heading)
    if "chips" in heading or "sides" in heading:
        return "Chips and sides"
    if "bitings" in heading:
        return "Bitings"
    if "grilled" in heading or "main dishes" in heading:
        return "Mains & Grills"
    if "soups" in heading:
        return "Soups"
    if "juices" in heading:
        return "Juices"
    if "beverages" in heading:
        return "Hot Drinks"
    if "cocktails" in heading:
        return "Cocktail"
    return None


class _MenuPageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.category = None
        self.heading = None
        self.capture = None
        self.buffer = []
        self.name = None
        self.items = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section":
            self.category = None
        if tag == "h2":
            self.heading = []
        if tag == "span":
            classes = (attrs.get("class") or "").split()
            if "name" in classes or "price" in classes:
                self.capture = "name" if "name" in classes else "price"
                self.buffer = []

    def handle_data(self, data):
        if self.heading is not None:
            self.heading.append(data)
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "h2" and self.heading is not None:
            self.category = _source_category(" ".join(self.heading))
            self.heading = None
        if tag == "span" and self.capture:
            value = " ".join("".join(self.buffer).split())
            if self.capture == "name":
                self.name = value
            elif self.name and self.category:
                digits = re.sub(r"[^0-9]", "", value)
                if digits:
                    self.items.append((self.category, self.name, int(digits)))
                self.name = None
            self.capture = None
            self.buffer = []


def fetch_github_menu_catalog():
    """Read the 55 POS backbone products from the published QR-MENU pages."""
    source_items = []
    for url in GITHUB_MENU_PAGES:
        request = Request(url, headers={"User-Agent": "Vendaura-POS/1.0"})
        try:
            with urlopen(request, timeout=12) as response:
                page = response.read().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise RuntimeError("Could not reach the GitHub QR-MENU source") from exc
        parser = _MenuPageParser()
        parser.feed(page)
        source_items.extend(parser.items)

    canonical = {
        _norm(name): (category, name)
        for category, items in MENU_CATALOG
        for name, _price in items
    }
    omitted = {_norm(name) for name in MENU_SOURCE_OMISSIONS}
    grouped = {}
    for category, source_name, price in source_items:
        key = _norm(source_name)
        if key in omitted or (key == _norm("Dawa") and category == "Hot Drinks"):
            continue
        name = MENU_SOURCE_ALIASES.get(source_name.lower(), source_name)
        canonical_entry = canonical.get(_norm(name))
        if canonical_entry:
            category, name = canonical_entry
        grouped.setdefault(category, []).append((name, price))

    catalog = [(category, items) for category, items in grouped.items()]
    count = sum(len(items) for _category, items in catalog)
    if count != 55:
        raise RuntimeError(
            f"GitHub QR-MENU contains {count} backbone products; expected 55"
        )
    return catalog


def sync_menu(market_id=None, catalog=None):
    """Insert missing QR-MENU products into one market catalog.

    Matching is scoped to the market and uses normalized names, so repeat
    calls preserve existing product prices and stock. New market products
    start at zero stock.
    """
    existing = {
        _norm(p.name) for p in Product.query.filter_by(market_id=market_id).all()
    }
    categories = {
        _norm(c.name): c for c in Category.query.filter_by(market_id=market_id).all()
    }
    added = 0

    for category_name, items in (catalog if catalog is not None else MENU_CATALOG):
        category = categories.get(_norm(category_name))
        if category is None:
            category = Category(name=category_name, market_id=market_id)
            db.session.add(category)
            db.session.flush()
            categories[_norm(category_name)] = category

        for name, price in items:
            if _norm(name) in existing:
                continue
            db.session.add(Product(
                name=name,
                price=price,
                stock=0 if market_id is not None else 100,
                category_id=category.id,
                market_id=market_id,
            ))
            existing.add(_norm(name))
            added += 1

    db.session.commit()
    return added
