"""
Topology-related data models
"""

from datetime import datetime

from pydantic import BaseModel, Field


class TopologyConfig(BaseModel):
    """Network topology configuration"""

    name: str = Field(..., description="Topology name")
    description: str | None = Field(default=None, description="Topology description")
    active: bool = Field(default=False, description="Is topology active")
    created_at: datetime | None = Field(default=None, description="Creation timestamp")
    updated_at: datetime | None = Field(default=None, description="Last update timestamp")
