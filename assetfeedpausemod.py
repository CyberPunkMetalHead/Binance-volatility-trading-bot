"""Pause new buys while the crowd mood around Bitcoin is bearish.

Uses the daily AssetFeed Sentiment Index of Bitcoin (0 = very bearish,
100 = very bullish). While the latest day is PAUSE_AT or lower, the module
keeps signals/paused.exc in place: the bot stops buying, and stop loss and
take profit keep working. The data is daily, not live, so this is a slow
filter and not a crash detector.

To use it:
  1. export ASSETFEED_API_KEY=your_key
  2. in config.yml, list assetfeedpausemod under SIGNALLING_MODULES
Use one pause module at a time: pausebotmod removes signals/paused.exc when
its own check looks fine.
"""
import os
import threading
import time

from helpers import assetfeed

COIN = 'bitcoin'
PAUSE_AT = 40  # AssetFeed labels 21-40 Bearish and 0-20 Very bearish
CHECK_EVERY_HOURS = 24  # the index changes once a day
RETRY_MINUTES = 60
PAUSE_FILE = 'signals/paused.exc'

reading = None  # (date, value) of the newest day that has a value
wrote_pause_file = False


def set_paused(paused):
    global wrote_pause_file
    if paused:
        with open(PAUSE_FILE, 'w') as f:
            f.write('yes')
        wrote_pause_file = True
    elif wrote_pause_file:
        if os.path.isfile(PAUSE_FILE):
            os.remove(PAUSE_FILE)
        wrote_pause_file = False


def check(today=None):
    """Fetch the index and pause or resume. Return False if the request failed."""
    global reading
    today = today or assetfeed.utc_today()
    ok = True
    try:
        points = assetfeed.daily_index(COIN)
        reading = points[-1] if points else None
    except assetfeed.AssetFeedError as e:
        ok = False
        print(f'assetfeedpausemod: {e}')

    if reading is None or not assetfeed.is_recent(reading[0], today):
        set_paused(False)
        print('assetfeedpausemod: No recent sentiment reading, not pausing')
        return ok

    day, value = reading
    paused = value <= PAUSE_AT
    set_paused(paused)
    state = 'buying paused' if paused else 'bot is running'
    print(f'assetfeedpausemod: Bitcoin sentiment {value} on {day} (pause at {PAUSE_AT} or lower), {state}')
    return ok


def do_work():
    if not assetfeed.api_key():
        print('assetfeedpausemod: Set ASSETFEED_API_KEY to use this module, not pausing')
        return

    while True:
        if not threading.main_thread().is_alive(): exit()
        ok = check()
        time.sleep(CHECK_EVERY_HOURS * 3600 if ok else RETRY_MINUTES * 60)
