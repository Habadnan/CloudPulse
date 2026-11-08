"""Bounded IPv4 discovery on the Mac's directly attached private LAN."""
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import platform
import re
import socket
import subprocess
import sys
import time


def command(args, timeout=3):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True).stdout


def local_network():
    if platform.system() != 'Darwin':
        raise RuntimeError('Device discovery currently requires macOS.')
    route = command(['/sbin/route', '-n', 'get', 'default'])
    interface = re.search(r'interface:\s*(\S+)', route)
    gateway = re.search(r'gateway:\s*([\d.]+)', route)
    if not interface or not gateway or not re.fullmatch(r'en\d+', interface[1]):
        raise RuntimeError('No directly attached Ethernet/Wi-Fi default route. Disconnect your VPN and retry.')
    interface = interface[1]
    config = command(['/sbin/ifconfig', interface])
    address = re.search(r'inet ([\d.]+) netmask (0x[0-9a-f]+)', config)
    mac = re.search(r'ether ([0-9a-f:]+)', config)
    if not address:
        raise RuntimeError('No IPv4 address on the local interface.')
    mask = str(ipaddress.IPv4Address(int(address[2], 16)))
    network = ipaddress.IPv4Network(f'{address[1]}/{mask}', strict=False)
    private_ranges = [ipaddress.ip_network(cidr) for cidr in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')]
    if not any(network.subnet_of(private) for private in private_ranges) or ipaddress.ip_address(gateway[1]) not in network:
        raise RuntimeError('Discovery requires a directly attached private IPv4 network.')
    return dict(interface=interface, gateway=gateway[1], address=address[1],
                mac=mac[1] if mac else None, cidr=str(network))


def parse_neighbors(output, network):
    subnet = ipaddress.ip_network(network['cidr'])
    result = {}
    for line in output.splitlines():
        match = re.search(r'\(([\d.]+)\) at ([0-9a-f:]+) on (\S+)', line)
        if not match or match[3] != network['interface']:
            continue
        address = ipaddress.ip_address(match[1])
        parts = match[2].split(':')
        if len(parts) != 6 or any(len(part) > 2 for part in parts):
            continue
        mac = ':'.join(part.zfill(2) for part in parts)
        if address not in subnet or address in (subnet.network_address, subnet.broadcast_address) or int(parts[0], 16) & 1:
            continue
        result[str(address)] = mac
    return result


def responds(address):
    try:
        command(['/sbin/ping', '-n', '-c', '1', '-W', '1000', address], timeout=2)
        return address
    except (OSError, subprocess.SubprocessError):
        return None


def hostname(address):
    try:
        return command([sys.executable, '-c',
                        'import socket,sys; print(socket.gethostbyaddr(sys.argv[1])[0])', address], timeout=2).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def discover():
    network = local_network()
    subnet = ipaddress.ip_network(network['cidr'])
    before = parse_neighbors(command(['/usr/sbin/arp', '-an']), network)
    # Avoid unexpectedly sweeping large office networks.
    limited = subnet.num_addresses > 256
    targets = list(before) if limited else [str(ip) for ip in subnet.hosts()]
    targets = sorted(set(targets + [network['gateway']]) - {network['address']})
    with ThreadPoolExecutor(max_workers=16) as pool:
        live = set(filter(None, pool.map(responds, targets)))
    if local_network() != network:
        raise RuntimeError('Network changed during discovery; retry on the new network.')
    neighbors = parse_neighbors(command(['/usr/sbin/arp', '-an']), network)
    addresses = sorted(set(neighbors) | live | {network['address']}, key=ipaddress.ip_address)
    with ThreadPoolExecutor(max_workers=16) as pool:
        names = dict(zip(addresses, pool.map(hostname, addresses)))
    observed = time.time()
    devices = []
    for address in addresses:
        local = address == network['address']
        devices.append(dict(ip=address, mac=network['mac'] if local else neighbors.get(address),
            hostname=socket.gethostname() if local else names[address],
            role='This Mac' if local else 'Router' if address == network['gateway'] else 'Device',
            evidence='Local interface' if local else 'Ping reply' if address in live else 'Neighbor cache',
            last_detected=observed, last_response=observed if local or address in live else None))
    network['key'] = network['cidr'] + '|' + (neighbors.get(network['gateway']) or network['gateway'])
    return dict(network=network, devices=devices, scanned_at=observed,
                note='Large subnet: checked cached neighbors and router only.' if limited else 'Scanned local IPv4 subnet.')
