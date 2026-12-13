import { describe, expect, it } from 'vitest';
import { parseMedia } from './media';

describe('parseMedia', () => {
  it('reads a Drive file id', () => {
    expect(parseMedia('1AbC_def-GHIjkl', 'video')).toEqual({
      ok: true,
      item: { kind: 'video', url: null, drive_file_id: '1AbC_def-GHIjkl', mime_type: null },
    });
  });
  it('reads a Drive share link', () => {
    const r = parseMedia('https://drive.google.com/file/d/1AbC_def-GHIjkl/view?usp=sharing', 'video');
    expect(r.ok && r.item?.drive_file_id).toBe('1AbC_def-GHIjkl');
  });
  it('reads a public URL and guesses the type', () => {
    const r = parseMedia('https://example.com/a/clip.MP4', 'video');
    expect(r.ok && r.item).toEqual({ kind: 'video', url: 'https://example.com/a/clip.MP4', drive_file_id: null, mime_type: 'video/mp4' });
  });
  it('allows no media and rejects junk', () => {
    expect(parseMedia('  ', 'image')).toEqual({ ok: true, item: null });
    expect(parseMedia('ftp://x', 'image').ok).toBe(false);
  });
});
