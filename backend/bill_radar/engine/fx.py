"""3-tier offline FX converter (native > manual override > static monthly YAML table)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from bill_radar.rules.loader import load_fx_rates_table


@dataclass(frozen=True)
class FxConversionResult:
    cny_cents: int
    rate_used: str
    fx_source: str  # 'native' | 'manual' | 'static_table'


def convert_to_cny_cents(
    *,
    orig_amount_cents: int,
    orig_currency: str,
    tx_month: str,
    native_cny_cents: int | None = None,
    manual_rates: dict[str, str] | None = None,
) -> FxConversionResult:
    """Convert original currency cents into integer CNY cents offline."""
    currency = orig_currency.upper().strip() or "CNY"
    if currency == "CNY":
        return FxConversionResult(
            cny_cents=orig_amount_cents,
            rate_used="1.0",
            fx_source="native",
        )

    if native_cny_cents is not None and native_cny_cents > 0:
        if orig_amount_cents > 0:
            implied = (Decimal(native_cny_cents) / Decimal(orig_amount_cents)).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            rate_str = format(implied.normalize(), "f")
        else:
            rate_str = "1.0"
        return FxConversionResult(
            cny_cents=native_cny_cents,
            rate_used=rate_str,
            fx_source="native",
        )

    manual_key = f"{currency}:{tx_month}"
    if manual_rates and manual_key in manual_rates:
        rate_str = str(manual_rates[manual_key])
        source = "manual"
    elif manual_rates and f"{currency}:default" in manual_rates:
        rate_str = str(manual_rates[f"{currency}:default"])
        source = "manual"
    else:
        table = load_fx_rates_table()
        cur_map = table.get(currency, {})
        rate_str = cur_map.get(tx_month) or cur_map.get("default") or "1.0"
        source = "static_table"

    rate_dec = Decimal(rate_str)
    converted = int(
        (Decimal(orig_amount_cents) * rate_dec).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    return FxConversionResult(
        cny_cents=converted,
        rate_used=rate_str,
        fx_source=source,
    )
