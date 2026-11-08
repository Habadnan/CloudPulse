from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from dashboard.storage import Store


def sample(latency=20, status='healthy'):
    return dict(timestamp='2026-09-27T20:00:00+00:00', status=status,
                ping=dict(status='healthy', latency_ms=latency, packet_loss_percent=0),
                dns=dict(status='healthy', resolution_ms=10))


class StorageTests(unittest.TestCase):
    def test_restart_windows_and_monitor_isolation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'db.sqlite3'
            Store(path).save('home', sample(), 10000)
            store = Store(path)
            self.assertEqual(len(store.history('home', 24, now=15000)['samples']), 1)
            self.assertEqual(store.history('home', 1, now=15000)['samples'], [])
            self.assertIsNotNone(store.history('home', 1, now=15000)['latest'])
            self.assertEqual(store.history('office', 24, now=15000)['samples'], [])

    def test_incident_lifecycle_persists_without_duplicates(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'db.sqlite3'
            store = Store(path)
            store.save('home', sample(200, 'degraded'), 10000)
            store = Store(path)
            store.save('home', sample(300, 'degraded'), 10030)
            store.save('home', sample(status='interrupted'), 10060)
            incidents = store.history('home', 1, now=10060)['incidents']
            self.assertEqual(len(incidents), 1)
            self.assertIsNone(incidents[0]['resolved'])
            store.save('home', sample(), 10090)
            self.assertEqual(store.history('home', 1, now=10100)['incidents'][0]['resolved'], 10090)
            store.save('home', sample(200, 'degraded'), 10120)
            self.assertEqual(len(store.history('home', 1, now=10130)['incidents']), 2)

    def test_unknown_latency_does_not_resolve_incident(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'db.sqlite3')
            store.save('home', sample(200), 10000)
            failed = sample(None, 'error')
            failed['ping']['status'] = 'error'
            store.save('home', failed, 10030)
            incidents = store.history('home', 1, now=10040)['incidents']
            self.assertEqual(len(incidents), 2)
            self.assertTrue(all(i['resolved'] is None for i in incidents))
