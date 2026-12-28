"""Small client for the AssetFeed daily crypto series.

AssetFeed reads what people write about a coin and scores how positive the tone
is (sentiment index, 0 = very bearish, 100 = very bullish).
API reference: https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=Binance-volatility-trading-bot
The key is read from the ASSETFEED_API_KEY environment variable.
"""
import os
from datetime import date, datetime, timezone

import requests

URL = 'https://api.assetfeed.com/api/v2/get_chart_data'
DAYS = 7
MAX_AGE_DAYS = 3  # the newest day can be the day before yesterday


class AssetFeedError(Exception):
    pass


def api_key():
    return os.environ.get('ASSETFEED_API_KEY', '').strip()


def utc_today():
    return datetime.now(timezone.utc).date()


def is_recent(day, today):
    return (today - day).days <= MAX_AGE_DAYS


def checked(value):
    """Return value if it is a usable index value, else raise ValueError."""
    # The range test also rejects NaN and infinity
    if type(value) not in (int, float) or not 0 <= value <= 100:
        raise ValueError(f'unexpected index value {value!r}')
    return value


def refusal(status, body):
    """Say why a request was refused, with the API's own words when it has any."""
    error = body.get('error')
    if isinstance(error, dict):
        error = ' '.join(str(error[k]) for k in ('code', 'message') if error.get(k))
    return f'AssetFeed refused the request: HTTP {status} {error or ""}'.rstrip()


def daily_index(coin):
    """Return [(date, value)], oldest first, for one coin.

    coin is an AssetFeed slug such as 'bitcoin'.
    A null value is a day with too few posts to tell, so that day is left out.
    """
    try:
        response = requests.get(
            URL,
            params={'class': 'crypto', 'identifier': coin, 'kind': 'index', 'days': DAYS},
            headers={'Authorization': f'Bearer {api_key()}'},
            timeout=15,
        )
        body = response.json()
        if response.status_code != 200 or not body.get('success'):
            raise AssetFeedError(refusal(response.status_code, body))
        points = [(date.fromisoformat(p['date']), checked(p['value']))
                  for p in body['data']['series'] if p['value'] is not None]
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
        raise AssetFeedError(f'request failed: {e}')

    return sorted(points)
