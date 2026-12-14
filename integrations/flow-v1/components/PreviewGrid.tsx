import React from 'react';
import type { GeneratedItem } from '../types';

export const previewGridStyle: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, 220px), 1fr))',
  alignItems: 'start',
  alignContent: 'start',
  gap: 12,
};

export const previewMediaStyle: React.CSSProperties = {
  position: 'relative',
  aspectRatio: '16 / 9',
  minHeight: 100,
  overflow: 'hidden',
  background: '#17171e',
};

export function PreviewGrid({items}: {items: GeneratedItem[]}) {
  return (
    <div style={previewGridStyle}>
      {items.map(item => {
        const mime = item.mimeType || (item.type === 'video' ? 'video/mp4' : 'image/png');
        const src = item.base64?.startsWith('data:') ? item.base64 : item.base64 ? 'data:' + mime + ';base64,' + item.base64 : undefined;
        const extension = (mime.split('/')[1] || 'bin').replace('jpeg', 'jpg');
        return (
          <article key={item.id} className="min-w-0 overflow-hidden rounded-lg border border-white/10">
            <div style={previewMediaStyle}>
              {src && (item.type === 'video'
                ? <video src={src} controls preload="none" className="h-full w-full object-contain" />
                : <img src={src} loading="lazy" decoding="async" alt={item.title || 'Сгенерированное изображение'}
                    className="h-full w-full object-contain" />)}
            </div>
            <div className="flex min-w-0 items-center justify-between gap-2 p-2">
              <div className="min-w-0">
                <div className="truncate text-sm" title={item.prompt}>{item.title}</div>
                <time className="text-xs text-slate-400" dateTime={new Date(item.timestamp).toISOString()}>
                  {new Date(item.timestamp).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}
                </time>
              </div>
              {src && <a href={src} download={item.id + '.' + extension}
                className="shrink-0 text-xs text-cyan-300">Скачать</a>}
            </div>
          </article>
        );
      })}
    </div>
  );
}
