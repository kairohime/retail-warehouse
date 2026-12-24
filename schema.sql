CREATE TABLE IF NOT EXISTS users (
    id serial PRIMARY KEY,
    username varchar(32) UNIQUE NOT NULL,
    password_hash text NOT NULL,
    is_admin boolean NOT NULL DEFAULT false,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'blocked')),
    session_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE SEQUENCE IF NOT EXISTS sku_seq START 100001;

CREATE TABLE IF NOT EXISTS products (
    id serial PRIMARY KEY,
    sku varchar(30) UNIQUE NOT NULL,
    name varchar(100) NOT NULL,
    category varchar(50) NOT NULL,
    price numeric(12,2) NOT NULL CHECK (price >= 0),
    minimum integer NOT NULL CHECK (minimum >= 0)
);

ALTER TABLE products ALTER COLUMN sku SET DEFAULT nextval('sku_seq')::text;

-- Положительное количество означает приход, отрицательное — расход.
CREATE TABLE IF NOT EXISTS movements (
    id serial PRIMARY KEY,
    product_id integer NOT NULL REFERENCES products(id),
    quantity integer NOT NULL CHECK (quantity <> 0),
    note varchar(200) NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE movements ADD COLUMN IF NOT EXISTS user_id integer REFERENCES users(id);
CREATE INDEX IF NOT EXISTS movements_product ON movements(product_id);

CREATE OR REPLACE VIEW stock AS
SELECT p.*, COALESCE(SUM(m.quantity), 0) AS balance
FROM products p LEFT JOIN movements m ON p.id = m.product_id
GROUP BY p.id;
