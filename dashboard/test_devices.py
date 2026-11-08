from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent.discovery import local_network, parse_neighbors
from dashboard.storage import Store


class DiscoveryTests(unittest.TestCase):
    def test_filters_other_interfaces_incomplete_and_broadcast(self):
        output = '''? (192.168.1.1) at a4:cf:d2:2a:46:fb on en0 ifscope
? (192.168.1.2) at 2:3:4:5:6:7 on en0 ifscope
? (192.168.1.3) at (incomplete) on en0
? (192.168.1.4) at aa:bb:cc:dd:ee:ff on en1
? (192.168.1.255) at ff:ff:ff:ff:ff:ff on en0
? (224.0.0.251) at 1:0:5e:0:0:fb on en0'''
        result = parse_neighbors(output, dict(cidr='192.168.1.0/24', interface='en0'))
        self.assertEqual(len(result), 2)
        self.assertEqual(result['192.168.1.2'], '02:03:04:05:06:07')

    @patch('agent.discovery.platform.system', return_value='Darwin')
    @patch('agent.discovery.command', return_value='gateway: 10.0.0.1\ninterface: utun0')
    def test_vpn_is_not_scanned(self, command, system):
        with self.assertRaises(RuntimeError):
            local_network()

    def test_persistent_devices_and_network_isolation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'devices.sqlite3'
            store = Store(path)
            device = dict(ip='192.168.1.2', mac='aa:bb:cc:dd:ee:ff', hostname=None,
                          role='Device', evidence='Ping reply', last_detected=10, last_response=10)
            scan = dict(network=dict(key='network-one'), devices=[device], scanned_at=10)
            store.save_devices(scan)
            restarted = Store(path)
            result = restarted.save_devices({**scan, 'devices': [], 'scanned_at': 20})
            self.assertEqual(result['devices'][0]['evidence'], 'Not detected this scan')
            self.assertEqual(result['devices'][0]['last_response'], 10)
            result = restarted.save_devices({**scan, 'scanned_at': 30, 'devices': [{**device, 'ip': '192.168.1.5', 'last_response': None}]})
            self.assertEqual(len(result['devices']), 1)
            self.assertEqual(result['devices'][0]['last_response'], 10)
            result = restarted.save_devices({**scan, 'network': dict(key='network-two'), 'devices': []})
            self.assertEqual(result['devices'], [])
