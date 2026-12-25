import React from 'react';
import {
  AbsoluteFill,
  Audio,
  OffthreadVideo,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {CaptionAnimation, CaptionsOverlay, WordTimestamp} from './CaptionsOverlay';
import {LayeredAvatar, LipSyncData} from './LayeredAvatar';

export type ReelProps = {
  title: string;
  subtitle?: string;
  videoSrc?: string | null;
  audioSrc?: string | null;
  avatarFolder?: string | null;
  avatarPack?: string | null;
  lipSync?: LipSyncData | null;
  words: WordTimestamp[];
  showSafeZones?: boolean;
  showProgressBar?: boolean;
  backgroundColor?: string;
  accentColor?: string;
  textColor?: string;
  fontFamily?: string;
  fontSize?: number;
  captionAnimation?: CaptionAnimation;
  wordsPerChunk?: number;
  uppercase?: boolean;
  durationInSeconds?: number;
};

const resolveAsset = (src?: string | null): string | null => {
  if (!src) return null;
  if (src.startsWith('http://') || src.startsWith('https://')) return src;
  return staticFile(src);
};

export const ReelComposition: React.FC<ReelProps> = ({
  title,
  subtitle,
  videoSrc,
  audioSrc,
  avatarFolder,
  avatarPack,
  lipSync,
  words,
  showSafeZones = false,
  showProgressBar = true,
  backgroundColor = '#0E0F14',
  accentColor = '#FFD400',
  textColor = '#FFFFFF',
  fontFamily = '"Arial Black", "Segoe UI", system-ui, sans-serif',
  fontSize = 74,
  captionAnimation = 'pop',
  wordsPerChunk = 3,
  uppercase = true,
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();

  const titleOpacity = interpolate(frame, [0, 12, 75, 95], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const titleY = interpolate(frame, [0, 15], [30, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const progressPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);

  const resolvedVideo = resolveAsset(videoSrc);
  const resolvedAudio = resolveAsset(audioSrc);
  const hasAvatar = Boolean(avatarFolder && lipSync);

  return (
    <AbsoluteFill style={{backgroundColor, overflow: 'hidden'}}>
      {/* Background video / B-roll bed or styled gradient */}
      {resolvedVideo ? (
        <OffthreadVideo
          src={resolvedVideo}
          muted={Boolean(resolvedAudio)}
          style={{width: '100%', height: '100%', objectFit: 'cover'}}
        />
      ) : (
        <AbsoluteFill
          style={{
            background: `radial-gradient(circle at 30% 25%, #232A4A 0%, ${backgroundColor} 70%)`,
          }}
        />
      )}

      {/* Dark scrim behind avatar/captions for readability */}
      {hasAvatar || resolvedVideo ? (
        <AbsoluteFill
          style={{
            background:
              'linear-gradient(180deg, rgba(8,10,18,0.45) 0%, rgba(8,10,18,0.08) 40%, rgba(8,10,18,0.55) 100%)',
            pointerEvents: 'none',
          }}
        />
      ) : null}

      {/* Separate voice/mixed audio track */}
      {resolvedAudio ? <Audio src={resolvedAudio} /> : null}

      {/* Empty-state preview title when no video or avatar is loaded */}
      {!resolvedVideo && !hasAvatar ? (
        <AbsoluteFill
          style={{
            justifyContent: 'center',
            alignItems: 'center',
            padding: 80,
          }}
        >
          <div
            style={{
              width: 180,
              height: 8,
              borderRadius: 999,
              backgroundColor: accentColor,
              marginBottom: 40,
            }}
          />
          <div
            style={{
              fontFamily,
              fontSize: 64,
              fontWeight: 900,
              color: textColor,
              textAlign: 'center',
              letterSpacing: 1.5,
              marginBottom: 24,
            }}
          >
            {title}
          </div>
          {subtitle ? (
            <div
              style={{
                fontFamily: '"Segoe UI", system-ui, sans-serif',
                fontSize: 34,
                color: '#B8C0D8',
                textAlign: 'center',
                lineHeight: 1.4,
                maxWidth: 780,
              }}
            >
              {subtitle}
            </div>
          ) : null}
        </AbsoluteFill>
      ) : null}

      {/* Animated 2D Anime Avatar (Rhubarb visemes + blink + expression) */}
      {hasAvatar && avatarFolder && lipSync ? (
        <LayeredAvatar
          spriteFolder={avatarFolder}
          lipSync={lipSync}
          size={900}
          bottom={380}
          fullFrame={avatarPack === 'devi'}
        />
      ) : null}

      {/* Hook Title Overlay (top safe zone) */}
      {(resolvedVideo || hasAvatar) && title ? (
        <div
          style={{
            position: 'absolute',
            top: 230,
            left: 80,
            right: 80,
            textAlign: 'center',
            opacity: titleOpacity,
            transform: `translateY(${titleY}px)`,
            fontFamily,
            fontSize: 52,
            fontWeight: 900,
            color: textColor,
            textTransform: uppercase ? 'uppercase' : 'none',
            textShadow: '0 6px 24px rgba(0,0,0,0.8)',
          }}
        >
          {title}
        </div>
      ) : null}

      {/* Animated word-by-word captions */}
      <CaptionsOverlay
        words={words}
        wordsPerChunk={wordsPerChunk}
        accentColor={accentColor}
        textColor={textColor}
        fontFamily={fontFamily}
        fontSize={fontSize}
        animation={captionAnimation}
        uppercase={uppercase}
        bottomOffset={hasAvatar ? 280 : 380}
      />

      {/* Sleek Reel progress bar */}
      {showProgressBar ? (
        <div
          style={{
            position: 'absolute',
            bottom: 0,
            left: 0,
            right: 0,
            height: 10,
            backgroundColor: 'rgba(255,255,255,0.18)',
          }}
        >
          <div
            style={{
              height: '100%',
              width: `${progressPct}%`,
              backgroundColor: accentColor,
            }}
          />
        </div>
      ) : null}

      {/* Optional safe-zone guide */}
      {showSafeZones ? (
        <AbsoluteFill style={{pointerEvents: 'none'}}>
          <div
            style={{
              position: 'absolute',
              top: 220,
              bottom: 340,
              left: 60,
              right: 140,
              border: '3px dashed rgba(255, 212, 0, 0.75)',
            }}
          />
        </AbsoluteFill>
      ) : null}
    </AbsoluteFill>
  );
};
