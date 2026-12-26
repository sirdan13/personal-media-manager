import React from 'react';

interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  icon,
  title,
  description,
  actionLabel,
  onAction,
}) => (
  <div
    style={{
      background: '#1e293b',
      border: '1px solid #334155',
      borderRadius: '14px',
      padding: '40px 24px',
      textAlign: 'center',
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      gap: '10px',
    }}
  >
    {icon && <div style={{ color: '#38bdf8' }}>{icon}</div>}
    <div style={{ fontSize: '16px', fontWeight: 700, color: '#f8fafc' }}>{title}</div>
    {description && (
      <div style={{ fontSize: '13px', color: '#94a3b8', maxWidth: '480px', lineHeight: 1.5 }}>
        {description}
      </div>
    )}
    {actionLabel && onAction && (
      <button
        type="button"
        onClick={onAction}
        style={{
          marginTop: '8px',
          background: '#0369a1',
          color: '#ffffff',
          border: 'none',
          borderRadius: '8px',
          padding: '10px 18px',
          fontSize: '13px',
          fontWeight: 600,
        }}
      >
        {actionLabel}
      </button>
    )}
  </div>
);
