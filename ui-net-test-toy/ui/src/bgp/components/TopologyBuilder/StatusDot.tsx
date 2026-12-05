/**
 * Status Dot Component
 * Visual indicator for node status (saved/running/down) and BGP session status
 */

import React from "react";
import type { NodeStatus } from "./statusHelpers";

interface StatusDotProps {
  status: NodeStatus;
  style?: React.CSSProperties;
}

export const StatusDot: React.FC<StatusDotProps> = ({ status, style }) => {
  const colors = {
    saved: "#2196F3", // Blue - saved to topology
    running: "#4CAF50", // Green - running/up
    down: "#f44336", // Red - configured but down
    established: "#4CAF50", // Green - BGP session established
    idle: "#FF9800", // Orange - BGP idle
    active: "#FFC107", // Amber - BGP active
    connect: "#2196F3", // Blue - BGP connecting
  };

  const getTitleText = () => {
    switch (status) {
      case "saved":
        return "Saved to topology";
      case "running":
        return "Running";
      case "down":
        return "Not running";
      case "established":
        return "BGP Established";
      case "idle":
        return "BGP Idle";
      case "active":
        return "BGP Active";
      case "connect":
        return "BGP Connecting";
      default:
        return status;
    }
  };

  return (
    <div
      style={{
        width: "8px",
        height: "8px",
        borderRadius: "50%",
        backgroundColor: colors[status],
        border: "1px solid #000",
        boxSizing: "border-box",
        flexShrink: 0,
        ...style,
      }}
      title={getTitleText()}
    />
  );
};
