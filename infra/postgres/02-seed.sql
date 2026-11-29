-- Seed data sized so the unpaginated endpoint really does return ~40-50 MB.
-- 40k orders x (one fat notes column + 3 line items with descriptions)
-- is what makes the payload incident reproducible instead of theoretical.

INSERT INTO users (email, full_name, status, created_at)
SELECT
    'user' || g || '@example.com',
    'Customer ' || g,
    CASE WHEN g % 97 = 0 THEN 'disabled' ELSE 'active' END,
    now() - (g || ' minutes')::interval
FROM generate_series(1, 2000) g;

INSERT INTO inventory (sku, name, on_hand, reserved, warehouse)
SELECT
    'SKU-' || lpad(g::text, 6, '0'),
    (ARRAY['Steel Bracket','Copper Coil','Rubber Gasket','Brass Fitting',
           'Nylon Washer','Carbon Filter','Ceramic Insulator','Alloy Bolt'])[1 + g % 8]
        || ' ' || (ARRAY['Mk I','Mk II','Mk III','XL','Compact'])[1 + g % 5],
    100 + (g * 7) % 900,
    (g * 3) % 50,
    (ARRAY['pune-1','mumbai-2','nashik-1','hyderabad-3'])[1 + g % 4]
FROM generate_series(1, 3000) g;

INSERT INTO orders (user_id, status, amount_cents, currency, notes, created_at, updated_at)
SELECT
    1 + (g % 2000),
    (ARRAY['pending','paid','shipped','delivered','cancelled'])[1 + g % 5],
    50000 + (g * 137) % 4000000,
    'INR',
    -- a realistic "we kept appending to this field" notes column, ~320 bytes
    'Order placed via web checkout. Customer requested invoice copy by email. '
        || 'Billing address verified against KYC record on file. '
        || 'Delivery window confirmed by the logistics partner for slot '
        || (1 + g % 12) || ' on route ' || (ARRAY['R-NORTH','R-SOUTH','R-EAST','R-WEST'])[1 + g % 4]
        || '. Internal reference ORD-' || lpad(g::text, 8, '0')
        || '. No special handling instructions recorded for this consignment.',
    now() - (g || ' minutes')::interval,
    now() - (g || ' minutes')::interval
FROM generate_series(1, 40000) g;

INSERT INTO order_items (order_id, sku, name, qty, unit_price_cents, description)
SELECT
    o.id,
    'SKU-' || lpad((1 + (o.id * k) % 3000)::text, 6, '0'),
    'Line item ' || k || ' for order ' || o.id,
    1 + (o.id + k) % 5,
    9900 + ((o.id * k) % 250000),
    -- ~220 bytes per item; 3 items per order
    'Dispatched from warehouse bay ' || (1 + (o.id + k) % 20)
        || '. Packaging: standard corrugated, double walled. '
        || 'QC checked and sealed by operator OP-' || lpad(((o.id + k) % 60)::text, 3, '0')
        || '. Batch ' || lpad(((o.id * 7 + k) % 9999)::text, 4, '0')
        || ' manufactured in plant ' || (ARRAY['P1','P2','P3'])[1 + (o.id + k) % 3] || '.'
FROM orders o
CROSS JOIN generate_series(1, 3) k;
