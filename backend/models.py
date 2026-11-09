"""Validated wire format for the single local monitoring agent."""
import ipaddress
import re
from typing import Annotated, Literal
from uuid import UUID
from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator, AfterValidator, SecretStr

Text = Annotated[str, Field(min_length=1, max_length=255)]
Number = Annotated[float, Field(ge=0, allow_inf_nan=False)]


def ipv4(value):
    return str(ipaddress.IPv4Address(value))


def mac_address(value):
    if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', value):
        raise ValueError('Expected a six-octet MAC address')
    return value.lower()


IPv4 = Annotated[Text, AfterValidator(ipv4)]
MAC = Annotated[Text, AfterValidator(mac_address)]


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Ping(Model):
    target: Text
    status: Literal['healthy', 'degraded', 'unreachable', 'error']
    latency_ms: Number | None
    packet_loss_percent: Annotated[float, Field(ge=0, le=100)] | None
    error: Annotated[str, Field(max_length=4000)] | None = None

    @model_validator(mode='after')
    def valid_measurements(self):
        if self.status in ('healthy', 'degraded') and (self.latency_ms is None or self.packet_loss_percent is None):
            raise ValueError('Successful ping requires measurements')
        loss = self.packet_loss_percent
        if self.status == 'healthy' and loss != 0:
            raise ValueError('Healthy ping requires zero packet loss')
        if self.status == 'degraded' and not (loss is not None and 0 < loss < 100):
            raise ValueError('Degraded ping requires partial packet loss')
        if self.status == 'unreachable' and (loss != 100 or self.latency_ms is not None):
            raise ValueError('Unreachable ping requires total loss and no latency')
        if self.status == 'error' and (loss is not None or self.latency_ms is not None):
            raise ValueError('Failed probe cannot supply measurements')
        return self


class DNS(Model):
    target: Text
    status: Literal['healthy', 'error']
    resolution_ms: Number | None
    addresses: list[Text] = Field(max_length=100)
    error: Annotated[str, Field(max_length=4000)] | None = None

    @model_validator(mode='after')
    def valid_measurements(self):
        if self.status == 'healthy' and self.resolution_ms is None:
            raise ValueError('Successful DNS requires a measurement')
        if self.status == 'healthy' and not self.addresses:
            raise ValueError('Successful DNS requires resolved addresses')
        for address in self.addresses:
            ipaddress.ip_address(address)
        if self.status == 'error' and (self.resolution_ms is not None or self.addresses):
            raise ValueError('Failed DNS cannot supply measurements or addresses')
        return self


class Event(Model):
    event_id: UUID
    location: Text | None = None
    ping_host: Text = '1.1.1.1'
    dns_host: Text = 'example.com'
    interval: Annotated[float, Field(ge=1, le=86400)] = 30


class Metrics(Event):
    timestamp: AwareDatetime
    ping: Ping
    dns: DNS
    interrupted: bool = False

    @model_validator(mode='after')
    def matching_targets(self):
        if self.ping.target != self.ping_host or self.dns.target != self.dns_host:
            raise ValueError('Probe targets must match agent configuration')
        if (self.timestamp - datetime.now(timezone.utc)).total_seconds() > 300:
            raise ValueError('Timestamp is too far in the future')
        return self


class Network(Model):
    interface: Text
    gateway: IPv4
    address: IPv4
    mac: MAC | None
    cidr: Text
    key: Text

    @model_validator(mode='after')
    def valid_network(self):
        subnet = ipaddress.IPv4Network(self.cidr)
        for value in (self.gateway, self.address):
            address = ipaddress.IPv4Address(value)
            if address not in subnet or address in (subnet.network_address, subnet.broadcast_address):
                raise ValueError('Network addresses must be usable hosts in the subnet')
        return self


class Device(Model):
    ip: IPv4
    mac: MAC | None
    hostname: Text | None
    role: Literal['This Mac', 'Router', 'Device']
    evidence: Literal['Local interface', 'Ping reply', 'Neighbor cache']
    last_detected: Number
    last_response: Number | None


class Scan(Model):
    network: Network
    devices: list[Device] = Field(max_length=4096)
    scanned_at: Number
    note: Annotated[str, Field(max_length=1000)]

    @model_validator(mode='after')
    def consistent_scan(self):
        if self.scanned_at > datetime.now(timezone.utc).timestamp() + 300:
            raise ValueError('Scan timestamp is too far in the future')
        subnet = ipaddress.IPv4Network(self.network.cidr)
        addresses, identities = set(), set()
        for device in self.devices:
            address = ipaddress.IPv4Address(device.ip)
            if address not in subnet or address in (subnet.network_address, subnet.broadcast_address):
                raise ValueError('Device must be a usable host in the scanned subnet')
            identity = device.mac or device.ip
            if device.ip in addresses or identity in identities:
                raise ValueError('Duplicate device address or identity')
            addresses.add(device.ip)
            identities.add(identity)
            if device.last_detected > self.scanned_at:
                raise ValueError('Detection cannot follow the scan timestamp')
            if device.last_response is not None and device.last_response > device.last_detected:
                raise ValueError('Response cannot follow detection')
        return self


class Devices(Event):
    scan: Scan | None = None
    error: Annotated[str, Field(max_length=4000)] | None = None
    request_id: int | None = Field(default=None, ge=1)

    @model_validator(mode='after')
    def result_required(self):
        if (self.scan is None) == (self.error is None):
            raise ValueError('Provide a scan or a discovery error')
        return self


class Enrollment(Model):
    name: Text
    location: Text
    ttl_seconds: Annotated[int, Field(ge=30, le=3600)] = 600


class EnrollmentExchange(Model):
    enrollment_token: SecretStr = Field(min_length=32, max_length=512)
