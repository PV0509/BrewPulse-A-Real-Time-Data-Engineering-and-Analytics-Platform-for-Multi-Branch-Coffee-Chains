-- =====================================================================
-- BrewPulse reference data: 6 branches across Cambodia, the menu,
-- ingredients and recipes, staff, loyalty members and opening stock.
-- Prices are in USD, as most Cambodian cafes price their menus.
-- =====================================================================

INSERT INTO branches (branch_code, branch_name, city, latitude, longitude, opened_on, seats) VALUES
 ('BKK1', 'BrewPulse BKK1',             'Phnom Penh',     11.556400, 104.928200, '2023-03-01', 60),
 ('TTP',  'BrewPulse Toul Tom Poung',   'Phnom Penh',     11.542000, 104.917000, '2023-09-15', 45),
 ('RVF',  'BrewPulse Riverside',        'Phnom Penh',     11.573000, 104.930000, '2024-02-01', 70),
 ('SRP',  'BrewPulse Siem Reap',        'Siem Reap',      13.354600, 103.855000, '2024-06-01', 55),
 ('BTB',  'BrewPulse Battambang',       'Battambang',     13.095700, 103.202200, '2025-01-10', 35),
 ('KPT',  'BrewPulse Kampot Riverside', 'Kampot',         10.610400, 104.181000, '2026-03-01', 30);

INSERT INTO ingredients (ingredient_name, unit, unit_cost) VALUES
 ('Coffee beans',        'g',   0.0180),
 ('Fresh milk',          'ml',  0.0015),
 ('Condensed milk',      'ml',  0.0040),
 ('Ice',                 'g',   0.0002),
 ('Matcha powder',       'g',   0.0800),
 ('Caramel syrup',       'ml',  0.0100),
 ('Chocolate sauce',     'ml',  0.0120),
 ('Tea leaves',          'g',   0.0300),
 ('Lemon',               'pcs', 0.1000),
 ('Passion fruit syrup', 'ml',  0.0100),
 ('Soda water',          'ml',  0.0008),
 ('Croissant',           'pcs', 0.4500),
 ('Banana cake',         'pcs', 0.3500),
 ('Chicken sandwich',    'pcs', 0.9000),
 ('Cups and lids',       'pcs', 0.0600);

INSERT INTO products (sku, product_name, category, size, unit_price, unit_cost) VALUES
 ('COF-ESP', 'Espresso',            'Coffee', 'Single',  1.50, 0.40),
 ('COF-AMH', 'Hot Americano',       'Coffee', 'Regular', 2.00, 0.45),
 ('COF-AMI', 'Iced Americano',      'Coffee', 'Regular', 2.25, 0.50),
 ('COF-LAT', 'Hot Latte',           'Coffee', 'Regular', 2.75, 0.70),
 ('COF-LTI', 'Iced Latte',          'Coffee', 'Regular', 3.00, 0.75),
 ('COF-CAP', 'Cappuccino',          'Coffee', 'Regular', 2.75, 0.70),
 ('COF-MOC', 'Mocha',               'Coffee', 'Regular', 3.25, 0.90),
 ('COF-CRM', 'Caramel Macchiato',   'Coffee', 'Regular', 3.50, 0.95),
 ('COF-KIC', 'Khmer Iced Coffee',   'Coffee', 'Regular', 2.00, 0.55),
 ('TEA-MAT', 'Matcha Latte',        'Tea',    'Regular', 3.25, 1.10),
 ('TEA-LEM', 'Iced Lemon Tea',      'Tea',    'Regular', 1.75, 0.40),
 ('FRP-CAR', 'Caramel Frappe',      'Frappe', 'Large',   3.75, 1.05),
 ('SOD-PAS', 'Passion Fruit Soda',  'Soda',   'Regular', 2.25, 0.45),
 ('BAK-CRO', 'Butter Croissant',    'Bakery', 'Piece',   1.75, 0.60),
 ('BAK-BAN', 'Banana Cake',         'Bakery', 'Slice',   1.50, 0.45),
 ('FOO-SAN', 'Chicken Sandwich',    'Food',   'Piece',   3.50, 1.30);

-- Recipes (product sku, ingredient name, quantity)
INSERT INTO recipes (product_id, ingredient_id, quantity)
SELECT p.product_id, i.ingredient_id, r.qty
FROM (VALUES
 ('COF-ESP','Coffee beans',18), ('COF-ESP','Cups and lids',1),
 ('COF-AMH','Coffee beans',18), ('COF-AMH','Cups and lids',1),
 ('COF-AMI','Coffee beans',18), ('COF-AMI','Ice',150), ('COF-AMI','Cups and lids',1),
 ('COF-LAT','Coffee beans',18), ('COF-LAT','Fresh milk',200), ('COF-LAT','Cups and lids',1),
 ('COF-LTI','Coffee beans',18), ('COF-LTI','Fresh milk',180), ('COF-LTI','Ice',150), ('COF-LTI','Cups and lids',1),
 ('COF-CAP','Coffee beans',18), ('COF-CAP','Fresh milk',150), ('COF-CAP','Cups and lids',1),
 ('COF-MOC','Coffee beans',18), ('COF-MOC','Fresh milk',180), ('COF-MOC','Chocolate sauce',30), ('COF-MOC','Cups and lids',1),
 ('COF-CRM','Coffee beans',18), ('COF-CRM','Fresh milk',180), ('COF-CRM','Caramel syrup',30), ('COF-CRM','Ice',100), ('COF-CRM','Cups and lids',1),
 ('COF-KIC','Coffee beans',25), ('COF-KIC','Condensed milk',40), ('COF-KIC','Ice',150), ('COF-KIC','Cups and lids',1),
 ('TEA-MAT','Matcha powder',6), ('TEA-MAT','Fresh milk',200), ('TEA-MAT','Ice',100), ('TEA-MAT','Cups and lids',1),
 ('TEA-LEM','Tea leaves',5), ('TEA-LEM','Lemon',1), ('TEA-LEM','Ice',150), ('TEA-LEM','Cups and lids',1),
 ('FRP-CAR','Coffee beans',18), ('FRP-CAR','Fresh milk',150), ('FRP-CAR','Caramel syrup',40), ('FRP-CAR','Ice',250), ('FRP-CAR','Cups and lids',1),
 ('SOD-PAS','Passion fruit syrup',40), ('SOD-PAS','Soda water',250), ('SOD-PAS','Ice',150), ('SOD-PAS','Cups and lids',1),
 ('BAK-CRO','Croissant',1),
 ('BAK-BAN','Banana cake',1),
 ('FOO-SAN','Chicken sandwich',1)
) AS r(sku, ingredient, qty)
JOIN products p ON p.sku = r.sku
JOIN ingredients i ON i.ingredient_name = r.ingredient;

-- Staff: 1 manager, 1 shift lead and 3 baristas per branch (deterministic names).
INSERT INTO employees (branch_id, full_name, role, hired_on)
SELECT b.branch_id,
       (ARRAY['Sokha','Dara','Vanna','Sreymom','Pisey','Rithy','Chanthy','Kosal','Bopha','Visal',
              'Sophea','Nimol','Ratana','Chenda','Makara','Sovann','Leakhena','Piseth','Sreyneang','Vuthy'])
         [1 + ((b.branch_id * 5 + s.n) % 20)]
       || ' ' ||
       (ARRAY['Chan','Sok','Kim','Heng','Ly','Meas','Pich','Nuon','Keo','Seng'])[1 + ((b.branch_id * 3 + s.n * 7) % 10)],
       CASE s.n WHEN 1 THEN 'manager' WHEN 2 THEN 'shift_lead' ELSE 'barista' END,
       b.opened_on + (s.n * 20)
FROM branches b CROSS JOIN generate_series(1, 5) AS s(n);

-- 3,000 loyalty members.
INSERT INTO customers (loyalty_card, tier, joined_on, home_branch_id)
SELECT 'BP' || lpad(n::text, 6, '0'),
       CASE WHEN n % 20 = 0 THEN 'gold' WHEN n % 5 = 0 THEN 'silver' ELSE 'bronze' END,
       DATE '2023-03-01' + (n % 1300),
       1 + (n % 6)
FROM generate_series(1, 3000) AS g(n);

-- Opening stock. Bigger branches hold more. Reorder points are low enough that the
-- live demo shows low-stock alerts and deliveries within minutes.
INSERT INTO inventory_levels (branch_id, ingredient_id, quantity_on_hand, reorder_point, reorder_qty)
SELECT b.branch_id, i.ingredient_id,
       round(s.stock   * f.factor, 2),
       round(s.reorder * f.factor, 2),
       round(s.refill  * f.factor, 2)
FROM branches b
JOIN (VALUES ('BKK1',1.4),('TTP',1.0),('RVF',1.3),('SRP',1.1),('BTB',0.7),('KPT',0.6)) AS f(code, factor)
  ON f.code = b.branch_code
CROSS JOIN ingredients i
JOIN (VALUES
 ('Coffee beans',        6000,  2000,  8000),
 ('Fresh milk',         30000, 10000, 40000),
 ('Condensed milk',      4000,  1500,  6000),
 ('Ice',                60000, 20000, 80000),
 ('Matcha powder',        400,   150,   600),
 ('Caramel syrup',       2000,   700,  3000),
 ('Chocolate sauce',     1500,   500,  2000),
 ('Tea leaves',           300,   100,   500),
 ('Lemon',                 60,    20,   100),
 ('Passion fruit syrup', 1500,   500,  2500),
 ('Soda water',         15000,  5000, 20000),
 ('Croissant',             40,    12,    60),
 ('Banana cake',           30,    10,    50),
 ('Chicken sandwich',      25,     8,    40),
 ('Cups and lids',        600,   200,  1000)
) AS s(name, stock, reorder, refill) ON s.name = i.ingredient_name;
