import type { ReactNode } from 'react';
import { PLATFORM_LABEL } from './lib/caption';
import { STATUS_LABEL } from './lib/labels';
import type { Platform, TargetStatus } from './lib/types';

export function PlatformBadge({ platform }: { platform: Platform }) {
  return <span className={`badge badge-${platform}`}>{PLATFORM_LABEL[platform]}</span>;
}

export function StatusChip({ status }: { status: TargetStatus }) {
  return <span className={`chip chip-${status}`}>{STATUS_LABEL[status]}</span>;
}

export function Switch(props: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: ReactNode;
  disabled?: boolean;
  hint?: ReactNode;
}) {
  return (
    <label className={`switch${props.disabled ? ' is-disabled' : ''}`}>
      <input
        type="checkbox"
        role="switch"
        checked={props.checked}
        disabled={props.disabled}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      <span className="switch-track" aria-hidden="true" />
      <span className="switch-label">
        {props.label}
        {props.hint ? <small className="muted"> {props.hint}</small> : null}
      </span>
    </label>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p className="note note-error" role="alert">
      {error}
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

export function Loading() {
  return <p className="muted">Loading…</p>;
}

export function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
