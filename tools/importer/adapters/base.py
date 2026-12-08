"""Interfaccia comune delle fonti. Per aggiungerne una: una classe con questi attributi e metodi,
registrata in adapters/__init__.py. run.py pensa a geocoding, località, geohash, deduplica e scrittura."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Iterable, Protocol, Self

import httpx


class RowSource:
    """Base degli adapter che nascono da una riga del registro (CMS_ADAPTERS in adapters/__init__.py).

    load_sources() prepara i campi comuni (name, base, city, province, region, viewbox) e chiama `cls.from_row(row, **common)`.
    Un adapter che usa altre colonne del CSV (per esempio url_eventi) sovrascrive from_row; gli altri non fanno nulla."""

    @classmethod
    def from_row(cls, row: dict, **common) -> Self:
        return cls(**common)  # type: ignore[call-arg]


class Adapter(Protocol):
    name: str
    #: Caratteristiche facoltative: l'adapter che le ha le dichiara come ClassVar a True. Il default False qui è solo
    #: documentazione (un Protocol non lo dà a chi non lo eredita): run.py legge sempre con is_regional/has_sessions/is_from_file.
    #: fonte regionale (API unica): non è un comune, non si parcheggia, esente dal budget di tempo; nella deduplica vince la comunale
    regional: ClassVar[bool] = False
    #: più spettacoli dello stesso titolo, giorno e comune a orari diversi sono sessioni, non doppioni (Ticketmaster)
    sessions: ClassVar[bool] = False
    #: legge i file scaricati dal Mac invece della rete: l'host non si parcheggia
    from_file: ClassVar[bool] = False
    #: origine del sito (https://host), per sapere quali eventi in archivio appartengono alla fonte
    base: str
    #: comune/provincia/regione della fonte, usati se il reverse geocoding non risponde
    city: str
    province: str
    region: str
    #: "lon_min,lat_max,lon_max,lat_min" per il geocoding degli indirizzi (o None)
    viewbox: str | None

    def events(self, client: httpx.Client, now: datetime, horizon_days: int) -> Iterable[dict]:
        """Eventi nel modello dell'app, con "id" (event_id(url)) ma senza geohash né località normalizzate.

        Campi: title, shortDescription, category, priceType, startTime, endTime (ms), venueName, address,
        lat, lng (None se da geocodificare), imageUrl, ticketUrl, tags, source="scraper", sourceUrl e
        "_geocode": indirizzi da provare con Nominatim, in ordine.
        """
        ...


def is_regional(adapter: object) -> bool:
    return bool(getattr(adapter, "regional", False))


def has_sessions(adapter: object) -> bool:
    return bool(getattr(adapter, "sessions", False))


def is_from_file(adapter: object) -> bool:
    return bool(getattr(adapter, "from_file", False))


def fallback_place(adapter: Adapter) -> dict:
    return {"city": adapter.city, "province": adapter.province, "region": adapter.region}
