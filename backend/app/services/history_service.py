"""Observed snapshots and explicitly requested synthetic chart scenarios, never mixed."""
from datetime import datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
from app.models import PriceSnapshot, Platform
from app.services.market_data import valid_price


def chart_series(db, item, platform, days, kind):
    now=datetime.utcnow()
    if kind=='demo':
        # Fixed snapshot anchor: opening/reloading a chart does not fabricate a new observation.
        manifest=json.loads((Path(__file__).resolve().parents[2]/'data/catalog-manifest.json').read_text())
        anchor=datetime.fromisoformat(manifest['imported_at'])
        seed=int(hashlib.sha256((item.catalog_id or str(item.id)).encode()).hexdigest()[:8],16)
        step=timedelta(minutes=15) if days==1 else timedelta(hours=4) if days<=7 else timedelta(days=1)
        count=int(timedelta(days=days)/step)+1
        base=20+(seed%100000)/10
        start=anchor-timedelta(days=days)
        def price(stamp):
            t=(stamp-datetime(2025,1,1)).total_seconds()/86400
            return round(base*(1+.09*math.sin(t/13+seed%17)+.035*math.sin(t*1.7+seed%11)+.012*math.cos(t*7)),2)
        points=[{'time':(start+i*step).isoformat()+'Z','price':price(start+i*step),'volume':None}
                for i in range(count) if start+i*step<=now]
        return dict(points=points,kind='demo',source='synthetic_scenario_v1',platform=platform,
            currency='CNY',as_of=anchor.isoformat()+'Z',is_stale=now-anchor>timedelta(hours=24),
            interval='15分钟' if days==1 else '4小时' if days<=7 else '1天',
            note='确定性模拟场景，数值不代表此商品估值或真实历史；重新加载不会更新时间。')
    provider=db.query(Platform).filter(Platform.name==platform).first()
    rows=[]
    if provider:
        rows=db.query(PriceSnapshot).filter(PriceSnapshot.item_id==item.id,
            PriceSnapshot.platform_id==provider.id,PriceSnapshot.price_kind=='observed',
            PriceSnapshot.currency=='CNY',PriceSnapshot.snapshot_time>=now-timedelta(days=days),
            PriceSnapshot.snapshot_time<=now).order_by(PriceSnapshot.snapshot_time,PriceSnapshot.id).all()
    source=rows[-1].source if rows else None
    rows=[r for r in rows if r.source==source and r.source_item_id==rows[-1].source_item_id]
    # Daily last observation for long ranges, preserve invalid snapshots as gaps.
    if days>7:
        daily={}
        for row in rows: daily[row.snapshot_time.date()]=row
        rows=list(daily.values())
    points=[{'time':r.snapshot_time.isoformat()+'Z','price':r.listing_price if valid_price(r.listing_price) else None,
             'volume':r.volume_24h} for r in rows]
    return dict(points=points,kind='observed',source=source,platform=platform,currency='CNY',
        as_of=rows[-1].snapshot_time.isoformat()+'Z' if rows else None,
        is_stale=bool(rows and now-rows[-1].snapshot_time>timedelta(hours=24)),
        interval='每日最后快照' if days>7 else '实际采集时刻',
        note='仅展示已保存的真实快照。没有采集的时段不补点；报价变化不等于成交收益。')
