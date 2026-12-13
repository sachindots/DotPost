import { describe, expect, it } from 'vitest';
import { adaptCaption, charCount, countHashtags } from './caption';

describe('caption limits', () => {
  it('counts X characters and remaining', () => {
    const a = adaptCaption('x', 'a'.repeat(270));
    expect(a.remaining).toBe(10);
    expect(a.tooLong).toBe(false);
    const b = adaptCaption('x', 'a'.repeat(281));
    expect(b.remaining).toBe(-1);
    expect(b.tooLong).toBe(true);
    expect(b.warnings[0]).toMatch(/1 characters over/);
  });

  it('counts an emoji as one character', () => {
    expect(charCount('hi 👋')).toBe(4);
  });

  it('limits Instagram to 2200 characters and 30 hashtags', () => {
    expect(adaptCaption('instagram', 'a'.repeat(2200)).tooLong).toBe(false);
    expect(adaptCaption('instagram', 'a'.repeat(2201)).tooLong).toBe(true);
    const tags30 = Array.from({ length: 30 }, (_, i) => `#t${i}`).join(' ');
    expect(adaptCaption('instagram', tags30).tooLong).toBe(false);
    const a = adaptCaption('instagram', tags30 + ' #more');
    expect(a.hashtags).toBe(31);
    expect(a.tooLong).toBe(true);
  });

  it('does not count # inside words or URLs as hashtags', () => {
    expect(countHashtags('C# and https://x.com/a#b and #real')).toBe(1);
  });

  it('uses the first YouTube line as the title (max 100)', () => {
    const a = adaptCaption('youtube', 'My title\nThe rest of it');
    expect(a.title).toBe('My title');
    expect(a.text).toBe('My title\nThe rest of it');
    expect(a.tooLong).toBe(false);
    expect(adaptCaption('youtube', 'a'.repeat(101) + '\nbody').tooLong).toBe(true);
    expect(adaptCaption('youtube', 'a'.repeat(100)).tooLong).toBe(false);
  });

  it('limits LinkedIn to 3000', () => {
    expect(adaptCaption('linkedin', 'a'.repeat(3000)).tooLong).toBe(false);
    expect(adaptCaption('linkedin', 'a'.repeat(3001)).tooLong).toBe(true);
  });
});
