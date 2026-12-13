"""Benchmark local service calls against an already initialized SQLite workspace."""
import argparse
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1] / 'backend'
sys.path.insert(0, str(BACKEND))
from app.services.catalog_service import market_page
from app.routers.items import get_items, search


def benchmark(path, repeats):
    engine = create_engine(f'sqlite:///file:{path.resolve()}?mode=ro&uri=true')
    queries = []
    event.listen(engine, 'before_cursor_execute', lambda *args: queries.append(1))
    with Session(engine) as db:
        actions = {
            'home': lambda: market_page(db),
            'search': lambda: market_page(db, q='AK47 Redline'),
            'list500': lambda: get_items(500, db),
            'suggest': lambda: search('AK47 Redline', db),
        }
        for label, action in actions.items():
            times = []
            for _ in range(repeats + 1):
                queries.clear()
                start = perf_counter()
                data = action()
                times.append((perf_counter() - start) * 1000)
            count = data['total'] if isinstance(data, dict) else len(data)
            print(f'{label:10} {len(queries):3} SQL {median(times[1:]):8.2f} ms   matches={count}')
    engine.dispose()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=BACKEND / 'senseskin-demo.db')
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if not args.db.is_file() or args.repeats < 1:
        parser.error('Provide an existing SQLite file and a positive number of repeats.')
    benchmark(args.db, args.repeats)
