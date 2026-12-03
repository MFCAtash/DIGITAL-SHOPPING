"""رسیدگی به issue #17: پوشش تست برای `snapshot_prices` و نویسندهٔ خودکار `import_catalog`.

سه رفتار اصلی: no-op در همان قیمت، ایجاد نقطه با تغییر قیمت، و idempotency (بدون نقطهٔ تکراری).
"""
import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.catalog.models import PriceHistory
from tests.factories import ProductFactory

pytestmark = pytest.mark.django_db


def _snapshot() -> None:
    call_command("snapshot_prices", stdout=StringIO())


def _import_catalog(path) -> None:
    call_command("import_catalog", path=str(path), stdout=StringIO())


# ---------- snapshot_prices ----------

def test_snapshot_prices_same_price_is_noop():
    ProductFactory(price_usd_cents=20000)
    _snapshot()
    assert PriceHistory.objects.count() == 1
    _snapshot()  # همان قیمت، بدون تغییر
    assert PriceHistory.objects.count() == 1


def test_snapshot_prices_records_point_on_price_change():
    p = ProductFactory(price_usd_cents=20000)
    _snapshot()
    assert PriceHistory.objects.filter(product=p, usd_cents=20000).count() == 1
    p.price_usd_cents = 25000
    p.save(update_fields=["price_usd_cents"])
    _snapshot()
    assert PriceHistory.objects.filter(product=p, usd_cents=25000).count() == 1
    assert PriceHistory.objects.filter(product=p).count() == 2


def test_snapshot_prices_is_idempotent_on_rerun():
    ProductFactory(price_usd_cents=20000)
    _snapshot()
    _snapshot()
    _snapshot()
    assert PriceHistory.objects.filter(source="snapshot").count() == 1


def test_snapshot_prices_skips_products_without_price():
    ProductFactory(price_usd_cents=None)
    _snapshot()
    assert PriceHistory.objects.count() == 0


# ---------- import_catalog automatic writer ----------

OVERLAY = Path(__file__).resolve().parents[2] / "overlay"
needs_catalog = pytest.mark.skipif(not (OVERLAY / "data" / "real-catalog.json").exists(), reason="catalog not found")
REAL = OVERLAY / "data" / "real-catalog.json"


def _real(tmp_path, usd_delta=0, target="xiaomi-redmi-note-14-5g"):
    data = json.loads(REAL.read_text(encoding="utf-8"))
    if usd_delta:
        t = next(p for p in data["products"] if p["slug"] == target)
        t["usd_cents"] = t["usd_cents"] + usd_delta
    f = tmp_path / "catalog.json"
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return f, target


@needs_catalog
def test_import_catalog_same_price_is_noop(tmp_path):
    _import_catalog(REAL)
    PriceHistory.objects.all().delete()
    _import_catalog(REAL)  # same prices, no change
    assert PriceHistory.objects.filter(source="import_catalog").count() == 0


@needs_catalog
def test_import_catalog_price_change_creates_point(tmp_path):
    _import_catalog(REAL)
    PriceHistory.objects.all().delete()
    target = "xiaomi-redmi-note-14-5g"
    data = json.loads(REAL.read_text(encoding="utf-8"))
    old = next(p["usd_cents"] for p in data["products"] if p["slug"] == target)
    f, _ = _real(tmp_path, usd_delta=1000, target=target)
    _import_catalog(f)
    rows = PriceHistory.objects.filter(product__slug=target, source="import_catalog")
    assert rows.count() == 1
    assert rows.first().usd_cents == old  # old price recorded as history


@needs_catalog
def test_import_catalog_idempotent_reimport(tmp_path):
    _import_catalog(REAL)
    PriceHistory.objects.all().delete()
    target = "xiaomi-redmi-note-14-5g"
    f, _ = _real(tmp_path, usd_delta=1000, target=target)
    _import_catalog(f)
    _import_catalog(f)  # re-import same changed data
    assert PriceHistory.objects.filter(product__slug=target, source="import_catalog").count() == 1
