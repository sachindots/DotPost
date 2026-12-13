// Every read and write the dashboard makes. All go straight to Supabase with the
// owner's session; row-level security does the access control.
import { supabase } from './supabase';
import { readyStatus } from './moves';
import {
  ACCOUNT_COLUMNS,
  type Account,
  type AccountStat,
  type ActivityLog,
  type Actor,
  type AgentPower,
  type ApprovalKind,
  type Comment,
  type MediaItem,
  type Platform,
  type PlatformEnabled,
  type Post,
  type PostStat,
  type PostTarget,
  type Repost,
  type Settings,
  type TargetStatus,
  type TargetWithRefs,
} from './types';

type Res<T> = { data: T | null; error: { message: string } | null };

function must<T>(res: Res<T>): T {
  if (res.error) throw new Error(res.error.message);
  return res.data as T;
}

/** For updates: RLS turns a forbidden update into "0 rows", so check something changed. */
function mustChange(res: Res<unknown[]>): void {
  const rows = must(res);
  if (!rows || rows.length === 0) throw new Error("Nothing was changed. It may have been changed or removed already.");
}

const PAGE = 1000;
async function fetchAll<T>(page: (from: number, to: number) => PromiseLike<Res<T[]>>): Promise<T[]> {
  const out: T[] = [];
  for (let from = 0; ; from += PAGE) {
    const rows = must(await page(from, from + PAGE - 1)) ?? [];
    out.push(...rows);
    if (rows.length < PAGE) return out;
  }
}

const TARGET_REFS = `*, posts(id, base_text, media, status, created_by), accounts(id, platform, handle, enabled)`;

// Settings ---------------------------------------------------------------------

/** The single settings row, or null when RLS hides it (the account is not allowed). */
export async function getSettings(): Promise<Settings | null> {
  return must(await supabase.from('settings').select('*').eq('id', 1).maybeSingle()) as Settings | null;
}

export async function updateSettings(
  patch: Partial<Pick<Settings, 'paused' | 'platform_enabled' | 'agent_enabled'>>,
): Promise<void> {
  mustChange(await supabase.from('settings').update(patch).eq('id', 1).select('id'));
  await logActivity('update_settings', 'settings', '1', patch as Record<string, unknown>);
}

// Accounts (only enabled and agent_power may change) ------------------------------

export async function listAccounts(): Promise<Account[]> {
  return must(
    await supabase.from('accounts').select(ACCOUNT_COLUMNS).order('platform').order('handle'),
  ) as unknown as Account[];
}

export async function updateAccount(
  id: string,
  patch: { enabled?: boolean; agent_power?: AgentPower },
): Promise<void> {
  mustChange(await supabase.from('accounts').update(patch).eq('id', id).select('id'));
  await logActivity('update_account', 'account', id, patch);
}

// Activity log ----------------------------------------------------------------------

export async function logActivity(
  action: string,
  itemType: string | null,
  itemId: string | null,
  detail: Record<string, unknown> = {},
): Promise<void> {
  // The log is a record, not part of the change: a failed log write doesn't undo anything.
  const { error } = await supabase
    .from('activity_log')
    .insert({ actor: 'owner', action, item_type: itemType, item_id: itemId, detail });
  if (error) console.warn('activity_log insert failed:', error.message);
}

export async function listActivity(actor: Actor | null): Promise<ActivityLog[]> {
  let q = supabase.from('activity_log').select('*').order('created_at', { ascending: false }).limit(100);
  if (actor) q = q.eq('actor', actor);
  return must(await q) as ActivityLog[];
}

// Calendar --------------------------------------------------------------------------

export async function listTargetsBetween(start: Date, end: Date): Promise<TargetWithRefs[]> {
  return fetchAll<TargetWithRefs>((from, to) =>
    supabase
      .from('post_targets')
      .select(TARGET_REFS)
      .gte('scheduled_at', start.toISOString())
      .lt('scheduled_at', end.toISOString())
      .neq('status', 'cancelled')
      .order('scheduled_at')
      .range(from, to) as unknown as PromiseLike<Res<TargetWithRefs[]>>,
  );
}

export async function updateTarget(
  id: string,
  patch: Partial<PostTarget>,
  action: string,
  detail: Record<string, unknown> = {},
): Promise<void> {
  mustChange(await supabase.from('post_targets').update(patch).eq('id', id).select('id'));
  await logActivity(action, 'post_target', id, detail);
}

// Compose ---------------------------------------------------------------------------

export interface NewTarget {
  account: Account;
  text_override: string | null;
  first_comment: string | null;
}

export async function createPost(input: {
  baseText: string;
  media: MediaItem[];
  scheduledAt: Date;
  targets: NewTarget[];
  platformEnabled: PlatformEnabled;
  now: Date;
}): Promise<string> {
  const post = must(
    await supabase
      .from('posts')
      .insert({
        base_text: input.baseText,
        media: input.media,
        thread: [],
        status: 'scheduled',
        created_by: 'owner',
      })
      .select('id')
      .single(),
  ) as { id: string };

  const scheduled = input.scheduledAt.toISOString();
  const rows = input.targets.map((t) => ({
    post_id: post.id,
    account_id: t.account.id,
    text_override: t.text_override,
    first_comment: t.first_comment,
    options: {},
    scheduled_at: scheduled,
    next_attempt_at: t.account.platform === 'youtube' ? input.now.toISOString() : scheduled,
    status: readyStatus(input.platformEnabled, t.account.platform, t.account.enabled),
  }));
  const { error } = await supabase.from('post_targets').insert(rows);
  if (error) {
    await supabase.from('posts').delete().eq('id', post.id); // don't leave a post with no targets
    throw new Error(error.message);
  }
  await logActivity('create_post', 'post', post.id, { targets: rows.length });
  return post.id;
}

// Approvals -------------------------------------------------------------------------

export type DraftPost = Post & {
  post_targets: (PostTarget & { accounts: Pick<Account, 'id' | 'platform' | 'handle' | 'enabled'> | null })[];
};

export async function listDraftPosts(): Promise<DraftPost[]> {
  const drafts = must(
    await supabase.from('post_targets').select('post_id').eq('status', 'draft').limit(500),
  ) as { post_id: string }[];
  const ids = [...new Set(drafts.map((d) => d.post_id))];
  if (ids.length === 0) return [];
  return must(
    await supabase
      .from('posts')
      .select('*, post_targets(*, accounts(id, platform, handle, enabled))')
      .in('id', ids)
      .order('created_at'),
  ) as unknown as DraftPost[];
}

export type DraftedComment = Comment & {
  post_targets: {
    text_override: string | null;
    posts: { base_text: string } | null;
    accounts: { platform: Platform; handle: string } | null;
  } | null;
};

export async function listDraftedComments(): Promise<DraftedComment[]> {
  return must(
    await supabase
      .from('comments')
      .select('*, post_targets(text_override, posts(base_text), accounts(platform, handle))')
      .eq('reply_status', 'drafted')
      .order('created_at'),
  ) as unknown as DraftedComment[];
}

export type SuggestedRepost = Repost & {
  source: {
    text_override: string | null;
    posted_at: string | null;
    posts: { base_text: string } | null;
    accounts: { platform: Platform; handle: string } | null;
  } | null;
};

export async function listSuggestedReposts(): Promise<SuggestedRepost[]> {
  return must(
    await supabase
      .from('reposts')
      .select('*, source:post_targets(text_override, posted_at, posts(base_text), accounts(platform, handle))')
      .eq('status', 'suggested')
      .order('created_at'),
  ) as unknown as SuggestedRepost[];
}

async function closeApproval(kind: ApprovalKind, itemId: string, decision: 'approved' | 'rejected') {
  const { error } = await supabase
    .from('approvals')
    .update({ decision, decided_at: new Date().toISOString() })
    .eq('kind', kind)
    .eq('item_id', itemId)
    .is('decision', null);
  if (error) throw new Error(error.message);
}

export async function decidePost(
  post: DraftPost,
  decision: 'approved' | 'rejected',
  platformEnabled: PlatformEnabled,
): Promise<void> {
  const drafts = post.post_targets.filter((t) => t.status === 'draft');
  if (decision === 'approved') {
    const byStatus = new Map<TargetStatus, string[]>();
    for (const t of drafts) {
      const s = t.accounts ? readyStatus(platformEnabled, t.accounts.platform, t.accounts.enabled) : 'held';
      byStatus.set(s, [...(byStatus.get(s) ?? []), t.id]);
    }
    for (const [status, ids] of byStatus) {
      must(await supabase.from('post_targets').update({ status }).in('id', ids).eq('status', 'draft'));
    }
    must(await supabase.from('posts').update({ status: 'scheduled' }).eq('id', post.id));
  } else {
    const ids = drafts.map((t) => t.id);
    if (ids.length) {
      must(await supabase.from('post_targets').update({ status: 'cancelled' }).in('id', ids).eq('status', 'draft'));
    }
    // Only cancel the post itself when nothing else of it is still live.
    const others = post.post_targets.filter((t) => t.status !== 'draft' && t.status !== 'cancelled');
    if (others.length === 0) must(await supabase.from('posts').update({ status: 'cancelled' }).eq('id', post.id));
  }
  await closeApproval('post', post.id, decision);
  await logActivity(decision === 'approved' ? 'approve_post' : 'reject_post', 'post', post.id, {
    targets: drafts.length,
  });
}

export async function decideComment(
  comment: Comment,
  decision: 'approved' | 'rejected',
  replyDraft: string,
): Promise<void> {
  const patch =
    decision === 'approved'
      ? { reply_status: 'approved', reply_draft: replyDraft }
      : { reply_status: 'rejected' };
  mustChange(
    await supabase.from('comments').update(patch).eq('id', comment.id).eq('reply_status', 'drafted').select('id'),
  );
  await closeApproval('comment_reply', comment.id, decision);
  await logActivity(decision === 'approved' ? 'approve_reply' : 'reject_reply', 'comment', comment.id, {
    edited: decision === 'approved' && replyDraft !== (comment.reply_draft ?? ''),
  });
}

export async function decideRepost(repost: Repost, decision: 'approved' | 'rejected'): Promise<void> {
  mustChange(
    await supabase
      .from('reposts')
      .update({ status: decision })
      .eq('id', repost.id)
      .eq('status', 'suggested')
      .select('id'),
  );
  await closeApproval('repost', repost.id, decision);
  await logActivity(decision === 'approved' ? 'approve_repost' : 'reject_repost', 'repost', repost.id);
}

// Problems --------------------------------------------------------------------------

export async function listProblems(): Promise<TargetWithRefs[]> {
  return must(
    await supabase
      .from('post_targets')
      .select(TARGET_REFS)
      .in('status', ['failed', 'held'])
      .order('scheduled_at')
      .limit(500),
  ) as unknown as TargetWithRefs[];
}

export async function retryTarget(id: string): Promise<void> {
  await updateTarget(
    id,
    { status: 'scheduled', retry_count: 0, next_attempt_at: new Date().toISOString(), last_error: null },
    'retry_target',
  );
}

export async function cancelTarget(id: string): Promise<void> {
  await updateTarget(id, { status: 'cancelled' }, 'cancel_target');
}

// Reports ---------------------------------------------------------------------------

export type StatWithTarget = PostStat & {
  post_targets: {
    id: string;
    text_override: string | null;
    posts: { base_text: string } | null;
    accounts: { platform: Platform; handle: string } | null;
  } | null;
};

export interface ReportData {
  stats: StatWithTarget[];
  accountStats: AccountStat[];
  posted: { id: string; posted_at: string; accounts: { platform: Platform } | null }[];
  clicks: { code: string; short_links: { target_url: string } | null }[];
}

/** fromDay/toDay are civil dates (inclusive); start/end the week's instants. */
export async function loadReport(fromDay: string, toDay: string, start: Date, end: Date): Promise<ReportData> {
  const [stats, accountStats, posted, clicks] = await Promise.all([
    fetchAll<StatWithTarget>((from, to) =>
      supabase
        .from('post_stats')
        .select(
          'target_id, captured_on, views, likes, comments, shares, saves, post_targets(id, text_override, posts(base_text), accounts(platform, handle))',
        )
        .gte('captured_on', fromDay)
        .lte('captured_on', toDay)
        .order('captured_on')
        .order('target_id')
        .range(from, to) as unknown as PromiseLike<Res<StatWithTarget[]>>,
    ),
    fetchAll<AccountStat>((from, to) =>
      supabase
        .from('account_stats')
        .select('account_id, captured_on, followers')
        .gte('captured_on', fromDay)
        .lte('captured_on', toDay)
        .order('captured_on')
        .order('account_id')
        .range(from, to) as unknown as PromiseLike<Res<AccountStat[]>>,
    ),
    fetchAll<ReportData['posted'][number]>((from, to) =>
      supabase
        .from('post_targets')
        .select('id, posted_at, accounts(platform)')
        .eq('status', 'posted')
        .gte('posted_at', start.toISOString())
        .lt('posted_at', end.toISOString())
        .order('posted_at')
        .range(from, to) as unknown as PromiseLike<Res<ReportData['posted']>>,
    ),
    fetchAll<ReportData['clicks'][number]>((from, to) =>
      supabase
        .from('link_clicks')
        .select('code, short_links(target_url)')
        .gte('clicked_at', start.toISOString())
        .lt('clicked_at', end.toISOString())
        .order('id')
        .range(from, to) as unknown as PromiseLike<Res<ReportData['clicks']>>,
    ),
  ]);
  return { stats, accountStats, posted, clicks };
}
