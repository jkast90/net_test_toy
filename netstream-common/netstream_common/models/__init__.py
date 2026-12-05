"""
Shared data models for NetStream services
"""

from .bgp import NeighborAttributes, PolicyDefinition, RouteAttributes
from .container import DaemonConfig, HostConfig
from .network import InterfaceConfig, NetworkConfig
from .topology import TopologyConfig

__all__ = [
    "RouteAttributes",
    "NeighborAttributes",
    "PolicyDefinition",
    "DaemonConfig",
    "HostConfig",
    "NetworkConfig",
    "InterfaceConfig",
    "TopologyConfig",
]
