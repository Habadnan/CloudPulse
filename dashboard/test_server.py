import unittest
from dashboard.server import classify


class StatusTests(unittest.TestCase):
    def test_thresholds_and_failures(self):
        ping = dict(status='healthy', latency_ms=20, packet_loss_percent=0)
        dns = dict(status='healthy', resolution_ms=10)
        self.assertEqual(classify(ping, dns), 'healthy')
        self.assertEqual(classify({**ping, 'latency_ms': 125}, dns), 'degraded')
        self.assertEqual(classify(ping, {**dns, 'resolution_ms': 3000}), 'degraded')
        self.assertEqual(classify({**ping, 'packet_loss_percent': 25}, dns), 'degraded')
        self.assertEqual(classify({**ping, 'status': 'error'}, dns), 'error')
        self.assertEqual(classify(ping, {**dns, 'status': 'error'}), 'error')
        self.assertEqual(classify(ping, dns, interrupted=True), 'interrupted')
