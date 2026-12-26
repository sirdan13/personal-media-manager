import React from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import { ToastProvider } from './context/ToastContext';
import { ConfirmProvider } from './components/ConfirmDialog';
import './index.css';

// Only expose benchmark runner in development builds
if (import.meta.env.DEV) {
  import('./features/scanner/benchmarkRunner').then(({ runBenchmark }) => {
    (window as unknown as { __pmm_runBenchmark: typeof runBenchmark }).__pmm_runBenchmark = runBenchmark;
  });
}

// Register minimal PWA service worker in production builds
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ToastProvider>
      <ConfirmProvider>
        <App />
      </ConfirmProvider>
    </ToastProvider>
  </React.StrictMode>
);
