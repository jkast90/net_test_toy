"""
Pydantic Models for Container Management API
"""

from pydantic import BaseModel


class CreateDaemonRequest(BaseModel):
    daemon_type: str  # gobgp, frr, exabgp
    name: str
    asn: int
    router_id: str
    ip_address: str | None = None  # Auto-assign if not provided
    api_port: int | None = None  # Auto-assign if not provided


class CreateHostRequest(BaseModel):
    name: str
    gateway_daemon: str
    gateway_ip: str
    container_ip: str | None = None  # Auto-assign if not provided
    loopback_ip: str
    loopback_network: str = "24"
    network: str | None = "netstream_lab_builder_network"  # Network to connect to
    topology_name: str | None = None  # Topology to associate with (uses active if not provided)


class UpdateDaemonRequest(BaseModel):
    asn: int | None = None
    router_id: str | None = None
    ip_address: str | None = None


class UpdateHostRequest(BaseModel):
    gateway_daemon: str | None = None
    gateway_ip: str | None = None
    loopback_ip: str | None = None
    loopback_network: str | None = None
    container_ip: str | None = None


class ExecCommandRequest(BaseModel):
    command: str


class CreateNetworkRequest(BaseModel):
    name: str
    subnet: str
    gateway: str
    driver: str = "bridge"


class ConnectNetworkRequest(BaseModel):
    ipv4_address: str | None = None


class AddIpToInterfaceRequest(BaseModel):
    ipv4_address: str
    netmask: str = "24"


class NetFlowConfig(BaseModel):
    """NetFlow/IPFIX configuration for BGP daemons"""

    enabled: bool = True
    collector_address: str  # NetFlow collector IP
    collector_port: int = 2055  # Standard NetFlow port
    version: int = 9  # NetFlow version (5, 9, or 10/IPFIX)
    source_address: str | None = None  # Source IP for NetFlow packets
    sampling_rate: int | None = 1  # 1 = no sampling
    active_timeout: int | None = 60  # Active flow timeout in seconds
    inactive_timeout: int | None = 15  # Inactive flow timeout in seconds
    template_refresh_interval: int | None = 600  # Template refresh interval for v9/IPFIX


class ConfigureBMPRequest(BaseModel):
    """Request model for configuring BMP on a daemon"""

    bmp_address: str | None = None  # BMP server address (auto-discovered if not provided)
    bmp_port: int = 11019  # BMP server port
