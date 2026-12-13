from fastapi import APIRouter, Depends, Query
from typing import Literal
from app.services.catalog_service import market_page, item_rows
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.item_service import search_items, list_items
from app.models import Item

router = APIRouter(prefix="/items", tags=["items"])


@router.get('/catalog')
def catalog_page(q: str = Query('',max_length=200), category: str = Query('',max_length=80),
                 exterior: str = Query('',max_length=80),
                 source: Literal['','observed','demo','legacy_unknown','missing','fresh','stale'] = '',
                 sort: Literal['default','price-asc','price-desc','recent'] = 'default',
                 offset: int = Query(0,ge=0,le=100000), limit: int = Query(24,ge=1,le=100),
                 db: Session = Depends(get_db)):
    return market_page(db,q,category,exterior,source,sort,offset,limit)


@router.get("")
def get_items(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    return item_rows(db, list_items(db, limit=limit))


@router.get("/search")
def search(q: str = "", db: Session = Depends(get_db)):
    items = search_items(db, q[:200], limit=12) if q else list_items(db, limit=12)
    return item_rows(db, items)


@router.get("/batch")
def batch(ids: list[int] = Query(..., min_length=1, max_length=200), db: Session = Depends(get_db)):
    """Return requested rows in input order. Keep missing IDs as null placeholders."""
    items = db.query(Item).filter(Item.id.in_(ids)).all()
    rows = {row['id']: row for row in item_rows(db, items)}
    return [rows.get(i) for i in ids]
