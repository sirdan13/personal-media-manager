import React, { useEffect, useState, useRef } from 'react';
import { ApiClient } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import {
  FolderOpen,
  Square,
  Cpu,
  Server,
  Play,
  RefreshCw
} from 'lucide-react';
import {
  detectBrowserCapabilities,
  traverseDirectoryHandle,
  traverseFileList,
  BrowserCapabilities
} from '../scanner/directoryTraverser';
import { ScannerEngine } from '../scanner/scannerEngine';
import { ScanProgress } from '../scanner/types';

interface ScansViewProps {
  selectedSourceForScan?: any | null;
  onScanCompleted?: () => void;
}

export const ScansView: React.FC<ScansViewProps> = ({ selectedSourceForScan, onScanCompleted }) => {
  const { toast } = useToast();
  const [scans, setScans] = useState<any[]>([]);
  const [sources, setSources] = useState<any[]>([]);
  const [selectedSourceId, setSelectedSourceId] = useState<string>(selectedSourceForScan?.id || '');
  const [capabilities, setCapabilities] = useState<BrowserCapabilities | null>(null);

  // Scanning live state
  const [isScanning, setIsScanning] = useState(false);
  const [progress, setProgress] = useState<ScanProgress | null>(null);
  const [activeServerScanJob, setActiveServerScanJob] = useState<any | null>(null);
  const [targetSubfolder, setTargetSubfolder] = useState('');

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const engineRef = useRef<ScannerEngine | null>(null);
  const activeScanJobRef = useRef<any | null>(null);
  const wasAbortedRef = useRef<boolean>(false);

  useEffect(() => {
    setCapabilities(detectBrowserCapabilities());
    loadHistory();
    loadSources();
  }, []);

  // Poll active server scan job if running (keyed on job ID to avoid recreating interval every tick)
  const activeServerScanId = activeServerScanJob?.id;
  useEffect(() => {
    if (!activeServerScanId) return;
    const interval = setInterval(async () => {
      try {
        const job = await ApiClient.getScanStatus(activeServerScanId);
        if (job.status !== 'running') {
          setActiveServerScanJob(null);
          await loadHistory();
          if (job.status === 'completed') {
            toast.success(`Scansione completata: ${job.total_files_processed ?? 0} file elaborati.`);
          } else if (job.status === 'failed') {
            toast.error(`Scansione fallita: ${job.error_message || 'errore sconosciuto'}`);
          } else {
            toast.info('Scansione annullata.');
          }
          if (onScanCompleted) onScanCompleted();
        } else {
          setActiveServerScanJob(job);
        }
      } catch (err) {
        console.warn('Error polling server scan status:', err);
      }
    }, 1500);
    return () => clearInterval(interval);
  }, [activeServerScanId]);

  useEffect(() => {
    if (selectedSourceForScan) {
      setSelectedSourceId(selectedSourceForScan.id);
    }
  }, [selectedSourceForScan]);

  const loadHistory = async () => {
    if (!ApiClient.getToken()) return;
    try {
      const data = await ApiClient.getScans();
      setScans(data);
      const running = data.find((j: any) => j.status === 'running');
      if (running) {
        setActiveServerScanJob(running);
      }
    } catch (err) {
      console.error('Error loading scans:', err);
    }
  };

  const handleStartServerScan = async (backfillOnly = false) => {
    if (!selectedSourceId) return;
    try {
      const sub = !backfillOnly && targetSubfolder.trim() ? targetSubfolder.trim() : undefined;
      const job = await ApiClient.startServerScan(selectedSourceId, backfillOnly, sub);
      setActiveServerScanJob(job);
      toast.success(
        backfillOnly
          ? 'Rigenerazione miniature avviata in background!'
          : sub
            ? `Scansione sottocartella "${sub}" avviata dal server!`
            : 'Scansione completa avviata dal server!'
      );
      await loadHistory();
    } catch (err) {
      toast.error((err as Error).message);
    }
  };

  const handleCancelServerScan = async () => {
    if (!activeServerScanJob) return;
    try {
      await ApiClient.cancelScan(activeServerScanJob.id);
      setActiveServerScanJob(null);
      toast.info('Richiesta annullamento inviata al server.');
      await loadHistory();
    } catch (err) {
      toast.error((err as Error).message);
    }
  };

  const loadSources = async () => {
    if (!ApiClient.getToken()) return;
    try {
      const data = await ApiClient.getSources();
      setSources(data);
      if (!selectedSourceId && data.length > 0) {
        setSelectedSourceId(data[0].id);
      }
    } catch (err) {
      console.error('Error loading sources:', err);
    }
  };

  const startScanWorkflow = async (filesGenerator: any) => {
    if (!selectedSourceId) {
      toast.error('Seleziona prima una fonte a cui associare la scansione.');
      return;
    }

    try {
      setIsScanning(true);
      wasAbortedRef.current = false;

      // 1. Fetch fingerprints for incremental scan optimization
      const fingerprints = await ApiClient.getSourceFingerprints(selectedSourceId).catch(() => ({}));
      const seenPaths: string[] = [];

      // 2. Create scan job on backend
      const job = await ApiClient.startScan(selectedSourceId, 0);
      activeScanJobRef.current = job;

      // 3. Setup batch buffer and engine
      let buffer: any[] = [];
      const BATCH_SIZE = 25; // Flush to backend every 25 files
      let batchChain = Promise.resolve();

      const queueBatch = () => {
        if (buffer.length === 0 || !activeScanJobRef.current) return;
        const toSend = [...buffer];
        buffer = [];
        batchChain = batchChain.then(async () => {
          if (!activeScanJobRef.current) return;
          try {
            await ApiClient.sendBatch(
              activeScanJobRef.current.id,
              toSend,
              toSend[toSend.length - 1].relative_path
            );
          } catch (err) {
            console.error('Batch upload error:', err);
            toast.error(`Errore invio batch: ${(err as Error).message}`);
          }
        });
      };

      const flushBatch = async () => {
        queueBatch();
        await batchChain;
      };

      const engine = new ScannerEngine({
        concurrency: 3,
        generateThumbnails: true,
        fingerprints,
        onProgress: (p) => setProgress(p),
        onFileScanned: (file) => {
          seenPaths.push(file.relativePath);

          // Push into batch buffer
          buffer.push({
            filename: file.name,
            relative_path: file.relativePath,
            extension: file.extension,
            mime_type: file.mimeType,
            size_bytes: file.size,
            sha256: file.sha256,
            captured_at: file.capturedAt,
            filesystem_modified_at: file.modifiedAt,
            width: file.width,
            height: file.height,
            duration_seconds: file.duration,
            metadata_json: file.metadata,
            thumbnail_base64: file.thumbnailDataUrl
          });

          if (buffer.length >= BATCH_SIZE) {
            queueBatch();
          }
        },
        onError: (err) => {
          console.warn('File scan error:', err);
        }
      });

      engineRef.current = engine;
      const result = await engine.scan(filesGenerator);

      // Final batch flush
      await flushBatch();

      if (!wasAbortedRef.current) {
        // Reconcile missing/restored files for this source against currently seen paths
        try {
          await ApiClient.reconcileSource(selectedSourceId, seenPaths);
        } catch (recErr) {
          console.warn('Reconciliation error:', recErr);
        }

        // Complete scan job on backend
        await ApiClient.completeScan(
          job.id,
          result.files.length,
          result.errors.length
        );

        await loadHistory();
        if (onScanCompleted) {
          onScanCompleted();
        }
      } else {
        await ApiClient.completeScan(
          job.id,
          result.files.length,
          result.errors.length,
          'Scansione interrotta dall\'utente'
        );
        await loadHistory();
      }
    } catch (err) {
      console.error('Scan failed:', err);
      toast.error(`Scansione browser fallita: ${(err as Error).message}`);
    } finally {
      setIsScanning(false);
    }
  };

  const handleSelectFSA = async () => {
    try {
      // @ts-expect-error - Chromium showDirectoryPicker
      const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
      startScanWorkflow(traverseDirectoryHandle(dirHandle));
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        console.error(err);
      }
    }
  };

  const handleSelectFallback = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      startScanWorkflow(traverseFileList(e.target.files));
    }
  };

  const selectedSource = sources.find((s) => s.id === selectedSourceId);
  const hasLocalRoot = Boolean(selectedSource && selectedSource.root_path && selectedSource.status !== 'offline');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      {/* Active Server Scan Live Progress Banner */}
      {activeServerScanJob && (
        <div style={{
          background: 'linear-gradient(135deg, rgba(2, 132, 199, 0.15) 0%, #1e293b 100%)',
          border: '1px solid #0284c7',
          borderRadius: '16px',
          padding: '20px 24px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', flexWrap: 'wrap', gap: '10px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <Server size={20} color="#38bdf8" />
              <div>
                <h3 style={{ fontSize: '16px', fontWeight: 600, color: '#f8fafc' }}>
                  Scansione Server in Background in Corso...
                </h3>
                <div style={{ fontSize: '12px', color: '#94a3b8', marginTop: '2px' }}>
                  Fonte: <strong>{activeServerScanJob.source_name || selectedSource?.name || 'Fonte'}</strong>
                </div>
              </div>
            </div>

            <button
              onClick={handleCancelServerScan}
              style={{
                background: '#f43f5e',
                color: 'white',
                border: 'none',
                borderRadius: '8px',
                padding: '8px 14px',
                fontSize: '12px',
                fontWeight: 600,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: '6px'
              }}
            >
              <Square size={13} /> Ferma Scansione Server
            </button>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', marginBottom: '8px' }}>
            <span>
              Progresso: <strong style={{ color: '#38bdf8' }}>{activeServerScanJob.processed_files}</strong> di <strong>{activeServerScanJob.total_files_discovered || '...'}</strong> file
            </span>
            {activeServerScanJob.last_checkpoint_path && (
              <span style={{ color: '#94a3b8', fontSize: '12px', maxWidth: '350px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                Ultimo: {activeServerScanJob.last_checkpoint_path}
              </span>
            )}
          </div>

          <div style={{ height: '8px', background: '#0f172a', borderRadius: '4px', overflow: 'hidden' }}>
            <div style={{
              height: '100%',
              width: `${activeServerScanJob.total_files_discovered > 0 ? Math.min(100, (activeServerScanJob.processed_files / activeServerScanJob.total_files_discovered) * 100) : 10}%`,
              background: '#0284c7',
              transition: 'width 0.3s ease-out'
            }} />
          </div>
        </div>
      )}

      {/* Native Server Scan Action Card */}
      {hasLocalRoot && (
        <div style={{
          background: 'linear-gradient(135deg, rgba(34, 197, 94, 0.08) 0%, #1e293b 100%)',
          border: '1px solid rgba(34, 197, 94, 0.4)',
          borderRadius: '16px',
          padding: '20px 24px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '16px' }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Server size={18} color="#22c55e" />
                <h3 style={{ fontSize: '16px', fontWeight: 600, color: '#f8fafc' }}>
                  Scansione Nativa dal Server (Consigliata · Background · Supporto RAW/Video)
                </h3>
              </div>
              <p style={{ color: '#94a3b8', fontSize: '12px', marginTop: '4px' }}>
                Questa fonte è accessibile localmente sul server in: <code style={{ color: '#38bdf8' }}>{selectedSource?.root_path}</code>.
                Puoi lanciare la scansione in background indipendente dal browser con estrazione EXIF avanzata e frame video.
              </p>
              <div style={{ marginTop: '10px', display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                <label style={{ fontSize: '11px', color: '#94a3b8', fontWeight: 600 }}>
                  Sottocartella (opzionale):
                </label>
                <input
                  type="text"
                  value={targetSubfolder}
                  onChange={(e) => setTargetSubfolder(e.target.value)}
                  disabled={Boolean(activeServerScanJob)}
                  placeholder="es. 2024 o Vacanze/2023 (vuoto = tutto il disco)"
                  style={{
                    background: '#0f172a',
                    border: '1px solid #334155',
                    borderRadius: '6px',
                    padding: '5px 9px',
                    color: '#f8fafc',
                    fontSize: '12px',
                    width: '290px'
                  }}
                />
              </div>
            </div>

            <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
              <button
                onClick={() => handleStartServerScan(false)}
                disabled={Boolean(activeServerScanJob)}
                style={{
                  background: '#22c55e',
                  color: 'black',
                  border: 'none',
                  borderRadius: '8px',
                  padding: '9px 16px',
                  fontSize: '12px',
                  fontWeight: 700,
                  cursor: activeServerScanJob ? 'not-allowed' : 'pointer',
                  opacity: activeServerScanJob ? 0.6 : 1,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <Play size={14} fill="black" />{' '}
                {targetSubfolder.trim() ? `Scansiona "${targetSubfolder.trim()}"` : 'Avvia Scansione Completa dal Server'}
              </button>

              <button
                onClick={() => handleStartServerScan(true)}
                disabled={Boolean(activeServerScanJob)}
                style={{
                  background: '#0f172a',
                  color: '#cbd5e1',
                  border: '1px solid #334155',
                  borderRadius: '8px',
                  padding: '9px 16px',
                  fontSize: '12px',
                  fontWeight: 600,
                  cursor: activeServerScanJob ? 'not-allowed' : 'pointer',
                  opacity: activeServerScanJob ? 0.6 : 1,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <RefreshCw size={13} color="#38bdf8" /> Rigenera Solo Miniature Mancanti (Veloce)
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Scanner Control Center */}
      <div style={{
        background: '#1e293b',
        border: '1px solid #334155',
        borderRadius: '16px',
        padding: '24px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '16px', marginBottom: '20px' }}>
          <div>
            <h2 style={{ fontSize: '20px', fontWeight: 'bold' }}>Centro di Scansione Browser</h2>
            <p style={{ color: '#94a3b8', fontSize: '13px', marginTop: '4px' }}>
              Analizza cartelle locali direttamente dal browser con calcolo hash a streaming e sincronizzazione automatica sul backend.
            </p>
          </div>

          {/* Browser badge */}
          {capabilities && (
            <div style={{
              background: '#0f172a',
              border: '1px solid #334155',
              borderRadius: '8px',
              padding: '6px 12px',
              fontSize: '12px',
              display: 'flex',
              alignItems: 'center',
              gap: '8px'
            }}>
              <Cpu size={14} color="#38bdf8" />
              <span>{capabilities.browserName}</span>
              <span style={{ color: capabilities.hasFileSystemAccess ? '#22c55e' : '#f59e0b' }}>
                ({capabilities.hasFileSystemAccess ? 'FSA API Nativa' : 'Fallback Webkit'})
              </span>
            </div>
          )}
        </div>

        {/* Action Bar */}
        <div style={{
          background: '#0f172a',
          border: '1px solid #334155',
          borderRadius: '12px',
          padding: '16px',
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '16px'
        }}>
          {/* Select Source */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span style={{ fontSize: '13px', color: '#94a3b8' }}>Fonte di Destinazione:</span>
            <select
              value={selectedSourceId}
              disabled={isScanning}
              onChange={(e) => setSelectedSourceId(e.target.value)}
              style={{
                background: '#1e293b',
                color: 'white',
                border: '1px solid #334155',
                borderRadius: '8px',
                padding: '8px 12px',
                fontSize: '13px'
              }}
            >
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.source_type})
                </option>
              ))}
            </select>
          </div>

          {/* Start Buttons */}
          <div style={{ display: 'flex', gap: '10px' }}>
            {capabilities?.hasFileSystemAccess ? (
              <button
                onClick={handleSelectFSA}
                disabled={isScanning || !selectedSourceId}
                style={{
                  background: '#0284c7',
                  color: 'white',
                  border: 'none',
                  borderRadius: '8px',
                  padding: '10px 18px',
                  fontSize: '13px',
                  fontWeight: 600,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px'
                }}
              >
                <FolderOpen size={16} />
                Seleziona Cartella (FSA API)
              </button>
            ) : null}

            <input
              type="file"
              ref={fileInputRef}
              // @ts-expect-error - webkitdirectory
              webkitdirectory=""
              directory=""
              multiple
              style={{ display: 'none' }}
              onChange={handleSelectFallback}
            />

            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={isScanning || !selectedSourceId}
              style={{
                background: '#334155',
                color: 'white',
                border: 'none',
                borderRadius: '8px',
                padding: '10px 18px',
                fontSize: '13px',
                fontWeight: 600,
                display: 'flex',
                alignItems: 'center',
                gap: '8px'
              }}
            >
              <FolderOpen size={16} />
              {capabilities?.hasFileSystemAccess ? 'Fallback (Cartella Safari/FF)' : 'Seleziona Cartella'}
            </button>

            {isScanning && (
              <button
                onClick={() => {
                  wasAbortedRef.current = true;
                  engineRef.current?.abort();
                }}
                style={{
                  background: '#f43f5e',
                  color: 'white',
                  border: 'none',
                  borderRadius: '8px',
                  padding: '10px 16px',
                  fontSize: '13px',
                  fontWeight: 600,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <Square size={14} /> Ferma
              </button>
            )}
          </div>
        </div>

        {/* Live Progress Bar and Metrics (if active) */}
        {progress && isScanning && (
          <div style={{ marginTop: '20px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px', fontSize: '13px' }}>
              <span>
                <strong>Scansione in corso: </strong>
                <span style={{ color: '#38bdf8' }}>{progress.processed} di {progress.totalDiscovered} file</span>
              </span>
              <span style={{ color: '#94a3b8' }}>
                Velocità: <strong>{progress.filesPerSecond} file/s</strong> ({progress.mbPerSecond} MB/s)
              </span>
            </div>

            <div style={{ height: '8px', background: '#0f172a', borderRadius: '4px', overflow: 'hidden' }}>
              <div style={{
                height: '100%',
                width: `${progress.totalDiscovered > 0 ? (progress.processed / progress.totalDiscovered) * 100 : 0}%`,
                background: '#0284c7',
                transition: 'width 0.2s ease-out'
              }} />
            </div>

            {progress.currentFile && (
              <div style={{ color: '#64748b', fontSize: '11px', marginTop: '6px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                Elaborazione: {progress.currentFile}
              </div>
            )}
          </div>
        )}
      </div>

      {/* History Table */}
      <div style={{
        background: '#1e293b',
        border: '1px solid #334155',
        borderRadius: '16px',
        padding: '24px'
      }}>
        <h3 style={{ fontSize: '16px', fontWeight: 600, marginBottom: '16px' }}>
          Storico Sessioni di Scansione
        </h3>

        {scans.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '40px', color: '#94a3b8', fontSize: '13px' }}>
            Nessuna sessione di scansione registrata nel backend.
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '13px' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', fontSize: '12px' }}>
                  <th style={{ padding: '12px' }}>Stato</th>
                  <th style={{ padding: '12px' }}>Fonte</th>
                  <th style={{ padding: '12px' }}>File Elaborati</th>
                  <th style={{ padding: '12px' }}>Errori</th>
                  <th style={{ padding: '12px' }}>Inizio</th>
                  <th style={{ padding: '12px' }}>Fine</th>
                </tr>
              </thead>
              <tbody>
                {scans.map((scan) => (
                  <tr key={scan.id} style={{ borderBottom: '1px solid #1e293b' }}>
                    <td style={{ padding: '12px' }}>
                      <span style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '6px',
                        fontSize: '11px',
                        fontWeight: 600,
                        padding: '3px 8px',
                        borderRadius: '6px',
                        background: scan.status === 'completed' ? 'rgba(34, 197, 94, 0.15)' :
                                   scan.status === 'failed' ? 'rgba(244, 63, 94, 0.15)' : 'rgba(56, 189, 248, 0.15)',
                        color: scan.status === 'completed' ? '#22c55e' :
                               scan.status === 'failed' ? '#f43f5e' : '#38bdf8'
                      }}>
                        {scan.status.toUpperCase()}
                      </span>
                    </td>
                    <td style={{ padding: '12px', fontWeight: 500 }}>
                      {scan.source_name || 'Fonte'}
                    </td>
                    <td style={{ padding: '12px' }}>
                      <strong>{scan.processed_files}</strong> / {scan.total_files_discovered || scan.processed_files}
                    </td>
                    <td style={{ padding: '12px', color: scan.failed_files > 0 ? '#f43f5e' : '#94a3b8' }}>
                      {scan.failed_files}
                    </td>
                    <td style={{ padding: '12px', color: '#94a3b8' }}>
                      {new Date(scan.started_at).toLocaleString()}
                    </td>
                    <td style={{ padding: '12px', color: '#94a3b8' }}>
                      {scan.completed_at ? new Date(scan.completed_at).toLocaleTimeString() : 'In corso'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
