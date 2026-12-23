"""Tests for the AssetFeed pause module. No network and no real API key are used.

Run with: python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import assetfeedpausemod as pausemod  # noqa: E402
from helpers import assetfeed  # noqa: E402

TODAY = date(2030, 3, 13)


def series(values, end=TODAY - timedelta(days=2)):
    """7 daily points ending the day before yesterday."""
    start = end - timedelta(days=len(values) - 1)
    return [{'date': (start + timedelta(days=i)).isoformat(), 'value': v}
            for i, v in enumerate(values)]


class Response:
    def __init__(self, points, status=200, body=None):
        self.status_code = status
        self.body = body if body is not None else {'success': True, 'data': {'series': points}}

    def json(self):
        return self.body


class Base(unittest.TestCase):
    def setUp(self):
        old = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        os.chdir(tmp.name)
        os.mkdir('signals')
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        env = mock.patch.dict(os.environ, {'ASSETFEED_API_KEY': 'test-key'})
        env.start()
        self.addCleanup(env.stop)
        out = mock.patch('builtins.print')
        self.print = out.start()
        self.addCleanup(out.stop)

    def api(self, *responses):
        patcher = mock.patch.object(assetfeed.requests, 'get', side_effect=list(responses))
        self.addCleanup(patcher.stop)
        return patcher.start()

    def printed(self):
        return '\n'.join(str(c.args[0]) for c in self.print.call_args_list if c.args)


class ClientTest(Base):
    def test_asks_for_seven_days_with_the_key_in_a_header(self):
        get = self.api(Response(series([1, 2, 3, 4, 5, 6, 7])))
        assetfeed.daily_index('bitcoin')
        url = get.call_args.args[0]
        self.assertEqual(url, 'https://api.assetfeed.com/api/v2/get_chart_data')
        self.assertEqual(get.call_args.kwargs['params'],
                         {'class': 'crypto', 'identifier': 'bitcoin', 'kind': 'index', 'days': 7})
        self.assertEqual(get.call_args.kwargs['headers'], {'Authorization': 'Bearer test-key'})
        self.assertTrue(get.call_args.kwargs['timeout'])

    def test_null_days_are_dropped_not_read_as_zero(self):
        self.api(Response(series([40, None, 50, 45, 30, 35, None])))
        points = assetfeed.daily_index('bitcoin')
        self.assertEqual([v for _, v in points], [40, 50, 45, 30, 35])

    def test_api_error_is_reported_with_its_code(self):
        self.api(Response(None, status=401, body={'success': False, 'error': {'code': 'unauthorized'}}))
        with self.assertRaisesRegex(assetfeed.AssetFeedError, '401.*unauthorized'):
            assetfeed.daily_index('bitcoin')

    def test_network_and_bad_body_errors_are_wrapped(self):
        broken = mock.Mock(status_code=200)
        broken.json.side_effect = ValueError('not json')
        self.api(requests.exceptions.ConnectionError('down'), broken)
        for _ in range(2):
            with self.assertRaises(assetfeed.AssetFeedError):
                assetfeed.daily_index('bitcoin')


class BadValueTest(Base):
    BAD = ['700', float('inf'), float('nan'), -5, 101, True]

    def test_unusable_values_are_refused_and_do_not_pause(self):
        for bad in self.BAD:
            pausemod.reading = None
            points = series([60] * 6 + [bad])
            self.api(Response(points), Response(points))
            with self.assertRaises(assetfeed.AssetFeedError, msg=bad):
                assetfeed.daily_index('bitcoin')
            self.assertFalse(pausemod.check(TODAY))
            self.assertFalse(os.path.exists('signals/paused.exc'), bad)


class RefusedTest(Base):
    """Status codes and bodies as the AssetFeed API sends them."""

    CASES = [
        (401, {'success': False, 'error': {'code': 'invalid_api_key',
                                           'message': 'Invalid or revoked API key.'}},
         'HTTP 401 invalid_api_key Invalid or revoked API key.'),
        (429, {'success': False, 'error': {'code': 'credits_exhausted',
                                           'message': "You've used all your credits for this period."}},
         "HTTP 429 credits_exhausted You've used all your credits for this period."),
        (429, {'success': False, 'error': {'code': 'rate_limited', 'message': 'Try again in 30 seconds.'}},
         'HTTP 429 rate_limited Try again in 30 seconds.'),
        (403, {'error': 'account_blocked'}, 'HTTP 403 account_blocked'),
    ]

    def test_the_reason_is_printed(self):
        for status, body, expected in self.CASES:
            pausemod.reading = None
            self.api(Response(None, status=status, body=body))
            self.assertFalse(pausemod.check(TODAY))
            self.assertIn('AssetFeed refused the request: ' + expected, self.printed())


class PauseTest(Base):
    def test_pauses_when_the_latest_day_is_bearish(self):
        self.api(Response(series([60, 58, 55, 50, 48, 45, 40])))
        self.assertTrue(pausemod.check(TODAY))
        self.assertTrue(os.path.isfile('signals/paused.exc'))

    def test_resumes_and_removes_its_own_file(self):
        self.api(Response(series([30] * 7)), Response(series([41] * 7)))
        pausemod.check(TODAY)
        self.assertTrue(pausemod.check(TODAY))
        self.assertFalse(os.path.exists('signals/paused.exc'))

    def test_leaves_a_pause_file_it_did_not_write(self):
        open('signals/paused.exc', 'w').close()
        self.api(Response(series([70] * 7)))
        pausemod.check(TODAY)
        self.assertTrue(os.path.isfile('signals/paused.exc'))

    def test_null_latest_day_uses_the_last_day_with_a_value(self):
        self.api(Response(series([60, 60, 60, None, 60, 55, None])))
        pausemod.check(TODAY)
        self.assertFalse(os.path.exists('signals/paused.exc'))
        self.assertIn('55', self.printed())
        self.assertIn((TODAY - timedelta(days=3)).isoformat(), self.printed())

    def test_old_data_does_not_pause(self):
        self.api(Response(series([10] * 7, end=TODAY - timedelta(days=6))))
        pausemod.check(TODAY)
        self.assertFalse(os.path.exists('signals/paused.exc'))

    def test_all_null_does_not_pause(self):
        self.api(Response(series([None] * 7)))
        pausemod.check(TODAY)
        self.assertFalse(os.path.exists('signals/paused.exc'))

    def test_failed_request_keeps_the_last_reading_while_it_is_recent(self):
        down = requests.exceptions.Timeout('slow')
        self.api(Response(series([30] * 7)), down, down)
        pausemod.check(TODAY)
        self.assertFalse(pausemod.check(TODAY + timedelta(days=1)))
        self.assertTrue(os.path.isfile('signals/paused.exc'))
        pausemod.check(TODAY + timedelta(days=5))
        self.assertFalse(os.path.exists('signals/paused.exc'))

    def test_without_a_key_the_module_stops_and_calls_nothing(self):
        get = self.api()
        with mock.patch.dict(os.environ, {'ASSETFEED_API_KEY': ''}):
            pausemod.do_work()
        get.assert_not_called()
        self.assertIn('ASSETFEED_API_KEY', self.printed())


if __name__ == '__main__':
    unittest.main()
