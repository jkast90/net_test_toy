import type { TopologyNode } from "../../types/topology";

// Helper function to calculate link midpoint (exported for use in tooltip layer)
export const calculateLinkMidpoint = (
  sourceNode: TopologyNode,
  targetNode: TopologyNode,
  offset: number = 0,
): { midX: number; midY: number } => {
  const x1 = sourceNode.position.x;
  const y1 = sourceNode.position.y;
  const x2 = targetNode.position.x;
  const y2 = targetNode.position.y;

  const dx = x2 - x1;
  const dy = y2 - y1;
  const length = Math.sqrt(dx * dx + dy * dy);

  const perpX = -dy / length;
  const perpY = dx / length;

  const offsetX = perpX * offset;
  const offsetY = perpY * offset;

  const controlX = (x1 + x2) / 2 + offsetX;
  const controlY = (y1 + y2) / 2 + offsetY;

  // Calculate actual midpoint on the curve (not the control point)
  // For quadratic Bezier at t=0.5: P(0.5) = 0.25*P0 + 0.5*P1 + 0.25*P2
  const t = 0.5;
  const midX = (1 - t) * (1 - t) * x1 + 2 * (1 - t) * t * controlX + t * t * x2;
  const midY = (1 - t) * (1 - t) * y1 + 2 * (1 - t) * t * controlY + t * t * y2;

  return { midX, midY };
};
