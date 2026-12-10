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
