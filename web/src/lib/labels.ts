import type { Actor, TargetStatus } from './types';

export const STATUS_LABEL: Record<TargetStatus, string> = {
  draft: 'Waiting for your OK',
  scheduled: 'Scheduled',
  posting: 'Posting now',
  platform_scheduled: 'Scheduled on platform',
  posted: 'Posted',
  failed: "Couldn't post",
  held: 'On hold',
  cancelled: 'Cancelled',
};

export const ACTOR_LABEL: Record<Actor, string> = {
  owner: 'You',
  claude_code: 'Claude Code',
  builtin_agent: 'Built-in agent',
};

/** "create_post" -> "Create post" */
export function humanize(action: string): string {
  const s = action.replace(/[_-]+/g, ' ').trim();
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

export function firstLineOf(text: string | null | undefined, max = 90): string {
  const line = (text ?? '').trim().split(/\r?\n/)[0] ?? '';
  return line.length > max ? line.slice(0, max - 1) + '…' : line;
}
