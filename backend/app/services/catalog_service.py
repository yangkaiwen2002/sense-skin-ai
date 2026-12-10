"""Exact item identity from the pinned catalog; quote-free import and paged browsing."""
from collections import defaultdict, Counter
from datetime import datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path
from statistics import median
import unicodedata
from sqlalchemy import select, func
from app.models import Item, Platform, PriceSnapshot
from app.services.market_data import valid_price
from data_sources.item_catalog import MARKET_NAMES

DATA = Path(__file__).resolve().parents[2] / 'data'


@lru_cache(maxsize=1)
def catalog():
    return {row['catalog_id']: row for row in
            (json.loads(line) for line in (DATA/'market-catalog.jsonl').read_text().splitlines())}


def catalog_metadata(item):
    row = catalog().get(item.catalog_id)
    if not row:
        return {'identity_status':'unverified', 'image_note':'旧样例尚未匹配目录，不展示猜测图片'}
    return {key:row.get(key) for key in ['catalog_id','skin_id','phase','paint_index','min_float','max_float']} | {
        'identity_status':'catalog_matched',
        'image_note':'目录示意图；不代表具体卖单的花纹、贴纸或刮痕',
        'quote_scope':'同名市场聚合，不区分相位' if row.get('phase') else '同规格市场报价'}


def import_market_catalog(db):
    rows = catalog()
    by_name, by_hash = defaultdict(list), defaultdict(list)
    for row in rows.values():
        by_name[row['item_name']].append(row)
        by_hash[row['market_hash_name']].append(row)
    existing = db.query(Item).all()
    known = {item.catalog_id for item in existing if item.catalog_id}
    seed_ids = {id for (id,) in db.query(PriceSnapshot.item_id).filter(PriceSnapshot.source=='seed').distinct()}
    observed_ids = {id for (id,) in db.query(PriceSnapshot.item_id).filter(PriceSnapshot.price_kind=='observed').distinct()}
    updated = excluded = 0
    for item in existing:
        if item.catalog_id:
            row = rows.get(item.catalog_id)
        else:
            matches = by_name.get(item.item_name, [])
            if not matches:
                matches = by_hash.get(MARKET_NAMES.get(item.item_name), [])
            # No fuzzy identity or arbitrary phase assignment.
            row = matches[0] if len(matches)==1 and matches[0]['catalog_id'] not in known else None
        if row:
            for key in ['item_name','weapon_type','skin_name','rarity','exterior','stattrak','souvenir',
                        'icon_url','catalog_id','market_hash_name']:
                setattr(item,key,row[key])
            item.catalog_active = True
            known.add(row['catalog_id']); updated += 1
        elif item.id in seed_ids and item.id not in observed_ids:
            item.catalog_active=False; item.icon_url=None; excluded += 1
    additions = [{k:r[k] for k in ['item_name','weapon_type','skin_name','rarity','exterior','stattrak',
                                  'souvenir','icon_url','catalog_id','market_hash_name']} | {'catalog_active':True}
                 for r in rows.values() if r['catalog_id'] not in known]
    if additions:
        db.execute(Item.__table__.insert(), additions)
    db.commit()
    return dict(added=len(additions), matched=updated, excluded_legacy=excluded, catalog_size=len(rows))


def latest_quote_map(db):
    now = datetime.utcnow()
    ranked = select(PriceSnapshot.id, func.row_number().over(
        partition_by=[PriceSnapshot.item_id, PriceSnapshot.platform_id],
        order_by=[PriceSnapshot.snapshot_time.desc(),PriceSnapshot.id.desc()]).label('rank')).where(
            PriceSnapshot.snapshot_time <= now).subquery()
    quotes = db.query(PriceSnapshot,Platform.name).join(ranked,ranked.c.id==PriceSnapshot.id).join(
        Platform,Platform.id==PriceSnapshot.platform_id).filter(ranked.c.rank==1).all()
    grouped=defaultdict(list)
    for quote, platform in quotes:
        if quote.currency=='CNY' and valid_price(quote.listing_price):
            grouped[quote.item_id].append((quote,platform))
    out={}
    for id, options in grouped.items():
        observed=[pair for pair in options if pair[0].price_kind=='observed']
        row, platform=min(observed or options, key=lambda pair:(now-pair[0].snapshot_time>timedelta(hours=24),pair[0].listing_price,pair[0].platform_id))
        out[id]=dict(current_price=row.listing_price,platform=platform,snapshot_time=row.snapshot_time,
                     source=row.source,price_kind=row.price_kind,is_stale=now-row.snapshot_time>timedelta(hours=24))
    return out


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC',text).casefold() if c.isalnum())


def market_page(db, q='', category='', exterior='', source='', sort='default', offset=0, limit=24):
    quotes=latest_quote_map(db)
    rows=db.execute(select(Item.id,Item.item_name,Item.weapon_type,Item.skin_name,Item.rarity,Item.exterior,
                           Item.stattrak,Item.souvenir,Item.icon_url,Item.catalog_id,Item.market_hash_name
                           ).where(Item.catalog_active.is_(True)).order_by(Item.id)).mappings().all()
    categories=sorted({r['weapon_type'] for r in rows if r['weapon_type']})
    exteriors=sorted({r['exterior'] for r in rows if r['exterior']})
    query=normalize(q)
    items=[]
    for row in rows:
        if query and query not in normalize(row['item_name']+' '+(row['market_hash_name'] or '')): continue
        if category and row['weapon_type']!=category: continue
        if exterior and row['exterior']!=exterior: continue
        quote=quotes.get(row['id'],{})
        if source and (quote.get('price_kind') or 'missing')!=source: continue
        items.append(dict(row) | quote)
    counts=Counter(); prices=[]; buckets=[0,0,0,0]
    for item in items:
        price=item.get('current_price')
        state=('missing' if not valid_price(price) else 'stale' if item.get('is_stale') else
               item.get('price_kind') if item.get('price_kind') in ('observed','demo') else 'unknown')
        counts[state]+=1
        if state in ('observed','demo'):
            prices.append(price); buckets[0 if price<100 else 1 if price<1000 else 2 if price<10000 else 3]+=1
    if sort.startswith('price-'):
        items.sort(key=lambda r:(r.get('current_price') is None, (r.get('current_price') or 0)*(-1 if sort=='price-desc' else 1),r['id']))
    # Otherwise preserve existing IDs so established favorites stay discoverable.
    return dict(items=items[offset:offset+limit],total=len(items),catalog_total=len(rows),offset=offset,limit=limit,
        categories=categories,exteriors=exteriors,
        metrics=dict(counts={key:counts[key] for key in ['observed','demo','stale','unknown','missing']},
            sample=len(prices),median=median(prices) if prices else None,min=min(prices) if prices else None,
            max=max(prices) if prices else None,buckets=[dict(label=label,count=count) for label,count in
                zip(['¥100 以下','¥100–1,000','¥1,000–10,000','¥10,000 以上'],buckets)]))
