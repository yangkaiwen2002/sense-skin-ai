from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from typing import Literal
from app.models import Item
from app.limiter import limiter
from app.services.price_fetcher import refresh_item_prices, provider_status
from app.services.history_service import chart_series
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.analytics import ItemOverview, PricePoint, EventAwareAnalysis
from app.services.analytics_service import get_item_overview, get_price_history
from app.services.event_service import get_event_aware_analysis

router = APIRouter(prefix="/items", tags=["analytics"])


class RefreshRequest(BaseModel):
    providers: list[Literal['Steam','BUFF']] = Field(default_factory=lambda:['Steam','BUFF'],min_length=1,max_length=2)


@router.get('/providers')
def providers():
    return provider_status()


@router.post('/{item_id}/refresh')
@limiter.limit('6/minute')
async def refresh_item(request: Request, item_id: int, body: RefreshRequest, db: Session=Depends(get_db)):
    item=db.get(Item,item_id)
    if not item or not item.catalog_active:
        raise HTTPException(404,'商品未找到或身份尚未匹配')
    return await refresh_item_prices(db,[item_id],live=True,providers=list(dict.fromkeys(body.providers)))


@router.get('/{item_id}/series')
def series(item_id: int, platform: Literal['Steam','BUFF','悠悠有品','IGXE']='BUFF',
           days: int=Query(30,ge=1,le=365), kind: Literal['observed','demo']='observed',
           db: Session=Depends(get_db)):
    item=db.get(Item,item_id)
    if not item: raise HTTPException(404,'商品未找到')
    return chart_series(db,item,platform,days,kind)


@router.get("/{item_id}/overview", response_model=ItemOverview)
def overview(item_id: int, db: Session = Depends(get_db)):
    result = get_item_overview(db, item_id)
    if not result:
        raise HTTPException(status_code=404, detail="Item not found")
    return result


@router.get("/{item_id}/history", response_model=list[PricePoint])
def history(
    item_id: int,
    platform: str | None = Query(None),
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
):
    return get_price_history(db, item_id, platform, days)


@router.get("/{item_id}/event-aware-analysis", response_model=EventAwareAnalysis)
def event_aware(item_id: int, db: Session = Depends(get_db)):
    return get_event_aware_analysis(db, item_id)
