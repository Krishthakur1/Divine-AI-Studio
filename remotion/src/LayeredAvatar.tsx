import React from 'react';
import {Img, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

export interface MouthCue {
  start: number;
  end: number;
  value: string;
}

export interface ExpressionCue {
  start: number;
  end: number;
  emotion: 'neutral' | 'happy' | 'surprised' | 'serious' | string;
}

export interface LipSyncData {
  engine?: string;
  duration_s?: number;
  hasEyesClosed?: boolean;
  mouthCues: MouthCue[];
  blinks: [number, number][];
  expressions: ExpressionCue[];
}

interface LayeredAvatarProps {
  /** Folder path inside remotion/public/ containing head_*.png, eyes_closed.png, mouth_*.png */
  spriteFolder: string;
  lipSync: LipSyncData;
  /** Size in px (square canvas) */
  size?: number;
  /** Bottom anchor distance in px */
  bottom?: number;
  /** Fill entire 1080x1920 frame with static full-frame layers (e.g. devi pack) */
  fullFrame?: boolean;
}

const VALID_EMOTIONS = new Set(['neutral', 'happy', 'surprised', 'serious']);
const MOUTH_SHAPES = ['X', 'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'] as const;
const VALID_SHAPES = new Set<string>(MOUTH_SHAPES);

export const LayeredAvatar: React.FC<LayeredAvatarProps> = ({
  spriteFolder,
  lipSync,
  size = 860,
  bottom = 180,
  fullFrame = false,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const nowSec = frame / fps;

  const activeMouth = lipSync.mouthCues.find(
    (c) => nowSec >= c.start && nowSec < c.end,
  );
  const mouthShape =
    activeMouth && VALID_SHAPES.has(activeMouth.value) ? activeMouth.value : 'X';

  const isBlinking =
    lipSync.hasEyesClosed !== false &&
    lipSync.blinks.some(([start, end]) => nowSec >= start && nowSec <= end);

  const activeExpr = lipSync.expressions.find(
    (e) => nowSec >= e.start && nowSec < e.end,
  );
  const emotion =
    activeExpr && VALID_EMOTIONS.has(activeExpr.emotion)
      ? activeExpr.emotion
      : 'neutral';

  // Subtle idle breathing + lively talk bob when mouth is open
  const isSpeaking = mouthShape !== 'X' && mouthShape !== 'A';
  const breathY = Math.sin(nowSec * 2.1) * 5;
  const talkBobY = isSpeaking ? Math.sin(nowSec * 13.0) * 4 : 0;
  const tiltDeg = Math.sin(nowSec * 1.4) * 1.2 + (isSpeaking ? Math.cos(nowSec * 6.5) * 0.8 : 0);

  const folder = spriteFolder.replace(/^\/+|\/+$/g, '');
  const fitMode = fullFrame ? 'cover' : 'contain';

  const containerStyle: React.CSSProperties = fullFrame
    ? {
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        pointerEvents: 'none',
      }
    : {
        position: 'absolute',
        left: '50%',
        bottom,
        width: size,
        height: size,
        transform: `translateX(-50%) translateY(${breathY + talkBobY}px) rotate(${tiltDeg}deg)`,
        transformOrigin: 'center bottom',
        pointerEvents: 'none',
        filter: 'drop-shadow(0 24px 38px rgba(0, 0, 0, 0.48))',
      };

  return (
    <div style={containerStyle}>
      <Img
        src={staticFile(`${folder}/head_${emotion}.png`)}
        style={{position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: fitMode}}
      />
      {isBlinking ? (
        <Img
          src={staticFile(`${folder}/eyes_closed.png`)}
          style={{position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: fitMode}}
        />
      ) : null}
      {fullFrame ? (
        MOUTH_SHAPES.map((shape) => (
          <Img
            key={shape}
            src={staticFile(`${folder}/mouth_${shape}.png`)}
            style={{
              position: 'absolute',
              inset: 0,
              width: '100%',
              height: '100%',
              objectFit: fitMode,
              opacity: shape === mouthShape ? 1 : 0,
            }}
          />
        ))
      ) : (
        <Img
          src={staticFile(`${folder}/mouth_${mouthShape}.png`)}
          style={{position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: fitMode}}
        />
      )}
    </div>
  );
};
