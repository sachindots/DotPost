// Row types mirroring supabase/migrations/*.sql. Timestamps arrive as ISO strings.

export type Platform = 'youtube' | 'instagram' | 'x' | 'linkedin';
export const PLATFORMS: Platform[] = ['youtube', 'instagram', 'x', 'linkedin'];
export type AgentPower = 'drafts' | 'queue';
export type PostStatus = 'idea' | 'draft' | 'scheduled' | 'posted' | 'failed' | 'cancelled';
export type TargetStatus =
  | 'draft'
  | 'scheduled'
  | 'posting'
  | 'platform_scheduled'
  | 'posted'
  | 'failed'
  | 'held'
  | 'cancelled';
export type Actor = 'owner' | 'claude_code' | 'builtin_agent';

export type PlatformEnabled = Partial<Record<Platform, boolean>>;

export interface BestTimeSlot {
  dow: number; // 0 = Monday ... 6 = Sunday
  hour: number;
  minute: number;
  score?: number;
}
export type BestTimes = Partial<Record<Platform, BestTimeSlot[]>>;

export interface Settings {
  id: number;
  paused: boolean;
  platform_enabled: PlatformEnabled;
  fallback_time: string; // "19:30:00"
  timezone: string;
  quiet_hours: unknown | null;
  model_provider: string | null;
  x_monthly_limit_usd: number | string;
  x_spend_month_usd: number | string;
  best_times: BestTimes;
  agent_enabled: boolean;
  created_at: string;
  updated_at: string;
}

// Only the columns the dashboard is granted (never credentials_encrypted).
export const ACCOUNT_COLUMNS =
  'id, platform, handle, external_id, display_name, token_expires_at, enabled, agent_power, created_at, updated_at';
export interface Account {
  id: string;
  platform: Platform;
  handle: string;
  external_id: string | null;
  display_name: string | null;
  token_expires_at: string | null;
  enabled: boolean;
  agent_power: AgentPower;
  created_at: string;
  updated_at: string;
}

export interface MediaItem {
  kind: 'video' | 'image';
  url: string | null;
  drive_file_id: string | null;
  mime_type: string | null;
}

export interface Post {
  id: string;
  base_text: string;
  media: MediaItem[];
  thread: unknown[];
  status: PostStatus;
  created_by: Actor;
  created_at: string;
  updated_at: string;
}

export interface PostTarget {
  id: string;
  post_id: string;
  account_id: string;
  text_override: string | null;
  first_comment: string | null;
  options: Record<string, unknown>;
  scheduled_at: string;
  next_attempt_at: string;
  status: TargetStatus;
  retry_count: number;
  last_error: string | null;
  platform_post_id: string | null;
  platform_url: string | null;
  cost_usd: number | string;
  posted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Comment {
  id: string;
  target_id: string;
  platform_comment_id: string;
  author: string | null;
  body: string | null;
  reply_draft: string | null;
  reply_status: 'none' | 'drafted' | 'approved' | 'sent' | 'rejected';
  account_id: string | null;
  commented_at: string | null;
  reply_platform_id: string | null;
  sent_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PostStat {
  target_id: string;
  captured_on: string; // YYYY-MM-DD
  views: number | null;
  likes: number | null;
  comments: number | null;
  shares: number | null;
  saves: number | null;
  watch_time_s: number | null;
  extra: unknown | null;
  created_at: string;
}

export interface AccountStat {
  account_id: string;
  captured_on: string;
  followers: number | null;
  reach: number | null;
  extra: unknown | null;
  created_at: string;
}

export interface ShortLink {
  code: string;
  target_url: string;
  post_id: string | null;
  clicks: number;
  created_at: string;
}

export interface LinkClick {
  id: number;
  code: string;
  clicked_at: string;
  referrer: string | null;
  created_at: string;
}

export type ApprovalKind = 'post' | 'comment_reply' | 'repost';
export interface Approval {
  id: string;
  kind: ApprovalKind;
  item_id: string;
  telegram_message_id: number | null;
  decision: 'approved' | 'rejected' | null;
  decided_at: string | null;
  summary: string | null;
  created_at: string;
}

export interface ActivityLog {
  id: number;
  actor: Actor;
  action: string;
  item_type: string | null;
  item_id: string | null;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface Repost {
  id: string;
  source_target_id: string;
  reason: string | null;
  status: 'suggested' | 'approved' | 'rejected' | 'scheduled';
  new_post_id: string | null;
  created_at: string;
  updated_at: string;
}

// Joined shapes used by the pages.
export type AccountRef = Pick<Account, 'id' | 'platform' | 'handle' | 'enabled'>;
export type TargetWithRefs = PostTarget & {
  posts: Pick<Post, 'id' | 'base_text' | 'media' | 'status' | 'created_by'> | null;
  accounts: AccountRef | null;
};
