-- Schéma de la base PricePulse (PostgreSQL)
-- raw       : copie fidèle des annonces collectées (JSON d'origine), une ligne par annonce et par lot
-- core      : données nettoyées de toutes les sources (amazon, ebay, walmart) ;
--             core.price_history garde chaque prix observé (historisation)
-- etl       : suivi des exécutions du pipeline et watermarks du chargement incrémental
-- analytics : vues d'analyse (voir views.sql)

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS etl;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS etl.pipeline_runs (
    run_id          BIGSERIAL PRIMARY KEY,
    batch_id        TEXT        NOT NULL UNIQUE,
    started_at      TIMESTAMPTZ NOT NULL,
    finished_at     TIMESTAMPTZ,
    status          TEXT        NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    files           TEXT,
    rows_extracted  INTEGER,
    rows_valid      INTEGER,
    rows_rejected   INTEGER,
    rows_loaded     INTEGER,
    watermark_from  TIMESTAMPTZ,
    watermark_to    TIMESTAMPTZ,
    message         TEXT
);

CREATE TABLE IF NOT EXISTS etl.watermarks (
    source             TEXT PRIMARY KEY,
    last_collected_at  TIMESTAMPTZ NOT NULL,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.listings (
    raw_id       BIGSERIAL PRIMARY KEY,
    batch_id     TEXT        NOT NULL,
    source       TEXT        NOT NULL,
    listing_id   TEXT,
    source_file  TEXT,
    collected_at TIMESTAMPTZ,
    payload      JSONB       NOT NULL,
    loaded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_raw_listings_batch ON raw.listings (batch_id);

CREATE TABLE IF NOT EXISTS core.products (
    source      TEXT        NOT NULL,
    listing_id  TEXT        NOT NULL,
    title       TEXT        NOT NULL,
    category    TEXT        NOT NULL,
    url         TEXT,
    image_url   TEXT,
    first_seen  TIMESTAMPTZ NOT NULL,
    last_seen   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (source, listing_id)
);
CREATE INDEX IF NOT EXISTS idx_products_category ON core.products (category);

CREATE TABLE IF NOT EXISTS core.price_history (
    source             TEXT           NOT NULL,
    listing_id         TEXT           NOT NULL,
    collected_at       TIMESTAMPTZ    NOT NULL,
    condition          TEXT           NOT NULL DEFAULT 'new'
                                      CHECK (condition IN ('new', 'used', 'refurbished', 'unknown')),
    price              NUMERIC(12, 2) NOT NULL CHECK (price > 0),
    shipping_cost      NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (shipping_cost >= 0),
    currency           CHAR(3)        NOT NULL,
    product_rating     NUMERIC(2, 1)  CHECK (product_rating BETWEEN 0 AND 5),
    reviews_count      INTEGER        NOT NULL DEFAULT 0,
    seller_rating      NUMERIC(5, 2)  CHECK (seller_rating BETWEEN 0 AND 100),
    bought_last_month  INTEGER,
    is_prime           BOOLEAN        NOT NULL DEFAULT FALSE,
    sponsored          BOOLEAN        NOT NULL DEFAULT FALSE,
    free_shipping      BOOLEAN        NOT NULL DEFAULT FALSE,
    search_term        TEXT,
    relevant           BOOLEAN,       -- annonce correspondant vraiment au produit recherché
    batch_id           TEXT           NOT NULL,
    PRIMARY KEY (source, listing_id, collected_at),
    FOREIGN KEY (source, listing_id) REFERENCES core.products (source, listing_id)
);
CREATE INDEX IF NOT EXISTS idx_price_history_collected ON core.price_history (collected_at);
-- colonne ajoutée en décembre 2026 (bases créées avant)
ALTER TABLE core.price_history ADD COLUMN IF NOT EXISTS relevant BOOLEAN;
CREATE INDEX IF NOT EXISTS idx_price_history_term ON core.price_history (search_term);

CREATE TABLE IF NOT EXISTS core.rejected_listings (
    batch_id     TEXT NOT NULL,
    source       TEXT NOT NULL,
    listing_id   TEXT,
    title        TEXT,
    price_text   TEXT,
    reason       TEXT NOT NULL,
    source_file  TEXT
);
