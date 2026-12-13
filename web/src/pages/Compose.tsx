import { useMemo, useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, PlatformBadge, errMsg } from '../components';
import { nextBestSlot } from '../lib/bestTime';
import { LIMITS, PLATFORM_LABEL, adaptCaption, charCount, type Adapted } from '../lib/caption';
import { parseMedia } from '../lib/media';
import { readyStatus } from '../lib/moves';
import { createPost } from '../lib/queries';
import { formatDateTime, fromLocalInput, toLocalInput } from '../lib/time';
import type { Account, Platform } from '../lib/types';
import { href } from '../router';

export default function Compose() {
  const { accounts, settings, tz } = useApp();
  const usable = useMemo(() => accounts.filter((a) => a.enabled), [accounts]);

  const [text, setText] = useState('');
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [overrides, setOverrides] = useState<Record<string, string | undefined>>({});
  const [comments, setComments] = useState<Record<string, string>>({});
  const [mediaRef, setMediaRef] = useState('');
  const [mediaKind, setMediaKind] = useState<'video' | 'image'>('video');
  const [when, setWhen] = useState('');
  const [bestNote, setBestNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const selected = usable.filter((a) => picked.has(a.id));
  const textFor = (a: Account) => overrides[a.id] ?? text;
  const adapted = selected.map((a) => ({ account: a, a: adaptCaption(a.platform, textFor(a)) }));

  function toggle(id: string) {
    setPicked((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }

  function fillBestTime() {
    const platforms = [...new Set(selected.map((a) => a.platform))];
    const slot = nextBestSlot({
      platforms,
      bestTimes: settings.best_times,
      fallbackTime: settings.fallback_time,
      tz,
      now: new Date(),
    });
    setWhen(toLocalInput(slot.at, tz));
    setBestNote(
      slot.source === 'best' && slot.platform
        ? `A good time for ${PLATFORM_LABEL[slot.platform]}.`
        : 'Your usual posting time (no best times learned yet).',
    );
  }

  async function save() {
    setError(null);
    setSaved(null);
    if (selected.length === 0) return setError('Pick at least one account.');
    const media = parseMedia(mediaRef, mediaKind);
    if (!media.ok) return setError(media.reason);
    if (!text.trim() && !media.item) return setError('Write a caption or add media.');
    const at = fromLocalInput(when, tz);
    if (!at) return setError('Pick a date and time.');
    if (at.getTime() <= Date.now()) return setError('Pick a time in the future.');
    const bad = adapted.find((x) => x.a.tooLong);
    if (bad) return setError(`Too long for ${PLATFORM_LABEL[bad.account.platform]}: ${bad.a.warnings.join(' ')}`);

    setSaving(true);
    try {
      await createPost({
        baseText: text,
        media: media.item ? [media.item] : [],
        scheduledAt: at,
        platformEnabled: settings.platform_enabled,
        now: new Date(),
        targets: selected.map((a) => {
          const o = overrides[a.id];
          return {
            account: a,
            text_override: o !== undefined && o.trim() && o !== text ? o : null,
            first_comment: comments[a.id]?.trim() || null,
          };
        }),
      });
      setSaved(`Saved for ${formatDateTime(at, tz)}.`);
      setText('');
      setPicked(new Set());
      setOverrides({});
      setComments({});
      setMediaRef('');
      setWhen('');
      setBestNote(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="compose">
      <h1>New post</h1>
      {saved && (
        <p className="note note-ok" role="status">
          {saved} <a href={href('/')}>See the week</a>
        </p>
      )}

      <label className="field">
        <span>Caption</span>
        <textarea
          rows={6}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Write once. Each platform's preview shows how it fits."
        />
        <small className="muted">{charCount(text.trim())} characters</small>
      </label>

      <fieldset className="field">
        <legend>Post to</legend>
        {usable.length === 0 ? (
          <Empty>No accounts are switched on. Turn one on in Settings.</Empty>
        ) : (
          <div className="toggles">
            {usable.map((a) => (
              <label key={a.id} className={`toggle${picked.has(a.id) ? ' is-on' : ''}`}>
                <input type="checkbox" checked={picked.has(a.id)} onChange={() => toggle(a.id)} />
                <PlatformBadge platform={a.platform} /> @{a.handle}
              </label>
            ))}
          </div>
        )}
      </fieldset>

      {adapted.length > 0 && (
        <div className="previews">
          {adapted.map(({ account, a }) => (
            <Preview
              key={account.id}
              account={account}
              adapted={a}
              heldBecauseOff={readyStatus(settings.platform_enabled, account.platform, account.enabled) === 'held'}
              override={overrides[account.id]}
              onOverride={(v) => setOverrides((o) => ({ ...o, [account.id]: v }))}
              baseText={text}
              comment={comments[account.id] ?? ''}
              onComment={(v) => setComments((c) => ({ ...c, [account.id]: v }))}
            />
          ))}
        </div>
      )}

      <fieldset className="field">
        <legend>Media (optional)</legend>
        <div className="row wrap">
          <input
            className="grow"
            type="text"
            value={mediaRef}
            onChange={(e) => setMediaRef(e.target.value)}
            placeholder="Google Drive file id or public link"
            aria-label="Google Drive file id or public link"
          />
          <select value={mediaKind} onChange={(e) => setMediaKind(e.target.value as 'video' | 'image')} aria-label="Media kind">
            <option value="video">Video</option>
            <option value="image">Image</option>
          </select>
        </div>
      </fieldset>

      <fieldset className="field">
        <legend>When ({tz})</legend>
        <div className="row wrap">
          <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} aria-label="Date and time" />
          <button type="button" className="btn" onClick={fillBestTime}>
            Best time
          </button>
        </div>
        {bestNote && <small className="muted">{bestNote}</small>}
      </fieldset>

      <ErrorNote error={error} />
      <div className="row">
        <button className="btn btn-primary" onClick={() => void save()} disabled={saving}>
          {saving ? 'Saving…' : 'Schedule post'}
        </button>
      </div>
    </section>
  );
}

function Preview(props: {
  account: Account;
  adapted: Adapted;
  heldBecauseOff: boolean;
  override: string | undefined;
  onOverride: (v: string | undefined) => void;
  baseText: string;
  comment: string;
  onComment: (v: string) => void;
}) {
  const { account, adapted: a } = props;
  const p: Platform = account.platform;
  const editing = props.override !== undefined;
  return (
    <div className={`card preview${a.tooLong ? ' is-bad' : ''}`}>
      <div className="row spread">
        <span className="row">
          <PlatformBadge platform={p} /> <span className="handle">@{account.handle}</span>
        </span>
        <Counter adapted={a} />
      </div>
      {props.heldBecauseOff && (
        <p className="note small">{PLATFORM_LABEL[p]} is switched off, so this one will wait on hold.</p>
      )}
      {p === 'youtube' ? (
        <div className="yt">
          <div className="small muted">Title ({charCount(a.title ?? '')}/{LIMITS.youtubeTitle})</div>
          <div className="yt-title">{a.title || <em className="muted">No title yet</em>}</div>
          <div className="small muted">Description</div>
          <div className="preview-text">{a.text || <em className="muted">Empty</em>}</div>
        </div>
      ) : (
        <div className="preview-text">{a.text || <em className="muted">Empty</em>}</div>
      )}
      {a.warnings.map((w) => (
        <p key={w} className="warn small">
          {w}
        </p>
      ))}
      {editing ? (
        <label className="field">
          <span className="row spread">
            <span>Text for {PLATFORM_LABEL[p]}</span>
            <button type="button" className="link" onClick={() => props.onOverride(undefined)}>
              Use the main caption
            </button>
          </span>
          <textarea rows={4} value={props.override} onChange={(e) => props.onOverride(e.target.value)} />
        </label>
      ) : (
        <button type="button" className="link" onClick={() => props.onOverride(props.baseText)}>
          Edit for this platform
        </button>
      )}
      <label className="field">
        <span>First comment (optional)</span>
        <input type="text" value={props.comment} onChange={(e) => props.onComment(e.target.value)} />
      </label>
    </div>
  );
}

function Counter({ adapted: a }: { adapted: Adapted }) {
  if (a.platform === 'x') {
    return <span className={`count${a.remaining < 0 ? ' over' : ''}`}>{a.remaining} left</span>;
  }
  if (a.platform === 'instagram') {
    return (
      <span className={`count${a.tooLong ? ' over' : ''}`}>
        {a.length}/{a.limit} · {a.hashtags}/{LIMITS.instagramHashtags} tags
      </span>
    );
  }
  return (
    <span className={`count${a.remaining < 0 ? ' over' : ''}`}>
      {a.length}/{a.limit}
    </span>
  );
}
