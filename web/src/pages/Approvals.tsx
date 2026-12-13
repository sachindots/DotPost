import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, PlatformBadge, StatusChip, errMsg } from '../components';
import { ACTOR_LABEL, firstLineOf } from '../lib/labels';
import {
  decideComment,
  decidePost,
  decideRepost,
  listDraftPosts,
  listDraftedComments,
  listSuggestedReposts,
  type DraftPost,
  type DraftedComment,
  type SuggestedRepost,
} from '../lib/queries';
import { formatDateTime } from '../lib/time';

interface Data {
  posts: DraftPost[];
  comments: DraftedComment[];
  reposts: SuggestedRepost[];
}

export default function Approvals() {
  const { settings, tz } = useApp();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [posts, comments, reposts] = await Promise.all([
        listDraftPosts(),
        listDraftedComments(),
        listSuggestedReposts(),
      ]);
      setData({ posts, comments, reposts });
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(key: string, fn: () => Promise<void>) {
    setBusy(key);
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(null);
    }
  }

  const total = data ? data.posts.length + data.comments.length + data.reposts.length : 0;

  return (
    <section>
      <h1>Approvals</h1>
      <ErrorNote error={error} />
      {!data && !error && <p className="muted">Loading…</p>}
      {data && total === 0 && <Empty>Nothing is waiting for your OK.</Empty>}

      {data && data.posts.length > 0 && (
        <>
          <h2>Posts</h2>
          <div className="stack">
            {data.posts.map((p) => {
              const drafts = p.post_targets.filter((t) => t.status === 'draft');
              return (
                <article key={p.id} className="card">
                  <p className="muted small">
                    Drafted by {ACTOR_LABEL[p.created_by]} · {formatDateTime(new Date(p.created_at), tz)}
                  </p>
                  <p className="full-text">{p.base_text || <em>No text</em>}</p>
                  <ul className="plain">
                    {drafts.map((t) => (
                      <li key={t.id} className="row wrap">
                        {t.accounts && <PlatformBadge platform={t.accounts.platform} />}
                        <span className="handle">@{t.accounts?.handle}</span>
                        <span className="muted small">{formatDateTime(new Date(t.scheduled_at), tz)}</span>
                        <StatusChip status={t.status} />
                        {t.text_override && <span className="small">“{firstLineOf(t.text_override, 60)}”</span>}
                      </li>
                    ))}
                  </ul>
                  <Decide
                    busy={busy === p.id}
                    onApprove={() => run(p.id, () => decidePost(p, 'approved', settings.platform_enabled))}
                    onReject={() => run(p.id, () => decidePost(p, 'rejected', settings.platform_enabled))}
                  />
                </article>
              );
            })}
          </div>
        </>
      )}

      {data && data.comments.length > 0 && (
        <>
          <h2>Replies to comments</h2>
          <div className="stack">
            {data.comments.map((c) => (
              <CommentCard
                key={c.id}
                comment={c}
                busy={busy === c.id}
                onDecide={(decision, reply) => run(c.id, () => decideComment(c, decision, reply))}
              />
            ))}
          </div>
        </>
      )}

      {data && data.reposts.length > 0 && (
        <>
          <h2>Post again</h2>
          <div className="stack">
            {data.reposts.map((r) => {
              const src = r.source;
              const text = src?.text_override?.trim() ? src.text_override : src?.posts?.base_text ?? '';
              return (
                <article key={r.id} className="card">
                  <p className="row wrap">
                    {src?.accounts && <PlatformBadge platform={src.accounts.platform} />}
                    <span className="handle">@{src?.accounts?.handle}</span>
                    {src?.posted_at && (
                      <span className="muted small">First posted {formatDateTime(new Date(src.posted_at), tz)}</span>
                    )}
                  </p>
                  <p className="full-text">{text || <em>No text</em>}</p>
                  {r.reason && (
                    <p className="small">
                      <strong>Why:</strong> {r.reason}
                    </p>
                  )}
                  <Decide
                    busy={busy === r.id}
                    onApprove={() => run(r.id, () => decideRepost(r, 'approved'))}
                    onReject={() => run(r.id, () => decideRepost(r, 'rejected'))}
                  />
                </article>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

function CommentCard(props: {
  comment: DraftedComment;
  busy: boolean;
  onDecide: (d: 'approved' | 'rejected', reply: string) => void;
}) {
  const c = props.comment;
  const [reply, setReply] = useState(c.reply_draft ?? '');
  const t = c.post_targets;
  const on = t?.text_override?.trim() ? t.text_override : t?.posts?.base_text ?? '';
  return (
    <article className="card">
      <p className="row wrap small">
        {t?.accounts && <PlatformBadge platform={t.accounts.platform} />}
        <span className="muted">On “{firstLineOf(on, 70)}”</span>
      </p>
      <blockquote className="quote">
        <strong>{c.author || 'Someone'}:</strong> {c.body}
      </blockquote>
      <label className="field">
        <span>Your reply</span>
        <textarea rows={3} value={reply} onChange={(e) => setReply(e.target.value)} />
      </label>
      <Decide
        busy={props.busy}
        approveDisabled={!reply.trim()}
        onApprove={() => props.onDecide('approved', reply)}
        onReject={() => props.onDecide('rejected', reply)}
      />
    </article>
  );
}

function Decide(props: { busy: boolean; approveDisabled?: boolean; onApprove: () => void; onReject: () => void }) {
  return (
    <div className="row">
      <button className="btn btn-primary" disabled={props.busy || props.approveDisabled} onClick={props.onApprove}>
        Approve
      </button>
      <button className="btn" disabled={props.busy} onClick={props.onReject}>
        Reject
      </button>
    </div>
  );
}
