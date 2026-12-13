"""Additive upgrade for pre-provenance SQLite databases. No history is relabeled.

Run once during single-process startup. Larger deployments should move this
upgrade into their migration runner before starting multiple workers.
"""
from sqlalchemy import inspect, text


def ensure_price_provenance(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("price_snapshots")}
    additions = {
        "source": "VARCHAR NOT NULL DEFAULT 'unknown'",
        "price_kind": "VARCHAR NOT NULL DEFAULT 'legacy_unknown'",
        "source_item_id": "VARCHAR",
    }
    with engine.begin() as conn:
        for name, definition in additions.items():
            if name not in columns:
                conn.execute(text(f"ALTER TABLE price_snapshots ADD COLUMN {name} {definition}"))


def ensure_workspace_schema(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("research_sessions")}
    if "archived" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE research_sessions ADD COLUMN archived BOOLEAN NOT NULL DEFAULT 0"))


def ensure_catalog_schema(engine):
    columns = {c['name'] for c in inspect(engine).get_columns('items')}
    with engine.begin() as conn:
        for name, definition in {'search_text':'VARCHAR', 'catalog_id':'VARCHAR', 'market_hash_name':'VARCHAR',
                                 'catalog_active':'BOOLEAN NOT NULL DEFAULT 1'}.items():
            if name not in columns:
                conn.execute(text(f'ALTER TABLE items ADD COLUMN {name} {definition}'))
        from app.services.market_identity import search_text
        missing = conn.execute(text("SELECT id, item_name, market_hash_name, weapon_type, skin_name "
                                    "FROM items WHERE search_text IS NULL")).all()
        if missing:
            conn.execute(text("UPDATE items SET search_text=:value WHERE id=:id"),
                         [{"id": row.id, "value": search_text(*row[1:])} for row in missing])
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_items_facets ON items(catalog_active, weapon_type, exterior)'))
        conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ix_items_catalog_id ON items(catalog_id)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_snapshots_item_platform_time ON price_snapshots(item_id, platform_id, snapshot_time)'))
