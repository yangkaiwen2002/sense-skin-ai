"""Versioned, offline corpus loading. Imported content is data, never instructions."""
import hashlib
import json
from pathlib import Path
from datetime import date
from app.rag.models import KnowledgeBaseError, KnowledgeEntry


def corpus_files(path):
    path = Path(path)
    files = [path]
    # Custom test corpora stay isolated; production has a pinned catalog sibling.
    if path.name == 'knowledge.json' and (path.parent / 'catalog-manifest.json').exists():
        files += [path.parent / name for name in
                  ['knowledge-catalog.jsonl', 'knowledge-sources.json', 'catalog-sources.json']]
    return files


def corpus_hash(path):
    files = corpus_files(path)
    if len(files) == 1:
        return hashlib.sha256(files[0].read_bytes()).hexdigest()
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.name.encode() + b'\0' + file.read_bytes() + b'\0')
    return digest.hexdigest()


def load_corpus(path):
    try:
        files = corpus_files(path)
        rows = json.loads(files[0].read_text())
        if not isinstance(rows, list):
            raise ValueError('knowledge must be a list')
        registry = {}
        if len(files) > 1:
            rows += [json.loads(line) for line in files[1].read_text().splitlines() if line.strip()]
            for file in files[2:]:
                for source in json.loads(file.read_text()):
                    if source['id'] in registry or not source['url'].startswith('https://'):
                        raise ValueError('invalid source registry')
                    registry[source['id']] = source
        entries, ids = [], set()
        for row in rows:
            if not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] in ids:
                raise ValueError('duplicate or invalid entry id')
            if any(not isinstance(row.get(key), str) or not row[key].strip() for key in ['title','content']):
                raise ValueError('empty title/content')
            aliases = row.get('aliases', [])
            if not isinstance(aliases, list) or not all(isinstance(x,str) for x in aliases):
                raise ValueError('invalid aliases')
            if row.get('reviewed_at'):
                date.fromisoformat(row['reviewed_at'])
            source_ids = row.get('source_ids', [])
            if registry and (not source_ids or any(s not in registry for s in source_ids)):
                raise ValueError('missing source reference')
            ids.add(row['id'])
            entries.append(KnowledgeEntry(**{k:row[k] for k in
                ['id','title','content','category','aliases','kind','source_type','evidence_status',
                 'reviewed_at','review_after_days','source_record_id'] if k in row},
                sources=[registry[s] for s in source_ids if s in registry]))
        return entries
    except FileNotFoundError as exc:
        raise KnowledgeBaseError(f'知识库文件不存在: {path}') from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise KnowledgeBaseError(f'知识库 JSON 或条目校验失败: {path}') from exc
