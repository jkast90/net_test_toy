"""
BGP-related data models
"""

from typing import Any

from pydantic import BaseModel, Field


class RouteAttributes(BaseModel):
    """BGP route attributes"""

    prefix: str = Field(..., description="IP prefix (e.g., '10.0.0.0')")
    cidr: int = Field(..., description="CIDR notation (e.g., 24)")
    next_hop: str | None = Field(default=None, description="Next hop IP address")
    origin: str | None = Field(default="IGP", description="BGP origin (IGP, EGP, INCOMPLETE)")
    as_path: str | None = Field(default=None, description="AS path")
    local_pref: int | None = Field(default=None, description="Local preference")
    med: int | None = Field(default=None, description="Multi-exit discriminator")
    community: str | None = Field(default=None, description="BGP community")
    ext_community: str | None = Field(default=None, description="Extended community")


class NeighborAttributes(BaseModel):
    """BGP neighbor configuration"""

    ip: str = Field(..., description="Neighbor IP address")
    remote_asn: int = Field(..., description="Remote AS number")
    local_asn: int | None = Field(default=None, description="Local AS number (defaults to router ASN)")
    description: str | None = Field(default=None, description="Neighbor description")
    route_reflector_client: bool = Field(default=False, description="Is route reflector client")
    ebgp_multihop: int | None = Field(default=None, description="EBGP multihop TTL")
    update_source: str | None = Field(default=None, description="Update source interface/IP")


class PolicyDefinition(BaseModel):
    """BGP routing policy"""

    name: str = Field(..., description="Policy name")
    statements: list[dict[str, Any]] = Field(default_factory=list, description="Policy statements")
    default_action: str = Field(default="reject", description="Default action (accept/reject)")


class PrefixListEntry(BaseModel):
    """Prefix list entry"""

    prefix: str
    cidr: int
    action: str = Field(default="permit", description="permit or deny")
    ge: int | None = Field(default=None, description="Greater than or equal to")
    le: int | None = Field(default=None, description="Less than or equal to")


class PrefixListDefinition(BaseModel):
    """Prefix list definition"""

    name: str
    entries: list[PrefixListEntry] = Field(default_factory=list)
