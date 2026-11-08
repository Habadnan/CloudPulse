import subprocess
import unittest
from unittest.mock import patch

from agent.monitor import dns_check, ping_check


class MonitorTests(unittest.TestCase):
    @patch("agent.monitor.platform.system", return_value="Darwin")
    @patch("agent.monitor.subprocess.run")
    def test_macos_partial_loss(self, run, system):
        run.return_value = subprocess.CompletedProcess([], 0,
            "4 packets transmitted, 3 packets received, 25.0% packet loss\n"
            "round-trip min/avg/max/stddev = 10.0/20.5/30.0/8.0 ms", "")
        result = ping_check("localhost")
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["latency_ms"], 20.5)
        self.assertEqual(result["packet_loss_percent"], 25)

    @patch("agent.monitor.platform.system", return_value="Linux")
    @patch("agent.monitor.subprocess.run")
    def test_linux_success(self, run, system):
        run.return_value = subprocess.CompletedProcess([], 0,
            "4 packets transmitted, 4 received, 0% packet loss\n"
            "rtt min/avg/max/mdev = 1.0/2.0/3.0/1.0 ms", "")
        self.assertEqual(ping_check("localhost")["latency_ms"], 2)

    @patch("agent.monitor.platform.system", return_value="Linux")
    @patch("agent.monitor.subprocess.run")
    def test_total_loss(self, run, system):
        run.return_value = subprocess.CompletedProcess([], 1,
            "4 packets transmitted, 0 received, 100% packet loss", "")
        result = ping_check("localhost")
        self.assertEqual(result["status"], "unreachable")
        self.assertIsNone(result["latency_ms"])

    @patch("agent.monitor.platform.system", return_value="Darwin")
    @patch("agent.monitor.subprocess.run")
    def test_permission_error_is_not_packet_loss(self, run, system):
        run.return_value = subprocess.CompletedProcess([], 2,
            "4 packets transmitted, 0 received, 100% packet loss",
            "ping: sendto: Operation not permitted")
        result = ping_check("localhost")
        self.assertEqual(result["status"], "error")
        self.assertIsNone(result["packet_loss_percent"])

    @patch("agent.monitor.subprocess.run", side_effect=subprocess.TimeoutExpired("probe", 1))
    def test_deadlines(self, run):
        self.assertEqual(ping_check("localhost")["status"], "error")
        self.assertEqual(dns_check("localhost")["status"], "error")

    @patch("agent.monitor.subprocess.run")
    def test_dns_failure(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, "", "socket.gaierror: failed")
        result = dns_check("missing.invalid")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["addresses"], [])

    def test_local_resolution(self):
        result = dns_check("localhost")
        self.assertEqual(result["status"], "healthy")
        self.assertTrue(result["addresses"])
        self.assertGreaterEqual(result["resolution_ms"], 0)


if __name__ == "__main__":
    unittest.main()
