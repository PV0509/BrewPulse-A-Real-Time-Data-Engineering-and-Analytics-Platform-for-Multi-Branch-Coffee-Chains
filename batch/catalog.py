"""Reference data shared by the history generator and the batch ETL.

Mirrors postgres/init/02_seed.sql. The ETL itself maps against the live
PostgreSQL catalog; this module only describes how the old branch POS
systems spelled things, which PostgreSQL does not know.
"""

from datetime import date, timedelta

KHR_PER_USD = 4100

# code -> (branch_id, city, POS export format, opened_on, base orders per day)
BRANCHES = {
    "BKK1": (1, "Phnom Penh", "A", date(2023, 3, 1), 140),
    "TTP": (2, "Phnom Penh", "A", date(2023, 9, 15), 100),
    "RVF": (3, "Phnom Penh", "A", date(2024, 2, 1), 130),
    "SRP": (4, "Siem Reap", "B", date(2024, 6, 1), 110),
    "BTB": (5, "Battambang", "B", date(2025, 1, 10), 60),
    "KPT": (6, "Kampot", "A12", date(2026, 3, 1), 50),
}

# How format-B exports name their store.
STORE_NAMES = {"Siem Reap": "SRP", "SiemReap": "SRP", "Battambang": "BTB", "Battambong": "BTB"}

# sku -> (product_id, name, category, current price USD)
PRODUCTS = {
    "COF-ESP": (1, "Espresso", "Coffee", 1.50),
    "COF-AMH": (2, "Hot Americano", "Coffee", 2.00),
    "COF-AMI": (3, "Iced Americano", "Coffee", 2.25),
    "COF-LAT": (4, "Hot Latte", "Coffee", 2.75),
    "COF-LTI": (5, "Iced Latte", "Coffee", 3.00),
    "COF-CAP": (6, "Cappuccino", "Coffee", 2.75),
    "COF-MOC": (7, "Mocha", "Coffee", 3.25),
    "COF-CRM": (8, "Caramel Macchiato", "Coffee", 3.50),
    "COF-KIC": (9, "Khmer Iced Coffee", "Coffee", 2.00),
    "TEA-MAT": (10, "Matcha Latte", "Tea", 3.25),
    "TEA-LEM": (11, "Iced Lemon Tea", "Tea", 1.75),
    "FRP-CAR": (12, "Caramel Frappe", "Frappe", 3.75),
    "SOD-PAS": (13, "Passion Fruit Soda", "Soda", 2.25),
    "BAK-CRO": (14, "Butter Croissant", "Bakery", 1.75),
    "BAK-BAN": (15, "Banana Cake", "Bakery", 1.50),
    "FOO-SAN": (16, "Chicken Sandwich", "Food", 3.50),
}

# Misspellings and local names seen in the old exports -> sku.
PRODUCT_ALIASES = {
    "americano": "COF-AMH", "hot americano": "COF-AMH", "americano hot": "COF-AMH",
    "ice americano": "COF-AMI", "iced americano": "COF-AMI", "americano ice": "COF-AMI",
    "latte": "COF-LAT", "late": "COF-LAT", "hot latte": "COF-LAT",
    "iced latte": "COF-LTI", "ice latte": "COF-LTI", "latte ice": "COF-LTI",
    "capuccino": "COF-CAP", "cappucino": "COF-CAP", "cappuccino": "COF-CAP",
    "mocca": "COF-MOC", "mocha": "COF-MOC",
    "caramel macchiato": "COF-CRM", "caramel machiato": "COF-CRM",
    "khmer iced coffee": "COF-KIC", "kafe tuk doh ko": "COF-KIC", "iced coffee condensed milk": "COF-KIC",
    "khmer coffee": "COF-KIC",
    "espresso": "COF-ESP", "expresso": "COF-ESP",
    "matcha latte": "TEA-MAT", "green tea latte": "TEA-MAT",
    "iced lemon tea": "TEA-LEM", "lemon tea": "TEA-LEM",
    "caramel frappe": "FRP-CAR", "caramel frappuccino": "FRP-CAR",
    "passion fruit soda": "SOD-PAS", "passion soda": "SOD-PAS",
    "butter croissant": "BAK-CRO", "croissant": "BAK-CRO",
    "banana cake": "BAK-BAN", "num banana cake": "BAK-BAN",
    "chicken sandwich": "FOO-SAN", "sandwich": "FOO-SAN",
}

PAYMENT_ALIASES = {
    "cash": "cash", "khr cash": "cash", "usd cash": "cash",
    "card": "card", "visa": "card", "mastercard": "card", "credit card": "card",
    "aba": "aba_qr", "aba pay": "aba_qr", "aba qr": "aba_qr", "khqr": "aba_qr", "aba_qr": "aba_qr",
    "wing": "wing", "wing money": "wing",
    "grab": "delivery_app", "foodpanda": "delivery_app", "delivery": "delivery_app", "nham24": "delivery_app",
    "delivery_app": "delivery_app",
}

CHANNEL_ALIASES = {
    "dine-in": "walk_in", "dine in": "walk_in", "walk-in": "walk_in", "walk in": "walk_in", "walk_in": "walk_in",
    "takeaway": "pickup", "take away": "pickup", "pickup": "pickup", "pick-up": "pickup",
    "delivery": "delivery",
}

STATUS_ALIASES = {
    "completed": "completed", "ok": "completed", "paid": "completed", "done": "completed",
    "refunded": "refunded", "refund": "refunded",
    "void": "voided", "voided": "voided", "cancelled": "voided", "canceled": "voided",
}

# Ingredient name -> (ingredient_id, unit, reorder level per day-of-cover, refill)
INGREDIENTS = {
    "Coffee beans": (1, "g"), "Fresh milk": (2, "ml"), "Condensed milk": (3, "ml"), "Ice": (4, "g"),
    "Matcha powder": (5, "g"), "Caramel syrup": (6, "ml"), "Chocolate sauce": (7, "ml"), "Tea leaves": (8, "g"),
    "Lemon": (9, "pcs"), "Passion fruit syrup": (10, "ml"), "Soda water": (11, "ml"), "Croissant": (12, "pcs"),
    "Banana cake": (13, "pcs"), "Chicken sandwich": (14, "pcs"), "Cups and lids": (15, "pcs"),
}

RECIPES = {
    "COF-ESP": {"Coffee beans": 18, "Cups and lids": 1},
    "COF-AMH": {"Coffee beans": 18, "Cups and lids": 1},
    "COF-AMI": {"Coffee beans": 18, "Ice": 150, "Cups and lids": 1},
    "COF-LAT": {"Coffee beans": 18, "Fresh milk": 200, "Cups and lids": 1},
    "COF-LTI": {"Coffee beans": 18, "Fresh milk": 180, "Ice": 150, "Cups and lids": 1},
    "COF-CAP": {"Coffee beans": 18, "Fresh milk": 150, "Cups and lids": 1},
    "COF-MOC": {"Coffee beans": 18, "Fresh milk": 180, "Chocolate sauce": 30, "Cups and lids": 1},
    "COF-CRM": {"Coffee beans": 18, "Fresh milk": 180, "Caramel syrup": 30, "Ice": 100, "Cups and lids": 1},
    "COF-KIC": {"Coffee beans": 25, "Condensed milk": 40, "Ice": 150, "Cups and lids": 1},
    "TEA-MAT": {"Matcha powder": 6, "Fresh milk": 200, "Ice": 100, "Cups and lids": 1},
    "TEA-LEM": {"Tea leaves": 5, "Lemon": 1, "Ice": 150, "Cups and lids": 1},
    "FRP-CAR": {"Coffee beans": 18, "Fresh milk": 150, "Caramel syrup": 40, "Ice": 250, "Cups and lids": 1},
    "SOD-PAS": {"Passion fruit syrup": 40, "Soda water": 250, "Ice": 150, "Cups and lids": 1},
    "BAK-CRO": {"Croissant": 1},
    "BAK-BAN": {"Banana cake": 1},
    "FOO-SAN": {"Chicken sandwich": 1},
}

PERISHABLE = {"Fresh milk", "Croissant", "Banana cake", "Chicken sandwich", "Lemon"}


def holidays(year):
    """Cambodian public holidays that change cafe traffic (approximate dates)."""
    days = {
        date(year, 1, 1): "International New Year",
        date(year, 1, 7): "Victory over Genocide Day",
        date(year, 4, 14): "Khmer New Year",
        date(year, 4, 15): "Khmer New Year",
        date(year, 4, 16): "Khmer New Year",
        date(year, 5, 1): "Labour Day",
        date(year, 11, 9): "Independence Day",
        date(year, 12, 25): "Christmas",
    }
    pchum_ben = {2024: (10, 1), 2025: (9, 21), 2026: (10, 10), 2027: (9, 29)}
    water = {2024: (11, 14), 2025: (11, 4), 2026: (11, 23), 2027: (11, 12)}
    if year in pchum_ben:
        m, d = pchum_ben[year]
        for k in range(3):
            days[date(year, m, d) + timedelta(days=k)] = "Pchum Ben"
    if year in water:
        m, d = water[year]
        for k in range(3):
            days[date(year, m, d) + timedelta(days=k)] = "Water Festival"
    return days
