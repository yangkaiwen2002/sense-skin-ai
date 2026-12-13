"""Exact item identity from the pinned catalog; quote-free import and paged browsing."""
from collections import defaultdict, Counter
from datetime import datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path
from statistics import median
from app.services.market_identity import search_text, search_terms
from app.services.price_fetcher import buff_mappings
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
        for row in additions:
            row['search_text'] = search_text(row['item_name'], row['market_hash_name'], row['weapon_type'], row['skin_name'])
        db.execute(Item.__table__.insert(), additions)
    db.commit()
    return dict(added=len(additions), matched=updated, excluded_legacy=excluded, catalog_size=len(rows))


def latest_quote_map(db, item_ids=None, now=None):
    now = now or datetime.utcnow()
    if item_ids is not None and not item_ids:
        return {}
    filters = [PriceSnapshot.snapshot_time <= now]
    if item_ids is not None:
        filters.append(PriceSnapshot.item_id.in_(item_ids))
    ranked = select(PriceSnapshot.id, func.row_number().over(
        partition_by=[PriceSnapshot.item_id, PriceSnapshot.platform_id],
        order_by=[PriceSnapshot.snapshot_time.desc(),PriceSnapshot.id.desc()]).label('rank')).where(
            *filters).subquery()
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
        out[id]=dict(platform_id=row.platform_id, source_item_id=row.source_item_id, current_price=row.listing_price,platform=platform,snapshot_time=row.snapshot_time,
                     source=row.source,price_kind=row.price_kind,is_stale=now-row.snapshot_time>timedelta(hours=24))
    return out


def _returns(db, quotes, ids, now):
    """Last quote on the UTC baseline day, for the same venue and source only."""
    start = datetime.combine(now.date() - timedelta(days=7), datetime.min.time())
    eligible = [i for i in ids if i in quotes and quotes[i]['snapshot_time'].date() == now.date()
                and quotes[i]['price_kind'] in ('demo', 'observed')]
    if not eligible:
        return {}
    rows = db.query(PriceSnapshot).filter(
        PriceSnapshot.item_id.in_(eligible), PriceSnapshot.currency == 'CNY',
        PriceSnapshot.snapshot_time >= start, PriceSnapshot.snapshot_time < start + timedelta(days=1)
    ).order_by(PriceSnapshot.snapshot_time, PriceSnapshot.id)
    changes = {}
    for row in rows:
        quote = quotes[row.item_id]
        if all(getattr(row, k) == quote[k] for k in ('platform_id', 'source', 'price_kind', 'source_item_id')):
            changes[row.item_id] = (round(quote['current_price'] / row.listing_price - 1, 4)
                                    if valid_price(row.listing_price) else None)
    return changes


def item_rows(db, items, quotes=None, now=None):
    """The same best quote and empty fields on catalog, search and watchlist."""
    now = now or datetime.utcnow()
    ids = [item.id for item in items]
    if quotes is None:
        quotes = latest_quote_map(db, ids, now)
    returns = _returns(db, quotes, ids, now)
    mappings = buff_mappings()
    rows = []
    for item in items:
        row = {k: getattr(item, k) for k in ('id', 'item_name', 'weapon_type', 'skin_name', 'rarity',
               'exterior', 'stattrak', 'souvenir', 'icon_url', 'catalog_id', 'market_hash_name')}
        quote = quotes.get(item.id, {})
        row.update({key: quote.get(key) for key in ('current_price', 'platform', 'snapshot_time', 'source', 'price_kind')})
        name = item.market_hash_name or MARKET_NAMES.get(item.item_name)
        row.update(is_stale=quote.get('is_stale', False), buff_mapped=name in mappings,
                   return_7d=returns.get(item.id))
        rows.append(row)
    return rows


def _metrics(ids, quotes):
    counts = Counter()
    samples = defaultdict(list)
    for item_id in ids:
        quote = quotes.get(item_id)
        if not quote:
            counts['missing'] += 1
            continue
        kind = quote['price_kind']
        state = 'stale' if quote['is_stale'] else kind if kind in ('observed', 'demo') else 'unknown'
        counts[state] += 1
        if state in ('observed', 'demo'):
            samples[state].append(quote['current_price'])
    # Never pool fixture values and live samples into a single distribution.
    prices = samples['observed'] or samples['demo']
    buckets = [0, 0, 0, 0]
    for price in prices:
        buckets[0 if price < 100 else 1 if price < 1000 else 2 if price < 10000 else 3] += 1
    return dict(counts={key: counts[key] for key in ['observed','demo','stale','unknown','missing']},
                sample_kind='observed' if samples['observed'] else 'demo' if prices else None,
                sample=len(prices), median=median(prices) if prices else None,
                min=min(prices, default=None), max=max(prices, default=None),
                buckets=[dict(label=label, count=count) for label, count in
                         zip(['¥100 以下','¥100–1,000','¥1,000–10,000','¥10,000 以上'], buckets)])


def market_page(db, q='', category='', exterior='', source='', sort='default', offset=0, limit=24):
    now = datetime.utcnow()
    active = Item.catalog_active.is_(True)
    facets = db.execute(select(Item.weapon_type, Item.exterior, func.count())
                        .where(active).group_by(Item.weapon_type, Item.exterior)).all()
    filters = [active, *(Item.search_text.contains(term) for term in search_terms(q))]
    if category:
        filters.append(Item.weapon_type == category)
    if exterior:
        filters.append(Item.exterior == exterior)
    # Only transfer integer IDs for global statistics and ordering. Materialize
    # full rows (including the long image URLs) for the requested page only.
    ids = db.connection().execute(select(Item.id).where(*filters).order_by(Item.id)).scalars().all()
    quotes = latest_quote_map(db, ids if len(ids) <= 500 else None, now)
    if source == 'fresh':
        ids = [i for i in ids if i in quotes and not quotes[i]['is_stale'] and quotes[i]['price_kind'] == 'observed']
    elif source == 'stale':
        ids = [i for i in ids if i in quotes and quotes[i]['is_stale']]
    elif source:
        ids = [i for i in ids if quotes.get(i, {}).get('price_kind', 'missing') == source]
    if sort.startswith('price-'):
        sign = -1 if sort == 'price-desc' else 1
        ids.sort(key=lambda i: (i not in quotes, sign * quotes[i]['current_price'] if i in quotes else 0))
    elif sort == 'recent':
        ids.sort(key=lambda i: quotes[i]['snapshot_time'] if i in quotes else datetime.min, reverse=True)
    page = ids[offset:offset + limit]
    items = {item.id: item for item in db.query(Item).filter(Item.id.in_(page))} if page else {}
    return dict(items=item_rows(db, [items[i] for i in page if i in items], quotes, now),
                total=len(ids), catalog_total=sum(row[2] for row in facets), offset=offset, limit=limit,
                categories=sorted({row[0] for row in facets if row[0]}),
                exteriors=sorted({row[1] for row in facets if row[1]}), metrics=_metrics(ids, quotes))
