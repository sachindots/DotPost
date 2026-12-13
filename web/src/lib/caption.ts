// How one caption adapts to each platform, and the limits that apply.
import type { Platform } from './types';

export const LIMITS = {
  x: 280,
  instagram: 2200,
  instagramHashtags: 30,
  youtubeTitle: 100,
  youtubeDescription: 5000,
  linkedin: 3000,
} as const;

/** Characters as people count them (code points, so an emoji counts once). */
export function charCount(text: string): number {
  return Array.from(text).length;
}

export function countHashtags(text: string): number {
  return (text.match(/(^|[^\p{L}\p{N}_&])#[\p{L}\p{N}_]+/gu) ?? []).length;
}

export interface Adapted {
  platform: Platform;
  /** Text as it will be posted (for YouTube, the description). */
  text: string;
  title?: string;
  length: number;
  limit: number;
  remaining: number;
  hashtags: number;
  warnings: string[];
  /** True when the platform would refuse it as is. */
  tooLong: boolean;
}

export function firstLine(text: string): string {
  return text.trim().split(/\r?\n/)[0]?.trim() ?? '';
}

export function adaptCaption(platform: Platform, raw: string): Adapted {
  const text = raw.trim();
  const length = charCount(text);
  const hashtags = countHashtags(text);
  const warnings: string[] = [];
  let limit: number;
  let title: string | undefined;
  let tooLong = false;

  switch (platform) {
    case 'x':
      limit = LIMITS.x;
      if (length > limit) {
        warnings.push(`${length - limit} characters over X's 280.`);
        tooLong = true;
      }
      break;
    case 'instagram':
      limit = LIMITS.instagram;
      if (length > limit) {
        warnings.push(`${length - limit} characters over Instagram's 2,200.`);
        tooLong = true;
      }
      if (hashtags > LIMITS.instagramHashtags) {
        warnings.push(`${hashtags} hashtags. Instagram allows 30.`);
        tooLong = true;
      }
      break;
    case 'youtube': {
      limit = LIMITS.youtubeDescription;
      title = firstLine(text);
      const tl = charCount(title);
      if (!title) warnings.push('The first line becomes the title. Add one.');
      if (tl > LIMITS.youtubeTitle) {
        warnings.push(`Title is ${tl - LIMITS.youtubeTitle} characters over YouTube's 100.`);
        tooLong = true;
      }
      if (length > limit) {
        warnings.push(`Description is ${length - limit} characters over YouTube's 5,000.`);
        tooLong = true;
      }
      break;
    }
    case 'linkedin':
      limit = LIMITS.linkedin;
      if (length > limit) {
        warnings.push(`${length - limit} characters over LinkedIn's 3,000.`);
        tooLong = true;
      }
      break;
  }

  return { platform, text, title, length, limit, remaining: limit - length, hashtags, warnings, tooLong };
}

export const PLATFORM_LABEL: Record<Platform, string> = {
  youtube: 'YouTube',
  instagram: 'Instagram',
  x: 'X',
  linkedin: 'LinkedIn',
};
