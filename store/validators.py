"""Server-side validation helpers for delivery addresses and geolocation coordinates."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import re

from django.core.exceptions import ValidationError

INDIAN_PINCODE_RE = re.compile(r'^[1-9][0-9]{5}$')
INDIAN_MOBILE_RE = re.compile(r'^[6-9][0-9]{9}$')
VALID_ADDRESS_TYPES = {'Home', 'Work', 'Other'}


def normalize_indian_phone(raw_phone: str) -> str:
    """Clean phone input and validate an Indian 10-digit mobile number."""
    phone = (raw_phone or '').strip()
    if not phone:
        raise ValidationError('Mobile number is required.')
    if len(phone) > 32:
        raise ValidationError('Mobile number is too long.')

    digits = ''.join(ch for ch in phone if ch.isdigit())
    # Allow +91 / 91 prefix or leading 0
    if len(digits) == 12 and digits.startswith('91'):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith('0'):
        digits = digits[1:]

    if not INDIAN_MOBILE_RE.match(digits):
        raise ValidationError('Enter a valid 10-digit Indian mobile number (starting with 6–9).')

    return f'+91 {digits[:5]} {digits[5:]}'


def normalize_indian_pincode(raw_pincode: str) -> str:
    """Validate a 6-digit Indian PIN code."""
    pin = ''.join(ch for ch in (raw_pincode or '') if ch.isdigit())
    if not INDIAN_PINCODE_RE.match(pin):
        raise ValidationError('Enter a valid 6-digit Indian pincode (e.g. 400001).')
    return pin


def parse_coordinate(raw_value, *, min_val: float, max_val: float, label: str) -> Decimal | None:
    """Parse and range-check a single latitude/longitude value."""
    if raw_value is None or str(raw_value).strip() == '':
        return None
    try:
        dec = Decimal(str(raw_value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f'Invalid {label} coordinate.')
    fval = float(dec)
    if not math.isfinite(fval):
        raise ValidationError(f'Invalid {label} coordinate.')
    if fval < min_val or fval > max_val:
        raise ValidationError(f'{label.capitalize()} must be between {min_val} and {max_val}.')
    return dec.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)


def validate_coordinates(raw_lat, raw_lng) -> tuple[Decimal | None, Decimal | None]:
    """Validate latitude and longitude pair; both must be provided together or both omitted."""
    lat = parse_coordinate(raw_lat, min_val=-90.0, max_val=90.0, label='latitude')
    lng = parse_coordinate(raw_lng, min_val=-180.0, max_val=180.0, label='longitude')
    if (lat is None) != (lng is None):
        raise ValidationError('Both latitude and longitude must be provided together.')
    return lat, lng


def compose_address_line(house_number: str = '', street_address: str = '', area: str = '', fallback: str = '') -> str:
    """Build a compact single-line address string suitable for legacy fields and order snapshots."""
    fallback_clean = (fallback or '').strip()
    parts = [p.strip() for p in (house_number, street_address, area) if p and p.strip()]
    if parts:
        combined = ', '.join(parts)
        return combined[:220]
    return fallback_clean[:220]


def clean_address_type(raw_type: str) -> str:
    val = (raw_type or 'Home').strip().title()
    if val not in VALID_ADDRESS_TYPES:
        raise ValidationError('Address type must be Home, Work, or Other.')
    return val
