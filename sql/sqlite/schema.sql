-- Équivalent SQLite du schéma PostgreSQL, utilisé uniquement par les tests automatiques.
CREATE TABLE IF NOT EXISTS etl_pipeline_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL UNIQUE, started_at TEXT NOT NULL,
    finished_at TEXT, status TEXT NOT NULL, files TEXT, rows_extracted INTEGER, rows_valid INTEGER,
    rows_rejected INTEGER, rows_loaded INTEGER, watermark_from TEXT, watermark_to TEXT, message TEXT
);
CREATE TABLE IF NOT EXISTS etl_watermarks (
    source TEXT PRIMARY KEY, last_collected_at TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS raw_listings (
    raw_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL, source TEXT NOT NULL, listing_id TEXT,
    source_file TEXT, collected_at TEXT, payload TEXT NOT NULL, loaded_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS core_products (
    source TEXT NOT NULL, listing_id TEXT NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL, url TEXT,
    image_url TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, PRIMARY KEY (source, listing_id)
);
CREATE TABLE IF NOT EXISTS core_price_history (
    source TEXT NOT NULL, listing_id TEXT NOT NULL, collected_at TEXT NOT NULL,
    condition TEXT NOT NULL DEFAULT 'new' CHECK (condition IN ('new', 'used', 'refurbished', 'unknown')),
    price REAL NOT NULL CHECK (price > 0), shipping_cost REAL NOT NULL DEFAULT 0 CHECK (shipping_cost >= 0),
    currency TEXT NOT NULL, product_rating REAL CHECK (product_rating BETWEEN 0 AND 5), reviews_count INTEGER NOT NULL DEFAULT 0,
    seller_rating REAL CHECK (seller_rating BETWEEN 0 AND 100),
    bought_last_month INTEGER, is_prime INTEGER NOT NULL DEFAULT 0, sponsored INTEGER NOT NULL DEFAULT 0,
    free_shipping INTEGER NOT NULL DEFAULT 0, search_term TEXT, relevant INTEGER, batch_id TEXT NOT NULL,
    PRIMARY KEY (source, listing_id, collected_at),
    FOREIGN KEY (source, listing_id) REFERENCES core_products (source, listing_id)
);
CREATE TABLE IF NOT EXISTS core_rejected_listings (
    batch_id TEXT NOT NULL, source TEXT NOT NULL, listing_id TEXT, title TEXT, price_text TEXT, reason TEXT NOT NULL,
    source_file TEXT
);
