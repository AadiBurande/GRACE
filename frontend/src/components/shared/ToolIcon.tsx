/**
 * ToolIcon — fixed icon-per-tool mapping, consistent everywhere.
 *
 * graph  = GitBranch
 * vector = Search
 * vision = Image
 */

import { GitBranch, Search, Image } from 'lucide-react';
import type { ToolName } from '../../api/types';

interface ToolIconProps {
  tool: ToolName;
  size?: number;
  className?: string;
}

const toolIcons = {
  graph: GitBranch,
  vector: Search,
  vision: Image,
} as const;

const toolLabels: Record<ToolName, string> = {
  graph: 'Graph Query',
  vector: 'Vector Search',
  vision: 'Vision Analysis',
};

export function ToolIcon({ tool, size = 16, className }: ToolIconProps) {
  const Icon = toolIcons[tool];
  // Decorative: every usage sits next to the tool's name or inside a labelled control
  return <Icon size={size} className={className} aria-hidden="true" />;
}

export { toolLabels };
