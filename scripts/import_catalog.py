#!/usr/bin/env python3
"""Import a pinned public CSGO-API snapshot. No prices, prose, or images downloaded.

Keeps one knowledge entry per base item (not per wear); market entries retain
exact wear, StatTrak, souvenir and phase identity. Run explicitly, never at boot.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TYPES = {
    'skins': '皮肤图鉴', 'stickers': '印花图鉴', 'collections': '收藏品图鉴',
    'crates': '容器图鉴', 'agents': '探员图鉴', 'patches': '布章图鉴',
    'graffiti': '涂鸦图鉴', 'music_kits': '音乐盒图鉴', 'keychains': '挂件图鉴',
    'collectibles': '收藏道具', 'keys': '钥匙图鉴', 'base_weapons': '原版武器',
    'highlights': '纪念挂件', 'tools': '工具图鉴', 'pets': '宠物图鉴',
}
PIN = '2e0a0ccb7f92aeb227d618b6648e983b6defc4cd'


def stable_id(key):
    # Within JS safe integer range, stable across insertions/reordering.
    return 10000 + int(hashlib.sha256(key.encode()).hexdigest()[:12], 16)


def names(value):
    if isinstance(value, dict):
        return str(value.get('name') or '')
    if isinstance(value, list):
        return '、'.join(str(v.get('name') or '') for v in value if isinstance(v, dict))
    return str(value) if value is not None else ''


def knowledge_row(kind, en, zh, as_of):
    title = zh['name']
    phase = en.get('phase')
    if phase:
        title += f' · {phase}'
    parts = [f"中文名称：{zh['name']}。英文名称：{en['name']}。"]
    fields = [('weapon','武器'), ('rarity','稀有度'), ('collections','收藏品'),
              ('crates','关联容器'), ('team','阵营'), ('tournament','赛事'),
              ('effect','效果'), ('type','类型'), ('phase','相位'), ('paint_index','涂装编号')]
    for field, label in fields:
        value = names(zh.get(field)) or names(en.get(field))
        if value:
            parts.append(f'{label}：{value}。')
    if kind == 'skins':
        parts.append(f"磨损值范围：{en.get('min_float')}–{en.get('max_float')}；可用外观：{names(zh.get('wears'))}。")
        parts.append(f"StatTrak 版本：{'有' if en.get('stattrak') else '无'}；纪念品版本：{'有' if en.get('souvenir') else '无'}。")
    # Relationships are factual records, not copied flavor descriptions.
    for key, label in [('contains','收录物品'), ('contains_rare','特殊物品')]:
        items = zh.get(key) or []
        if items:
            parts.append(f'{label}（{len(items)} 项）：{names(items)}。')
    aliases = [en['name'], zh['name']]
    for field in ['weapon','pattern','collections','tournament']:
        value = names(en.get(field))
        if value:
            aliases.append(value)
    return dict(id=stable_id(en['id']), title=title, category=TYPES[kind],
                content=''.join(parts), aliases=aliases, kind='catalog',
                source_ids=[f'catalog-{kind}'], source_type='community',
                evidence_status='snapshot', reviewed_at=as_of, review_after_days=90,
                source_record_id=en['id'])


def market_row(en, zh):
    phase = en.get('phase')
    name = zh['name'] + (f' · {phase}' if phase else '')
    return dict(catalog_id=en['id'], skin_id=en['skin_id'], item_name=name,
                market_hash_name=en['market_hash_name'], icon_url=en['image'],
                weapon_type=names(zh.get('category')), skin_name=names(zh.get('pattern')),
                rarity=names(zh.get('rarity')), exterior=names(zh.get('wear')),
                stattrak=bool(en.get('stattrak')), souvenir=bool(en.get('souvenir')),
                phase=phase, paint_index=en.get('paint_index'),
                min_float=en.get('min_float'), max_float=en.get('max_float'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', default=PIN)
    parser.add_argument('--as-of', default=date.today().isoformat())
    parser.add_argument('--cache', type=Path, default=ROOT / '.runtime/catalog-cache')
    args = parser.parse_args()
    if not re.fullmatch('[0-9a-f]{40}', args.revision):
        parser.error('revision must be an immutable 40-character commit SHA')
    date.fromisoformat(args.as_of)
    cache = args.cache / args.revision
    cache.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f'https://raw.githubusercontent.com/ByMykel/CSGO-API/{args.revision}'
    manifests = []

    def fetch(pair):
        lang, kind = pair
        filename = f'{lang}-{kind}.json'
        path = cache / filename
        url = f'{base}/public/api/{lang}/{kind}.json'
        raw = path.read_bytes() if path.exists() else None
        if raw is None:
            with opener.open(url, timeout=60) as response:
                raw = response.read(80_000_001)
            if len(raw) > 80_000_000:
                raise ValueError('catalog response exceeds limit')
            # Validate before caching (a timeout/error can never replace a snapshot).
            json.loads(raw)
            path.write_bytes(raw)
        rows = json.loads(raw)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f'empty or malformed {filename}')
        if len({r['id'] for r in rows}) != len(rows):
            raise ValueError(f'duplicate source IDs: {filename}')
        return pair, rows, dict(url=url, sha256=hashlib.sha256(raw).hexdigest(), count=len(rows))

    kinds = [*TYPES, 'skins_not_grouped']
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(fetch, [(lang, kind) for kind in kinds for lang in ['en','zh-CN']]))
    raw_data = {}
    for (lang, kind), rows, provenance in fetched:
        raw_data[(lang, kind)] = rows
        manifests.append(provenance)
    entries, market, sources = [], [], []
    for kind in kinds:
        zh = {r['id']: r for r in raw_data[('zh-CN', kind)]}
        for row in raw_data[('en', kind)]:
            if row['id'] not in zh:
                raise ValueError(f'missing translation: {row["id"]}')
            if kind == 'skins_not_grouped':
                if not row.get('market_hash_name') or not re.match(r'^https://(?:community\.[a-z]+\.steamstatic\.com|cdn\.steamstatic\.com)/', row.get('image', '')):
                    raise ValueError(f'missing identity/image: {row["id"]}')
                market.append(market_row(row, zh[row['id']]))
            else:
                entries.append(knowledge_row(kind, row, zh[row['id']], args.as_of))
        sources.append(dict(id=f'catalog-{kind}', title=f'CSGO-API / {kind}',
            publisher='ByMykel · 非 Valve 官方', source_type='community',
            url=f'{base}/public/api/en/{kind}.json', checked_at=args.as_of,
            revision=args.revision, license='MIT', note='社区解析的游戏目录快照；不是行情或掉落概率。'))
    if len({r['id'] for r in entries}) != len(entries):
        raise ValueError('knowledge ID collision')
    entries.sort(key=lambda r:r['id'])
    market.sort(key=lambda r:r['catalog_id'])
    output = ROOT / 'backend/data'
    files = {
        'knowledge-catalog.jsonl': ''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in entries),
        'market-catalog.jsonl': ''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in market),
        'catalog-sources.json': json.dumps(sources,ensure_ascii=False,indent=2)+'\n',
    }
    manifest = dict(revision=args.revision, imported_at=args.as_of,
        knowledge_count=len(entries), market_count=len(market),
        skin_count=len(raw_data[('en','skins')]), inputs=manifests,
        outputs={name:hashlib.sha256(text.encode()).hexdigest() for name,text in files.items()},
        excluded=['flavor descriptions','images (URLs only)','prices','duplicate sticker slabs','per-wear knowledge duplicates'])
    for name, text in files.items():
        temp=output / (name+'.tmp'); temp.write_text(text); temp.replace(output/name)
    (output/'catalog-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    license_path = ROOT/'docs/licenses/CSGO-API.txt'
    license_path.parent.mkdir(parents=True,exist_ok=True)
    with opener.open(base+'/LICENSE',timeout=30) as response:
        license_path.write_bytes(response.read(10000))
    print(json.dumps({k:manifest[k] for k in ['revision','knowledge_count','market_count','skin_count']},indent=2))


if __name__ == '__main__':
    main()
