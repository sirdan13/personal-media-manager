import React from 'react';

interface SkeletonGridProps {
  count?: number;
  height?: number;
}

export const SkeletonGrid: React.FC<SkeletonGridProps> = ({ count = 12, height = 160 }) => (
  <div
    aria-busy="true"
    aria-label="Caricamento in corso"
    className="media-grid-container"
    style={{
      display: 'grid',
      gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))',
      gap: '12px',
    }}
  >
    {Array.from({ length: count }).map((_, idx) => (
      <div
        key={idx}
        style={{
          height: `${height}px`,
          borderRadius: '10px',
          background: 'linear-gradient(90deg, #1e293b 25%, #273549 50%, #1e293b 75%)',
          border: '1px solid #334155',
        }}
      />
    ))}
  </div>
);
