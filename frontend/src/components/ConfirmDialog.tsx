import React, { createContext, useCallback, useContext, useState } from 'react';
import { Modal } from './Modal';

interface ConfirmOptions {
  title?: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
}

interface PromptOptions {
  title?: string;
  message: string;
  placeholder?: string;
  defaultValue?: string;
  confirmLabel?: string;
  cancelLabel?: string;
}

interface ConfirmContextValue {
  confirm: (opts: ConfirmOptions) => Promise<boolean>;
  prompt: (opts: PromptOptions) => Promise<string | null>;
}

const ConfirmContext = createContext<ConfirmContextValue | null>(null);

export const ConfirmProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [confirmState, setConfirmState] = useState<{
    opts: ConfirmOptions;
    resolve: (ok: boolean) => void;
  } | null>(null);
  const [promptState, setPromptState] = useState<{
    opts: PromptOptions;
    value: string;
    resolve: (val: string | null) => void;
  } | null>(null);

  const confirm = useCallback((opts: ConfirmOptions): Promise<boolean> => {
    return new Promise((resolve) => {
      setConfirmState({ opts, resolve });
    });
  }, []);

  const prompt = useCallback((opts: PromptOptions): Promise<string | null> => {
    return new Promise((resolve) => {
      setPromptState({ opts, value: opts.defaultValue || '', resolve });
    });
  }, []);

  const closeConfirm = (result: boolean) => {
    confirmState?.resolve(result);
    setConfirmState(null);
  };

  const closePrompt = (result: string | null) => {
    promptState?.resolve(result);
    setPromptState(null);
  };

  return (
    <ConfirmContext.Provider value={{ confirm, prompt }}>
      {children}

      <Modal
        isOpen={Boolean(confirmState)}
        onClose={() => closeConfirm(false)}
        title={confirmState?.opts.title || 'Conferma operazione'}
        maxWidth="460px"
      >
        <p style={{ fontSize: '14px', lineHeight: 1.5, color: '#cbd5e1', whiteSpace: 'pre-line', marginBottom: '20px' }}>
          {confirmState?.opts.message}
        </p>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
          <button
            type="button"
            onClick={() => closeConfirm(false)}
            style={{
              background: '#334155',
              color: '#f8fafc',
              border: '1px solid #475569',
              borderRadius: '8px',
              padding: '8px 16px',
              fontSize: '13px',
              fontWeight: 600,
            }}
          >
            {confirmState?.opts.cancelLabel || 'Annulla'}
          </button>
          <button
            type="button"
            onClick={() => closeConfirm(true)}
            style={{
              background: confirmState?.opts.danger ? '#b91c1c' : '#0369a1',
              color: '#ffffff',
              border: 'none',
              borderRadius: '8px',
              padding: '8px 16px',
              fontSize: '13px',
              fontWeight: 600,
            }}
          >
            {confirmState?.opts.confirmLabel || 'Conferma'}
          </button>
        </div>
      </Modal>

      <Modal
        isOpen={Boolean(promptState)}
        onClose={() => closePrompt(null)}
        title={promptState?.opts.title || 'Inserisci valore'}
        maxWidth="460px"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            closePrompt(promptState?.value ?? null);
          }}
        >
          <label
            htmlFor="pmm-prompt-input"
            style={{ display: 'block', fontSize: '13px', color: '#cbd5e1', marginBottom: '8px' }}
          >
            {promptState?.opts.message}
          </label>
          <input
            id="pmm-prompt-input"
            type="text"
            autoFocus
            value={promptState?.value || ''}
            placeholder={promptState?.opts.placeholder}
            onChange={(e) =>
              setPromptState((prev) => (prev ? { ...prev, value: e.target.value } : null))
            }
            style={{
              width: '100%',
              background: '#0f172a',
              color: '#f8fafc',
              border: '1px solid #475569',
              borderRadius: '8px',
              padding: '10px 12px',
              fontSize: '14px',
              marginBottom: '18px',
            }}
          />
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
            <button
              type="button"
              onClick={() => closePrompt(null)}
              style={{
                background: '#334155',
                color: '#f8fafc',
                border: '1px solid #475569',
                borderRadius: '8px',
                padding: '8px 16px',
                fontSize: '13px',
                fontWeight: 600,
              }}
            >
              {promptState?.opts.cancelLabel || 'Annulla'}
            </button>
            <button
              type="submit"
              style={{
                background: '#0369a1',
                color: '#ffffff',
                border: 'none',
                borderRadius: '8px',
                padding: '8px 16px',
                fontSize: '13px',
                fontWeight: 600,
              }}
            >
              {promptState?.opts.confirmLabel || 'Salva'}
            </button>
          </div>
        </form>
      </Modal>
    </ConfirmContext.Provider>
  );
};

export function useConfirm() {
  const ctx = useContext(ConfirmContext);
  if (!ctx) throw new Error('useConfirm must be used within ConfirmProvider');
  return ctx;
}
