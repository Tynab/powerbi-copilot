-- Sample sales data for trying the copilot locally (docker compose up).
-- Creates a read-only login "copilot_reader" that the app should use.

CREATE TABLE customers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    segment VARCHAR(40) NOT NULL,
    city VARCHAR(80) NOT NULL,
    created_at DATE NOT NULL
);

CREATE TABLE products (
    id SERIAL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    category VARCHAR(60) NOT NULL,
    unit_price NUMERIC(12, 2) NOT NULL
);

CREATE TABLE orders (
    id SERIAL PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    channel VARCHAR(40) NOT NULL,
    quantity INTEGER NOT NULL,
    revenue NUMERIC(14, 2) NOT NULL,
    order_date DATE NOT NULL
);

INSERT INTO customers (name, segment, city, created_at)
SELECT
    'Customer ' || g,
    (ARRAY['Enterprise', 'SMB', 'Consumer'])[1 + (g % 3)],
    (ARRAY['Hà Nội', 'TP. Hồ Chí Minh', 'Đà Nẵng', 'Cần Thơ', 'Hải Phòng'])[1 + (g % 5)],
    DATE '2025-01-01' + (g * 3)
FROM generate_series(1, 120) AS g;

INSERT INTO products (name, category, unit_price) VALUES
    ('Laptop Pro 14', 'Laptop', 1450.00),
    ('Laptop Air 13', 'Laptop', 990.00),
    ('Monitor 27"', 'Monitor', 320.00),
    ('Monitor 32" 4K', 'Monitor', 540.00),
    ('Mechanical Keyboard', 'Accessory', 89.00),
    ('Wireless Mouse', 'Accessory', 39.00),
    ('USB-C Dock', 'Accessory', 159.00),
    ('Noise-cancelling Headset', 'Audio', 229.00);

INSERT INTO orders (customer_id, product_id, channel, quantity, revenue, order_date)
SELECT
    1 + (g * 7) % 120,
    p.id,
    (ARRAY['Online', 'Retail', 'Partner'])[1 + (g % 3)],
    q.quantity,
    q.quantity * p.unit_price,
    DATE '2025-01-01' + ((g * 37) % 540)
FROM generate_series(1, 2400) AS g
CROSS JOIN LATERAL (SELECT 1 + (g * 13) % 5 AS quantity) AS q
JOIN products AS p ON p.id = 1 + (g * 11) % 8;

CREATE VIEW monthly_revenue AS
SELECT DATE_TRUNC('month', order_date)::date AS month, SUM(revenue) AS revenue, COUNT(*) AS orders
FROM orders
GROUP BY 1;

CREATE ROLE copilot_reader LOGIN PASSWORD 'reader_demo';
GRANT CONNECT ON DATABASE sales_demo TO copilot_reader;
GRANT USAGE ON SCHEMA public TO copilot_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO copilot_reader;
ALTER ROLE copilot_reader SET default_transaction_read_only = on;
