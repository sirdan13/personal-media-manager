import React, { createContext, useContext, useState, useCallback, useMemo, useRef } from 'react';
import { CheckCircle2, AlertCircle, Info, X } from 'lucide-react';

export type ToastType = 'success' | 'error' | 'info';

export interface ToastItem {
  id: string;
  message: string;
  type: ToastType;
}

interface ToastContextValue {
  showToast: (message: string, type?: ToastType) => void;
  toast: {
    success: (message: string) => void;
    error: (message: string) => void;
    info: (message: string) => void;
  };
}

// Separate actions context so consumers never re-render when toasts appear/expire
const ToastActionsContext = createContext<ToastContextValue | null>(null);
const MAX_VISIBLE_TOASTS = 4;

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const timersRef = useRef<Map<string, number>>(new Map());

  const removeToast = useCallback((id: string) => {
    const t = timersRef.current.get(id);
    if (t) {
      window.clearTimeout(t);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const scheduleDismiss = useCallback((id: string, ms: number) => {
    const existing = timersRef.current.get(id);
    if (existing) window.clearTimeout(existing);
    const timer = window.setTimeout(() => removeToast(id), ms);
    timersRef.current.set(id, timer);
  }, [removeToast]);

  const showToast = useCallback((message: string, type: ToastType = 'info') => {
    const id = `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    setToasts((prev) => {
      // Avoid stacking identical messages
      const deduped = prev.filter((item) => !(item.message === message && item.type === type));
      const next = [...deduped, { id, message, type }];
      if (next.length > MAX_VISIBLE_TOASTS) {
        const dropped = next.shift();
        if (dropped) {
          const dt = timersRef.current.get(dropped.id);
          if (dt) {
            window.clearTimeout(dt);
            timersRef.current.delete(dropped.id);
          }
        }
      }
      return next;
    });

    // Keep errors visible longer so users don't miss failures
    scheduleDismiss(id, type === 'error' ? 9000 : 4000);
  }, [scheduleDismiss]);

  const value = useMemo<ToastContextValue>(() => ({
    showToast,
    toast: {
      success: (msg: string) => showToast(msg, 'success'),
      error: (msg: string) => showToast(msg, 'error'),
      info: (msg: string) => showToast(msg, 'info'),
    },
  }), [showToast]);

  return (
    <ToastActionsContext.Provider value={value}>
      {children}
      <div
        aria-live="polite"
        style={{
          position: 'fixed',
          bottom: '24px',
          right: '24px',
          zIndex: 11000,
          display: 'flex',
          flexDirection: 'column',
          gap: '10px',
          maxWidth: 'min(420px, calc(100vw - 32px))',
          pointerEvents: 'none'
        }}
      >
        {toasts.map((t) => {
          const isSuccess = t.type === 'success';
          const isError = t.type === 'error';
          const bgColor = isSuccess ? '#064e3b' : isError ? '#7f1d1d' : '#0f172a';
          const borderColor = isSuccess ? '#10b981' : isError ? '#ef4444' : '#38bdf8';

          return (
            <div
              key={t.id}
              role={isError ? 'alert' : 'status'}
              onMouseEnter={() => {
                const timer = timersRef.current.get(t.id);
                if (timer) window.clearTimeout(timer);
              }}
              onMouseLeave={() => scheduleDismiss(t.id, isError ? 5000 : 2500)}
              style={{
                pointerEvents: 'auto',
                background: bgColor,
                border: `1px solid ${borderColor}`,
                borderRadius: '10px',
                padding: '12px 16px',
                color: '#f8fafc',
                boxShadow: '0 10px 25px -5px rgba(0, 0, 0, 0.5), 0 8px 10px -6px rgba(0, 0, 0, 0.5)',
                display: 'flex',
                alignItems: 'center',
                gap: '12px',
                fontSize: '13px',
                lineHeight: '1.4',
                animation: 'fadeIn 0.2s ease-out'
              }}
            >
              <div style={{ flexShrink: 0 }}>
                {isSuccess && <CheckCircle2 size={18} color="#10b981" />}
                {isError && <AlertCircle size={18} color="#ef4444" />}
                {!isSuccess && !isError && <Info size={18} color="#38bdf8" />}
              </div>
              <div style={{ flex: 1, wordBreak: 'break-word' }}>{t.message}</div>
              <button
                type="button"
                aria-label="Chiudi notifica"
                onClick={() => removeToast(t.id)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: '#cbd5e1',
                  cursor: 'pointer',
                  padding: '4px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center'
                }}
              >
                <X size={16} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastActionsContext.Provider>
  );
};

export const useToast = () => {
  const context = useContext(ToastActionsContext);
  if (!context) {
    throw new Error('useToast must be used within a ToastProvider');
  }
  return context;
};
