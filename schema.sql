CREATE TABLE IF NOT EXISTS products (
    id serial PRIMARY KEY,
    sku varchar(30) UNIQUE NOT NULL,
    name varchar(100) NOT NULL,
    category varchar(50) NOT NULL,
    price numeric(12,2) NOT NULL CHECK (price >= 0),
    minimum integer NOT NULL CHECK (minimum >= 0)
);

-- Приход записываю со знаком плюс, расход со знаком минус.
CREATE TABLE IF NOT EXISTS movements (
    id serial PRIMARY KEY,
    product_id integer NOT NULL REFERENCES products(id),
    quantity integer NOT NULL CHECK (quantity <> 0),
    note varchar(200) NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS movements_product ON movements(product_id);

-- Представление можно читать как таблицу. Остаток пересчитывается при запросе.
CREATE OR REPLACE VIEW stock AS
SELECT p.*, COALESCE(SUM(m.quantity), 0) AS balance
FROM products p LEFT JOIN movements m ON p.id = m.product_id
GROUP BY p.id;
