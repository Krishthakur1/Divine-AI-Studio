import React from 'react';
import {Composition} from 'remotion';
import {ReelComposition, ReelProps} from './ReelComposition';

const defaultProps: ReelProps = {
  title: 'YOUR REEL TITLE',
  subtitle: 'Launch launch_ui.bat or pass props from scripts/render_remotion.py',
  videoSrc: null,
  audioSrc: null,
  avatarFolder: null,
  lipSync: null,
  showSafeZones: false,
  showProgressBar: true,
  backgroundColor: '#0E0F14',
  accentColor: '#FFD400',
  textColor: '#FFFFFF',
  fontFamily: '"Arial Black", "Segoe UI", system-ui, sans-serif',
  fontSize: 74,
  captionAnimation: 'pop',
  wordsPerChunk: 3,
  uppercase: true,
  durationInSeconds: 5,
  words: [
    {word: 'Drop', start: 0.2, end: 0.55},
    {word: 'your', start: 0.55, end: 0.85},
    {word: 'voice', start: 0.85, end: 1.25},
    {word: 'and', start: 1.3, end: 1.55},
    {word: 'render', start: 1.55, end: 2.05},
    {word: 'anime', start: 2.1, end: 2.6},
    {word: 'Reels', start: 2.6, end: 3.15},
    {word: 'for', start: 3.2, end: 3.45},
    {word: 'free.', start: 3.45, end: 4.1},
  ],
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Reel"
      component={ReelComposition}
      durationInFrames={150}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={defaultProps}
      calculateMetadata={({props}) => {
        const secs =
          typeof props.durationInSeconds === 'number' && props.durationInSeconds > 0
            ? props.durationInSeconds
            : 5;
        return {
          durationInFrames: Math.max(30, Math.ceil(secs * 30)),
        };
      }}
    />
  );
};
