"""Catalog identity, provenance, ingestion failure and sparse history contracts."""
import asyncio
from datetime import datetime, timedelta
import hashlib
import json
from urllib.parse import urlparse

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database import Base
from app.models import Item, Platform, PriceSnapshot
from app.services import catalog_service as catalog, price_fetcher as fetcher
from app.services.history_service import chart_series
from app.rag.corpus import load_corpus
from app.rag.retriever import HybridRetriever


@pytest.fixture
def db():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Item(id=1,item_name='Redline',market_hash_name='AK-47 | Redline (Field-Tested)'),
                         Platform(id=1,name='BUFF'),Platform(id=2,name='Steam')])
        session.commit()
        yield session
    engine.dispose()


@pytest.fixture(autouse=True)
def reset_providers(monkeypatch):
    monkeypatch.setattr(fetcher, '_COOLDOWNS', {})
    monkeypatch.setattr(fetcher, '_LAST_ATTEMPTS', {})
    monkeypatch.setattr(fetcher, '_refresh_lock', asyncio.Lock())


def test_full_snapshot_has_exact_identity_images_and_integrity():
    manifest=json.loads((catalog.DATA/'catalog-manifest.json').read_text())
    for file,digest in manifest['outputs'].items():
        assert hashlib.sha256((catalog.DATA/file).read_bytes()).hexdigest()==digest
    rows=list(catalog.catalog().values())
    assert len(rows)==manifest['market_count']==22607
    assert len({r['catalog_id'] for r in rows})==len(rows)
    assert all(r['market_hash_name'] and r['item_name'] and r['icon_url'] for r in rows)
    assert all(urlparse(r['icon_url']).hostname in {'community.fastly.steamstatic.com','community.akamai.steamstatic.com','steamcommunity-a.akamaihd.net'} for r in rows)
    entries=load_corpus(catalog.DATA/'knowledge.json')
    assert len(entries)==19180
    assert len({e.id for e in entries})==len(entries)
    assert all(e.sources and e.reviewed_at for e in entries)


def test_import_is_idempotent_preserves_history_and_does_not_guess_phase(db,monkeypatch):
    rows={r['catalog_id']:r for r in catalog.catalog().values() if r['market_hash_name']=='AK-47 | Redline (Field-Tested)' or r.get('phase')}
    # Two phases with one market identity must remain distinct and not absorb a legacy row.
    phase=next(r for r in rows.values() if r.get('phase'))
    db.add(Item(id=2,item_name='unmatched legacy',market_hash_name=phase['market_hash_name'],icon_url='wrong'))
    db.get(Item,1).item_name='AK-47 | 红线 (久经沙场)'
    db.add_all([PriceSnapshot(item_id=i,platform_id=1,snapshot_time=datetime.utcnow(),listing_price=50,price_kind='demo',source='seed') for i in [1,2]])
    db.commit()
    monkeypatch.setattr(catalog,'catalog',lambda:rows)
    first=catalog.import_market_catalog(db)
    second=catalog.import_market_catalog(db)
    assert first['added']>0 and second['added']==0
    assert db.get(Item,1).catalog_id and db.get(Item,1).icon_url.startswith('https://')
    assert not db.get(Item,2).catalog_active and db.get(Item,2).icon_url is None
    assert db.query(PriceSnapshot).count()==2  # no backfill and no deletion
    assert '相位' in catalog.catalog_metadata(next(i for i in db.query(Item) if i.catalog_id and rows[i.catalog_id].get('phase')))['quote_scope']


def test_catalog_filters_and_metrics_cover_all_pages(db):
    db.add_all([Item(id=i,item_name=f'红线 {i}',market_hash_name=f'AK-47 | Redline {i}',weapon_type='步枪') for i in range(2,8)])
    db.add_all([PriceSnapshot(item_id=i,platform_id=1,snapshot_time=datetime.utcnow(),listing_price=i*100,currency='CNY',price_kind='observed',source='buff_market') for i in range(2,8)])
    db.commit()
    first=catalog.market_page(db,q='AK47 Redline',category='步枪',sort='price-desc',limit=2)
    second=catalog.market_page(db,q='AK47 Redline',category='步枪',sort='price-desc',offset=2,limit=2)
    assert first['total']==second['total']==6
    assert first['metrics']['sample']==6 and first['metrics']['median']==450
    assert [i['id'] for i in first['items']]==[7,6]
    assert [i['id'] for i in second['items']]==[5,4]
    assert catalog.market_page(db,source='missing')['total']==1


@pytest.mark.parametrize('value,expected',[('¥ 1,234.50',1234.5),('￥100',100),('CNY 5.25',5.25),('$100',None),('€12,30',None),('¥0',None),('¥NaN',None)])
def test_steam_prices_never_silently_change_currency(value,expected):
    assert fetcher._parse_price(value)==expected


@pytest.mark.parametrize('status,payload,error',[(429,{},'rate_limited'),(403,{},'authorization_required'),(200,{'success':True,'lowest_price':'$12'},'no_quote'),(200,[],'network_or_response_error')])
def test_steam_transport_failures_are_explicit(status,payload,error):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(status,json=payload))) as client:
            return await fetcher._fetch_one(client,1,'name')
    assert asyncio.run(run())['error']==error


def test_live_buff_stores_one_verified_quote_then_uses_same_timestamp(db,monkeypatch):
    calls=[]
    def response(goods):
        calls.append(goods)
        return {'ok':True,'name':'AK-47 | Redline (Field-Tested)','sell_min_price':142.5,'buy_max_price':141,'sell_num':58}
    monkeypatch.setattr(fetcher,'fetch_buff_goods_info',response)
    first=asyncio.run(fetcher.refresh_item_prices(db,[1],live=True,providers=['BUFF']))
    row=db.query(PriceSnapshot).one(); stamp=row.snapshot_time
    second=asyncio.run(fetcher.refresh_item_prices(db,[1],live=True,providers=['BUFF']))
    assert first['fetched']==1 and second['cached']==1 and len(calls)==1
    assert db.query(PriceSnapshot).count()==1 and row.snapshot_time==stamp
    assert row.price_kind=='observed' and row.source_item_id=='33960'
    assert row.avg_price_24h is None and row.volume_24h is None


def test_wrong_currency_cache_and_identity_are_rejected(db,monkeypatch):
    db.add(PriceSnapshot(item_id=1,platform_id=1,snapshot_time=datetime.utcnow(),listing_price=1,currency='USD',price_kind='observed',source='buff_market',source_item_id='33960'))
    db.commit()
    monkeypatch.setattr(fetcher,'fetch_buff_goods_info',lambda _: {'ok':True,'name':'wrong','sell_min_price':100})
    result=asyncio.run(fetcher.refresh_item_prices(db,[1],live=True,providers=['BUFF']))
    assert result['cached']==0 and result['items'][0]['status']=='identity_mismatch'
    assert db.query(PriceSnapshot).count()==1


def test_rate_limit_cools_down_without_retries_or_fake_quotes(db,monkeypatch):
    calls=[]
    async def limited(*args):
        calls.append(1)
        return {'error':'rate_limited'}
    monkeypatch.setattr(fetcher,'_fetch_one',limited)
    first=asyncio.run(fetcher.refresh_item_prices(db,[1],live=True,providers=['Steam']))
    second=asyncio.run(fetcher.refresh_item_prices(db,[1],live=True,providers=['Steam']))
    assert first['failed']==1 and second['skipped']==1 and len(calls)==1
    assert db.query(PriceSnapshot).count()==0
    assert asyncio.run(fetcher.refresh_item_prices(db,list(range(6)),live=True))['status']=='error'


def test_observed_history_keeps_gaps_and_excludes_future_demo_and_other_currency(db):
    now=datetime.utcnow()
    for days,price,kind,currency in [(3,100,'observed','CNY'),(2,None,'observed','CNY'),(1,120,'observed','CNY'),(0,1,'demo','CNY'),(-1,300,'observed','CNY'),(0,10,'observed','USD')]:
        db.add(PriceSnapshot(item_id=1,platform_id=1,snapshot_time=now-timedelta(days=days),listing_price=price,price_kind=kind,currency=currency,source='buff_market'))
    db.commit()
    result=chart_series(db,db.get(Item,1),'BUFF',30,'observed')
    assert [p['price'] for p in result['points']]==[100,None,120]
    assert chart_series(db,db.get(Item,1),'Steam',30,'observed')['points']==[]
    count=db.query(PriceSnapshot).count()
    demo=chart_series(db,db.get(Item,1),'BUFF',30,'demo')
    assert demo==chart_series(db,db.get(Item,1),'BUFF',30,'demo')
    assert demo['kind']=='demo' and db.query(PriceSnapshot).count()==count


def test_keyword_retrieval_filters_full_corpus_and_rejects_nonsense():
    retriever=HybridRetriever(catalog.DATA/'knowledge.json',enable_faiss=False)
    for mode in ['bm25','lexical_rrf']:
        result=retriever.search('AK-47 | Redline',3,mode=mode,kind='catalog')
        assert result['results'] and all(r['kind']=='catalog' and r['sources'] for r in result['results'])
        assert 'faiss' not in result['meta']['active_retrievers']
        assert retriever.search('zzzzxxyyqqnotaword',3,mode=mode)['results']==[]
    page=retriever.search('',12,kind='guide',browse=True,offset=12)
    assert page['meta']['total']==70 and len(page['results'])==12
    assert retriever.statistics()['total']==19180


def test_candidate_map_exact_names_unique_ids_and_coverage():
    data = json.loads((catalog.DATA / 'buff-mappings.json').read_text())
    names = [row['market_hash_name'] for row in catalog.catalog().values()]
    ids = data['items']
    assert len(set(ids.values())) == len(ids) == 15269
    assert all(type(n) is int and n > 0 for n in ids.values())
    assert set(ids).issubset(names)
    assert sum(n in ids for n in names) == data['matched_specs'] == 17080
    assert ids['AK-47 | Redline (Field-Tested)'] == 33960


def test_batch_preserves_missing_positions_and_has_bounded_sql(db):
    from sqlalchemy import event
    from app.routers.items import batch, get_items, search
    db.add_all([Item(id=i, item_name=f'饰品 {i}') for i in range(2, 501)])
    db.get(Item, 1).item_name = 'AK-47 | 红线 (久经沙场)'
    db.commit()
    statements = []
    event.listen(db.get_bind(), 'before_cursor_execute', lambda *args: statements.append(1))
    assert len(get_items(500, db)) == 500
    assert len(statements) <= 3
    assert [i['id'] for i in search('红线 AK47', db)] == [1]
    assert [i['id'] for i in catalog.market_page(db, q='AK47 Redline')['items']] == [1]
    result = batch([2, 999, 1], db)
    assert result[1] is None and result[0]['id'] == 2
    assert result[2]['buff_mapped'] and result[2]['current_price'] is None


def test_coverage_metrics_and_weekly_change_never_mix_samples(db):
    from app.services.scoring import score_item
    now = datetime.utcnow()
    db.add_all([Item(id=i, item_name=f'name {i}') for i in range(2, 5)])
    for i, price, days, kind, key in [(1, 100, 0, 'observed', 'a'), (1, 1, 7, 'observed', 'b'),
                                      (2, 5, 0, 'demo', 'c'), (3, 22, 2, 'observed', 'd')]:
        db.add(PriceSnapshot(item_id=i, listing_price=price, snapshot_time=now-timedelta(days=days),
                             platform_id=1, price_kind=kind, source_item_id=key, source='test'))
    db.commit()
    page = catalog.market_page(db)
    assert page['metrics']['counts'] == dict(observed=1, demo=1, stale=1, unknown=0, missing=1)
    assert page['metrics']['median'] == 100 and page['metrics']['sample_kind'] == 'observed'
    assert page['items'][0]['return_7d'] is None and score_item(db, 1) is None
    assert catalog.market_page(db, source='demo')['metrics']['median'] == 5
    assert catalog.market_page(db, source='fresh')['total'] == 1
    assert catalog.market_page(db, source='stale')['items'][0]['id'] == 3
    db.add(PriceSnapshot(item_id=1, platform_id=1, listing_price=80, snapshot_time=now-timedelta(days=7),
                         source='test', source_item_id='a', price_kind='observed'))
    db.commit()
    assert catalog.market_page(db)['items'][0]['return_7d'] == .25
    assert score_item(db, 1) is not None


def test_empty_buff_response_is_not_a_success(db, monkeypatch):
    monkeypatch.setattr(fetcher, 'fetch_buff_goods_info', lambda _: dict(
        ok=True, name='AK-47 | Redline (Field-Tested)', sell_min_price=None, error=None))
    response = asyncio.run(fetcher.refresh_item_prices(db, [1], live=True, providers=['BUFF']))
    assert response['items'][0]['status'] == 'no_quote'
    assert response['failed'] == 1 and response['fetched'] == 0
    assert not db.query(PriceSnapshot).count()


def test_scheduler_rotates_including_on_errors_and_wraps(db, monkeypatch):
    db.add_all([Item(id=i, item_name=f'name {i}', market_hash_name=f'en{i}') for i in range(2, 9)])
    db.commit()
    calls = []
    async def collect(db, ids):
        calls.append(ids)
        return {'status': 'error'}
    monkeypatch.setattr(fetcher, 'refresh_item_prices', collect)
    monkeypatch.setattr(fetcher, '_schedule_cursor', 0)
    monkeypatch.setattr(fetcher.settings, 'DATA_MODE', 'live')
    for _ in range(3):
        asyncio.run(fetcher.refresh_scheduled_prices(db))
    assert calls == [[1, 2, 3, 4, 5], [6, 7, 8], [1, 2, 3, 4, 5]]


def test_pre_search_database_is_upgraded_once(db):
    from app.schema_updates import ensure_catalog_schema
    engine = db.get_bind()
    with engine.begin() as conn:
        conn.exec_driver_sql('ALTER TABLE items DROP COLUMN search_text')
    ensure_catalog_schema(engine)
    ensure_catalog_schema(engine)
    assert catalog.market_page(db, q="redline AK47")["total"] == 1
