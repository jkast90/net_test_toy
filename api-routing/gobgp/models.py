"""
GoBGP API Models

This module imports shared models from common_models and can define
GoBGP-specific models if needed in the future.
"""

# Import all shared models from common_models
from common_models import (
    BmpServerConfig,
    EventWebhook,
    FlowSpecAction,
    FlowSpecMatch,
    FlowSpecRule,
    NeighborAttributes,
    PolicyDefinition,
    PolicyTerm,
    PrefixListDefinition,
    RouteAttributes,
)

# Re-export for backward compatibility
__all__ = [
    "RouteAttributes",
    "NeighborAttributes",
    "PolicyTerm",
    "PolicyDefinition",
    "PrefixListDefinition",
    "FlowSpecMatch",
    "FlowSpecAction",
    "FlowSpecRule",
    "BmpServerConfig",
    "EventWebhook",
]
