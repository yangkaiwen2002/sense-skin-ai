"""Bounded real quote ingestion. Community endpoints have no availability SLA.

Never relabel fixtures, infer missing platforms, or backfill fabricated history.
"""
import asyncio
from datetime import datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path
import re
import time
import httpx
from sqlalchemy.orm import Session
from app.models import Item, Platform, PriceSnapshot
from app.config import settings
from data_sources.item_catalog import MARKET_NAMES
from data_sources.buff_client import fetch_buff_goods_info
from app.services.market_data import valid_price

_refresh_lock = asyncio.Lock()
_COOLDOWNS = {}
_LAST_ATTEMPTS = {}
_CACHE_MINUTES = 10
_MAX_BATCH = 5
_schedule_cursor = 0
_MAPPING_PATH = Path(__file__).resolve().parents[2]/'data/buff-mappings.json'


@lru_cache(maxsize=1)
def _public_ids():
    return json.loads(_MAPPING_PATH.read_text())['items']


def buff_mappings():
    return _public_ids() | settings.BUFF_GOODS_IDS if settings.BUFF_GOODS_IDS else _public_ids()


def provider_status():
    return {'cache_minutes':_CACHE_MINUTES, 'max_batch':_MAX_BATCH,
            'providers':[
                {'id':'Steam','state':'public_endpoint','detail':'公开社区市场端点；非有 SLA 的正式价格 API。人民币钱包挂牌价。','last_attempt':_LAST_ATTEMPTS.get('Steam')},
                {'id':'BUFF','state':'configured' if settings.BUFF_COOKIE else 'public_detail',
                 'mapped_items':len(buff_mappings()),'detail':'已映射商品可读取公开详情；搜索需要有效授权。每次入库复核正式名称。','last_attempt':_LAST_ATTEMPTS.get('BUFF')},
                {'id':'悠悠有品','state':'requires_authorization',
                 'detail':'开放平台需开发者审核与授权，尚未接入真实报价或租金。',
                 'url':'https://youpin898.com/openPlatform/reviewPage'}]}


def _parse_price(s):
    if not isinstance(s,str): return None
    # currency=23 + country=CN: refuse unexpected currency/locales instead of
    # quietly interpreting $/EUR or decimal commas as CNY.
    if not re.search(r'(¥|￥|CNY|RMB)',s,re.I): return None
    cleaned=re.sub(r'(?:CNY|RMB|¥|￥|\s)','',s,flags=re.I)
    if not re.fullmatch(r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?',cleaned): return None
    value=float(cleaned.replace(',',''))
    return value if valid_price(value) else None


def _parse_volume(s):
    if not isinstance(s,str) or not re.fullmatch(r'\d+(?:,\d{3})*',s): return None
    return int(s.replace(',',''))


async def _fetch_one(client, item_id, hash_name):
    try:
        response=await client.get('https://steamcommunity.com/market/priceoverview/',
            params={'country':'CN','currency':'23','appid':'730','market_hash_name':hash_name},timeout=12)
        if response.status_code==429: return {'error':'rate_limited'}
        if response.status_code in (401,403): return {'error':'authorization_required'}
        if response.status_code!=200: return {'error':'upstream_unavailable'}
        data=response.json()
        price=_parse_price(data.get('lowest_price'))
        if not data.get('success') or price is None: return {'error':'no_quote'}
        return {'item_id':item_id,'price':price,'volume':_parse_volume(data.get('volume')),
                'median':_parse_price(data.get('median_price'))}
    except (httpx.HTTPError,ValueError,TypeError,AttributeError):
        return {'error':'network_or_response_error'}


async def refresh_scheduled_prices(db):
    """Cycle through active catalog rows in bounded batches, including after errors."""
    global _schedule_cursor
    if settings.DATA_MODE != 'live':
        return await refresh_all_prices(db)
    eligible = db.query(Item.id).filter(Item.catalog_active.is_(True),
                                        Item.market_hash_name.isnot(None)).order_by(Item.id)
    rows = eligible.filter(Item.id > _schedule_cursor).limit(_MAX_BATCH).all()
    if not rows:
        rows = eligible.limit(_MAX_BATCH).all()
    if not rows:
        return {'status': 'error', 'message': '尚未导入市场目录'}
    result = await refresh_item_prices(db, [row.id for row in rows])
    if result['status'] != 'busy':
        _schedule_cursor = rows[-1].id
    return result


async def refresh_all_prices(db):
    """Compatibility route, bounded to at most five mapped items per request."""
    return await refresh_item_prices(db, None)


async def refresh_item_prices(db: Session, item_ids, *, live=False, providers=None):
    if _refresh_lock.locked():
        return {'status':'busy','message':'行情刷新已在进行中'}
    async with _refresh_lock:
        try:
            return await _refresh(db,item_ids,live=live,providers=providers)
        except BaseException:
            db.rollback()
            raise


async def _refresh(db, item_ids=None, *, live=False, providers=None):
    if settings.DATA_MODE=='mock' and not live:
        from app.services.demo_data import refresh_mock
        return refresh_mock(db,item_ids)
    if item_ids is not None and len(item_ids)>_MAX_BATCH:
        return {'status':'error','message':f'每次最多采集 {_MAX_BATCH} 件饰品'}
    query=db.query(Item).filter(Item.catalog_active.is_(True)).order_by(Item.id)
    if item_ids is not None: query=query.filter(Item.id.in_(item_ids))
    items=query.limit(_MAX_BATCH).all()
    if not items: return {'status':'error','message':'没有可采集的商品'}
    selected=providers or ['Steam','BUFF']
    platforms={p.name:p for p in db.query(Platform).all()}
    for name in selected:
        if name not in platforms:
            p=Platform(name=name,supports_rental=False);db.add(p);db.flush();platforms[name]=p
    pending = []
    fetched=failed=skipped=cached=0
    details=[]
    mappings=buff_mappings()
    # Honor explicit environment proxy configuration; never log credential values.
    async with httpx.AsyncClient(follow_redirects=False) as client:
        for item in items:
            name=item.market_hash_name or MARKET_NAMES.get(item.item_name)
            if not name:
                skipped+=1;details.append({'id':item.id,'source':'catalog','status':'unmapped_identity'});continue
            for provider in selected:
                now=datetime.utcnow()
                expected_source = 'steam_market' if provider=='Steam' else 'buff_market'
                expected_identity = name if provider=='Steam' else str(mappings.get(name, ''))
                recent=db.query(PriceSnapshot).filter(PriceSnapshot.item_id==item.id,
                    PriceSnapshot.platform_id==platforms[provider].id,PriceSnapshot.price_kind=='observed',
                    PriceSnapshot.currency=='CNY', PriceSnapshot.source==expected_source,
                    PriceSnapshot.source_item_id==expected_identity,
                    PriceSnapshot.snapshot_time>=now-timedelta(minutes=_CACHE_MINUTES),
                    PriceSnapshot.snapshot_time<=now).order_by(PriceSnapshot.snapshot_time.desc()).first()
                if recent and valid_price(recent.listing_price):
                    cached+=1;details.append({'id':item.id,'source':provider,'status':'cached','snapshot_time':recent.snapshot_time.isoformat()+'Z'});continue
                if _COOLDOWNS.get(provider,0)>time.monotonic():
                    skipped+=1;details.append({'id':item.id,'source':provider,'status':'rate_limited'});continue
                if provider=='BUFF' and name not in mappings:
                    if providers is None:
                        continue
                    skipped+=1;details.append({'id':item.id,'source':provider,'status':'unmapped_identity'});continue
                if provider=='Steam':
                    result=await _fetch_one(client,item.id,name)
                    error=(result or {}).get('error') or 'fetch_failed'
                    price=(result or {}).get('price')
                    if valid_price(price):
                        pending.append(PriceSnapshot(item_id=item.id,platform_id=platforms[provider].id,
                            snapshot_time=datetime.utcnow(),listing_price=price,
                            volume_24h=result.get('volume'),currency='CNY',source='steam_market',
                            price_kind='observed',source_item_id=name))
                        error=None
                else:
                    try: result=await asyncio.to_thread(fetch_buff_goods_info,mappings[name])
                    except Exception: result={'ok':False,'error':'network_or_response_error'}
                    price=result.get('sell_min_price')
                    error='identity_mismatch' if result.get('ok') and result.get('name')!=name else (result.get('error') or 'no_quote')
                    if result.get('ok') and result.get('name')==name and valid_price(price):
                        bid=result.get('buy_max_price');bid=bid if valid_price(bid) else None
                        depth=result.get('sell_num');depth=depth if type(depth) is int and depth>=0 else None
                        pending.append(PriceSnapshot(item_id=item.id,platform_id=platforms[provider].id,
                            snapshot_time=datetime.utcnow(),listing_price=price,buy_order_price=bid,
                            spread=round(price-bid,2) if bid is not None else None,liquidity_depth=depth,
                            currency='CNY',source='buff_market',price_kind='observed',source_item_id=str(mappings[name])))
                        error=None
                    if error=='http_429': error='rate_limited'
                    if error in ('Login Required','http_401','http_403'): error='authorization_required'
                status=error or 'ok'
                if error: failed+=1
                else: fetched+=1
                if error=='rate_limited': _COOLDOWNS[provider]=time.monotonic()+900
                _LAST_ATTEMPTS[provider]={'status':status,'checked_at':datetime.utcnow().isoformat()+'Z'}
                details.append({'id':item.id,'source':provider,'status':status})
                # Small bounded batches, no concurrent fan-out or retry storm.
                if item is not items[-1]: await asyncio.sleep(3)
    # Defer inserts until all network I/O has finished, avoiding autoflush
    # of the first quote (and the SQLite writer lock) during the next fetch.
    db.add_all(pending)
    db.commit()
    status='success' if (fetched or cached) and not (failed or skipped) else 'partial' if fetched or cached else 'error'
    return {'status':status,'fetched':fetched,'failed':failed,'skipped':skipped,'cached':cached,
            'items':details,'batch_limit':_MAX_BATCH,'data_mode':'live',
            'message':f'真实采集 {fetched} 条，复用缓存 {cached} 条，失败 {failed} 项，未映射或限流 {skipped} 项。历史不足时不补造曲线。'}
