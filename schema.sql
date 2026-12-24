CREATE TABLE IF NOT EXISTS users (
    id serial PRIMARY KEY,
    username varchar(32) UNIQUE NOT NULL,
    password_hash text NOT NULL,
    is_admin boolean NOT NULL DEFAULT false,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'blocked')),
    session_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE users ADD COLUMN IF NOT EXISTS display_name varchar(60);
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar bytea;
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_full bytea;
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password boolean NOT NULL DEFAULT false;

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
ALTER TABLE products ADD COLUMN IF NOT EXISTS archived_at timestamptz;

-- Положительное количество означает приход, отрицательное — расход.
CREATE TABLE IF NOT EXISTS movements (
    id serial PRIMARY KEY,
    product_id integer NOT NULL REFERENCES products(id),
    quantity integer NOT NULL CHECK (quantity <> 0),
    note varchar(200) NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE movements ADD COLUMN IF NOT EXISTS user_id integer REFERENCES users(id);
-- Отличаем движения удалённых сотрудников от старых записей без автора.
ALTER TABLE movements ADD COLUMN IF NOT EXISTS author_deleted boolean NOT NULL DEFAULT false;
ALTER TABLE movements ADD COLUMN IF NOT EXISTS product_name varchar(100);
ALTER TABLE movements ADD COLUMN IF NOT EXISTS balance_before bigint;
CREATE INDEX IF NOT EXISTS movements_product ON movements(product_id);
CREATE INDEX IF NOT EXISTS movements_author ON movements(user_id, created_at);

CREATE TABLE IF NOT EXISTS product_changes (
    id serial PRIMARY KEY,
    user_id integer REFERENCES users(id),
    product_id integer NOT NULL REFERENCES products(id),
    product_name varchar(100) NOT NULL,
    kind text NOT NULL,
    details text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE product_changes ALTER COLUMN user_id DROP NOT NULL;
ALTER TABLE product_changes DROP CONSTRAINT IF EXISTS product_changes_kind_check;
ALTER TABLE product_changes ADD CONSTRAINT product_changes_kind_check
    CHECK (kind IN ('create', 'edit', 'delete', 'restore'));
CREATE INDEX IF NOT EXISTS changes_author ON product_changes(user_id, created_at);

-- Движения уже хранятся в журнале склада, поэтому повторно их не записываем.
CREATE OR REPLACE VIEW warehouse_activity AS
SELECT m.id, m.user_id, m.created_at, p.sku, COALESCE(m.product_name, p.name) AS name,
       CASE WHEN m.quantity > 0 THEN 'in' ELSE 'out' END AS kind,
       m.quantity, m.balance_before, m.note, NULL::text[] AS details
FROM movements m JOIN products p ON p.id = m.product_id
WHERE m.user_id IS NOT NULL OR m.author_deleted
UNION ALL
SELECT c.id, c.user_id, c.created_at, p.sku, c.product_name, c.kind,
       NULL, NULL, NULL, c.details
FROM product_changes c JOIN products p ON p.id = c.product_id;

CREATE OR REPLACE VIEW all_stock AS
SELECT p.*, COALESCE(SUM(m.quantity), 0) AS balance
FROM products p LEFT JOIN movements m ON p.id = m.product_id
GROUP BY p.id;

CREATE OR REPLACE VIEW stock AS
SELECT id, sku, name, category, price, minimum, balance
FROM all_stock WHERE archived_at IS NULL;
