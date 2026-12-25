import React, {useMemo} from 'react';
import {interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';

export interface WordTimestamp {
  word: string;
  start: number;
  end: number;
  probability?: number;
}

export type CaptionAnimation = 'pop' | 'bounce' | 'highlight' | 'fade';

interface CaptionsOverlayProps {
  words: WordTimestamp[];
  wordsPerChunk?: number;
  accentColor?: string;
  textColor?: string;
  fontFamily?: string;
  fontSize?: number;
  bottomOffset?: number;
  animation?: CaptionAnimation;
  uppercase?: boolean;
}

const chunkWords = (words: WordTimestamp[], size: number): WordTimestamp[][] => {
  const chunks: WordTimestamp[][] = [];
  let current: WordTimestamp[] = [];
  for (const w of words) {
    if (current.length > 0) {
      const gap = w.start - current[current.length - 1].end;
      if (current.length >= size || gap > 0.65) {
        chunks.push(current);
        current = [];
      }
    }
    current.push(w);
  }
  if (current.length > 0) chunks.push(current);
  return chunks;
};

export const CaptionsOverlay: React.FC<CaptionsOverlayProps> = ({
  words,
  wordsPerChunk = 3,
  accentColor = '#FFD400',
  textColor = '#FFFFFF',
  fontFamily = '"Arial Black", "Segoe UI", system-ui, sans-serif',
  fontSize = 76,
  bottomOffset = 380,
  animation = 'pop',
  uppercase = true,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const nowSec = frame / fps;

  const chunks = useMemo(() => chunkWords(words, wordsPerChunk), [words, wordsPerChunk]);

  const activeChunk = chunks.find(
    (ch) => nowSec >= ch[0].start - 0.05 && nowSec <= ch[ch.length - 1].end + 0.18,
  );

  if (!activeChunk) return null;

  const chunkAgeFrames = Math.max(0, Math.round((nowSec - activeChunk[0].start + 0.05) * fps));
  const chunkOpacity =
    animation === 'fade'
      ? interpolate(chunkAgeFrames, [0, 6], [0, 1], {extrapolateRight: 'clamp'})
      : 1;

  return (
    <div
      style={{
        position: 'absolute',
        left: 60,
        right: 140,
        bottom: bottomOffset,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: 'center',
        gap: '14px 30px',
        textAlign: 'center',
        opacity: chunkOpacity,
        pointerEvents: 'none',
      }}
    >
      {activeChunk.map((w, idx) => {
        const isActive = nowSec >= w.start && nowSec <= w.end;
        const wordAge = Math.max(0, Math.round((nowSec - w.start) * fps));
        const sp = isActive
          ? spring({
              frame: wordAge,
              fps,
              config: {damping: animation === 'bounce' ? 9 : 14, stiffness: 260, mass: 0.6},
            })
          : 0;

        let scale = 1;
        let translateY = 0;
        let bg = 'transparent';
        let pad = '0px';

        if (animation === 'pop' && isActive) {
          scale = 1 + sp * 0.08;
        } else if (animation === 'bounce' && isActive) {
          scale = 1 + sp * 0.08;
          translateY = -sp * 14;
        } else if (animation === 'highlight' && isActive) {
          bg = accentColor;
          pad = '4px 16px';
        }

        const color =
          animation === 'highlight' && isActive
            ? '#11131C'
            : isActive
              ? accentColor
              : textColor;

        return (
          <span
            key={`${idx}-${w.start}`}
            style={{
              display: 'inline-block',
              fontFamily,
              fontWeight: 900,
              fontSize,
              lineHeight: 1.08,
              textTransform: uppercase ? 'uppercase' : 'none',
              color,
              backgroundColor: bg,
              padding: pad,
              borderRadius: animation === 'highlight' ? 14 : 0,
              transform: `translateY(${translateY}px) scale(${scale})`,
              textShadow:
                animation === 'highlight' && isActive
                  ? 'none'
                  : '0 4px 0 #000, 0 -4px 0 #000, 4px 0 0 #000, -4px 0 0 #000, 4px 4px 0 #000, -4px -4px 0 #000, 0 10px 24px rgba(0,0,0,0.65)',
              letterSpacing: 1.2,
            }}
          >
            {w.word.trim()}
          </span>
        );
      })}
    </div>
  );
};
