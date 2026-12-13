from sqlalchemy.orm import Session
from app.services.market_identity import search_terms
from app.models.item import Item


def search_items(db: Session, q: str, limit: int = 20) -> list[Item]:
    return (
        db.query(Item)
        .filter(Item.catalog_active.is_(True))
        .filter(*(Item.search_text.contains(term) for term in search_terms(q)))
        .order_by(Item.id)
        .limit(limit)
        .all()
    )


def get_item(db: Session, item_id: int) -> Item | None:
    return db.query(Item).filter(Item.id == item_id).first()


def list_items(db: Session, limit: int = 50) -> list[Item]:
    return db.query(Item).filter(Item.catalog_active.is_(True)).order_by(Item.id).limit(limit).all()
