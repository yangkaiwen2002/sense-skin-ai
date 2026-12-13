"""Shared normalization for catalog import, filtering and autocomplete."""
import unicodedata


def normalize(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def search_text(item_name, market_hash_name, weapon_type, skin_name):
    return " ".join(normalize(field) for field in (item_name, market_hash_name, weapon_type, skin_name) if field)


def search_terms(q):
    # Keep punctuation-insensitive matching and allow Chinese / English token order.
    return list(dict.fromkeys(filter(None, (normalize(word) for word in q.split()))))[:12]
