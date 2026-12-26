import React, { useMemo, useRef, useState } from 'react';

interface VirtualRowsProps<T> {
  items: T[];
  rowHeight: number;
  viewportHeight?: number;
  overscan?: number;
  renderRow: (item: T, index: number) => React.ReactNode;
}

/**
 * Zero-dependency windowed list renderer for keeping DOM node counts flat
 * on large catalogs (thousands to tens of thousands of rows).
 */
export function VirtualRows<T>({
  items,
  rowHeight,
  viewportHeight = 600,
  overscan = 8,
  renderRow,
}: VirtualRowsProps<T>) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);

  const { startIndex, endIndex, offsetY, totalHeight } = useMemo(() => {
    const total = items.length * rowHeight;
    const start = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
    const visibleCount = Math.ceil(viewportHeight / rowHeight) + overscan * 2;
    const end = Math.min(items.length, start + visibleCount);
    return {
      startIndex: start,
      endIndex: end,
      offsetY: start * rowHeight,
      totalHeight: total,
    };
  }, [items.length, rowHeight, viewportHeight, overscan, scrollTop]);

  return (
    <div
      ref={containerRef}
      onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
      style={{
        height: `${viewportHeight}px`,
        overflowY: 'auto',
        position: 'relative',
      }}
    >
      <div style={{ height: `${totalHeight}px`, position: 'relative' }}>
        <div style={{ transform: `translateY(${offsetY}px)` }}>
          {items.slice(startIndex, endIndex).map((item, idx) => renderRow(item, startIndex + idx))}
        </div>
      </div>
    </div>
  );
}
