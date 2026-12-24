"""Menu items added after the first release, for databases that already exist and new ones alike.

access.setup runs this on every start. It only adds what is missing, so a price or
on/off change made later in PostgreSQL is kept. Debezium, the simulator and the
batch product dimension pick new rows up from the tables by themselves.
"""

# name, unit, unit cost, then opening stock / reorder point / delivery size for an average branch
INGREDIENTS = [
    ("Strawberry syrup", "ml", 0.0110, 1500, 500, 2500),
    ("Cookie crumbs", "g", 0.0120, 1200, 400, 2000),
    ("Peach syrup", "ml", 0.0100, 1500, 500, 2500),
    ("Ham and cheese toast", "pcs", 0.9500, 25, 8, 40),
    ("Fried rice portion", "pcs", 1.1000, 25, 8, 40),
    ("French fries", "g", 0.0040, 6000, 2000, 8000),
]

# sku, name, category, size, price, cost, recipe
PRODUCTS = [
    ("FRP-MAT", "Matcha Frappe", "Frappe", "Large", 3.95, 1.20,
     {"Matcha powder": 6, "Fresh milk": 150, "Ice": 250, "Cups and lids": 1}),
    ("FRP-MOC", "Mocha Frappe", "Frappe", "Large", 3.95, 1.10,
     {"Coffee beans": 18, "Fresh milk": 150, "Chocolate sauce": 40, "Ice": 250, "Cups and lids": 1}),
    ("FRP-COO", "Cookies and Cream Frappe", "Frappe", "Large", 4.25, 1.05,
     {"Fresh milk": 180, "Cookie crumbs": 40, "Ice": 250, "Cups and lids": 1}),
    ("FRP-STR", "Strawberry Frappe", "Frappe", "Large", 3.95, 1.00,
     {"Fresh milk": 150, "Strawberry syrup": 45, "Ice": 250, "Cups and lids": 1}),
    ("TEA-THA", "Thai Milk Tea", "Tea", "Regular", 2.50, 0.60,
     {"Tea leaves": 8, "Condensed milk": 40, "Ice": 150, "Cups and lids": 1}),
    ("TEA-PEA", "Peach Iced Tea", "Tea", "Regular", 2.25, 0.60,
     {"Tea leaves": 5, "Peach syrup": 35, "Ice": 150, "Cups and lids": 1}),
    ("TEA-GRN", "Hot Green Tea", "Tea", "Regular", 1.75, 0.25,
     {"Tea leaves": 5, "Cups and lids": 1}),
    ("FOO-HCT", "Ham and Cheese Toast", "Food", "Piece", 3.25, 0.95, {"Ham and cheese toast": 1}),
    ("FOO-RIC", "Fried Rice", "Food", "Plate", 3.75, 1.10, {"Fried rice portion": 1}),
    ("FOO-FRI", "French Fries", "Food", "Bowl", 2.25, 0.80, {"French fries": 200}),
]


def add_menu(cur):
    """Add missing ingredients, stock, products and recipes. Returns how many products were new."""
    added = 0
    for name, unit, cost, stock, reorder, refill in INGREDIENTS:
        cur.execute("INSERT INTO ingredients (ingredient_name, unit, unit_cost) SELECT %s, %s, %s "
                    "WHERE NOT EXISTS (SELECT 1 FROM ingredients WHERE ingredient_name = %s)", (name, unit, cost, name))
        # A bigger branch holds more, in the same proportion as its other stock (coffee beans: 2,000 g on average).
        cur.execute("""
            INSERT INTO inventory_levels (branch_id, ingredient_id, quantity_on_hand, reorder_point, reorder_qty)
            SELECT beans.branch_id, i.ingredient_id, round(%s * f, 2), round(%s * f, 2), round(%s * f, 2)
            FROM (SELECT l.branch_id, l.reorder_point / 2000 AS f FROM inventory_levels l
                  JOIN ingredients c USING (ingredient_id) WHERE c.ingredient_name = 'Coffee beans') beans
            JOIN ingredients i ON i.ingredient_name = %s
            WHERE NOT EXISTS (SELECT 1 FROM inventory_levels x
                              WHERE x.branch_id = beans.branch_id AND x.ingredient_id = i.ingredient_id)""",
                    (stock, reorder, refill, name))
    for sku, name, category, size, price, cost, recipe in PRODUCTS:
        cur.execute("INSERT INTO products (sku, product_name, category, size, unit_price, unit_cost) "
                    "SELECT %s, %s, %s, %s, %s, %s WHERE NOT EXISTS (SELECT 1 FROM products WHERE sku = %s) "
                    "RETURNING product_id", (sku, name, category, size, price, cost, sku))
        row = cur.fetchone()
        if row:
            added += 1
            for ingredient, quantity in recipe.items():
                cur.execute("INSERT INTO recipes (product_id, ingredient_id, quantity) "
                            "SELECT %s, ingredient_id, %s FROM ingredients WHERE ingredient_name = %s",
                            (row[0], quantity, ingredient))
    return added
