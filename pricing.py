"""Pricing and inventory formulas. Numbers use ARS and stock base units."""
import math
import re
from decimal import Decimal, InvalidOperation


def parse_money(value):
    """Parse either Argentina-style 1.234,56 or international 1,234.56."""
    if value is None or str(value).strip().lower() in ('', 'nan', 'none', 'null', '—'):
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value) if math.isfinite(float(value)) else None
    text = re.sub(r'[^0-9,.\-]', '', str(value).strip())
    if not text or text == '-':
        return None
    if ',' in text and '.' in text:
        text = text.replace('.', '').replace(',', '.') if text.rfind(',') > text.rfind('.') else text.replace(',', '')
    elif ',' in text:
        parts = text.split(',')
        text = text.replace(',', '.') if len(parts[-1]) <= 2 else text.replace(',', '')
    elif text.count('.') > 1:
        text = text.replace('.', '')
    elif '.' in text and len(text.split('.')[-1]) == 3:
        text = text.replace('.', '')
    try:
        out = float(Decimal(text))
        return out if math.isfinite(out) else None
    except (InvalidOperation, ValueError):
        return None


def landed_cost(cost_per_pack, units_per_pack=1, freight_per_unit=0, extras_per_unit=0):
    if cost_per_pack is None or units_per_pack <= 0:
        return None
    return max(0, cost_per_pack / units_per_pack + (freight_per_unit or 0) + (extras_per_unit or 0))


def suggested_price(cost, profit_percent, mode='margin'):
    if cost is None or cost < 0:
        return None
    pct = max(0.0, float(profit_percent)) / 100.0
    if mode == 'margin':
        if pct >= 1:
            return None
        return cost / (1-pct)
    return cost * (1+pct)


def reorder_calculation(on_hand, sold_90d, min_units, lead_days=7, coverage_days=30, safety_days=7):
    daily = max(0.0, float(sold_90d)) / 90.0
    min_units = max(0, int(min_units))
    reorder_point = max(min_units, math.ceil(daily * (max(0, lead_days) + max(0, safety_days))))
    target = max(reorder_point, math.ceil(daily * (max(0, lead_days) + max(0, coverage_days) + max(0, safety_days))))
    alert = reorder_point > 0 and int(on_hand) <= reorder_point
    return {
        'monthly_average': daily * 30,
        'reorder_point': reorder_point,
        'target_stock': target,
        'suggested_order': max(0, target - int(on_hand)) if alert else 0,
        'alert': alert,
    }


def ean13_valid(code):
    code=str(code).strip()
    if not re.fullmatch(r'\d{13}',code): return False
    digits=list(map(int,code))
    check=(10 - (sum(digits[i]*(1 if i%2==0 else 3) for i in range(12))%10))%10
    return check==digits[-1]
