// Turns what the owner pasted (a Drive file id or a public link) into a posts.media item.
import type { MediaItem } from './types';

const MIME: Record<string, string> = {
  mp4: 'video/mp4',
  mov: 'video/quicktime',
  m4v: 'video/x-m4v',
  webm: 'video/webm',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  webp: 'image/webp',
  gif: 'image/gif',
};

export type MediaParse = { ok: true; item: MediaItem } | { ok: false; reason: string } | { ok: true; item: null };

export function parseMedia(raw: string, kind: 'video' | 'image'): MediaParse {
  const ref = raw.trim();
  if (!ref) return { ok: true, item: null };
  if (/^https?:\/\//i.test(ref)) {
    let u: URL;
    try {
      u = new URL(ref);
    } catch {
      return { ok: false, reason: "That link doesn't look right." };
    }
    // A Drive share link: keep just the file id.
    const drive = /^\/file\/d\/([A-Za-z0-9_-]{10,})/.exec(u.pathname);
    if (u.hostname === 'drive.google.com' && drive) {
      return { ok: true, item: { kind, url: null, drive_file_id: drive[1], mime_type: null } };
    }
    const ext = /\.([a-z0-9]+)$/i.exec(u.pathname)?.[1]?.toLowerCase();
    return { ok: true, item: { kind, url: ref, drive_file_id: null, mime_type: (ext && MIME[ext]) || null } };
  }
  if (/^[A-Za-z0-9_-]{10,}$/.test(ref)) {
    return { ok: true, item: { kind, url: null, drive_file_id: ref, mime_type: null } };
  }
  return { ok: false, reason: 'Paste a Google Drive file id or a link that starts with https://.' };
}
