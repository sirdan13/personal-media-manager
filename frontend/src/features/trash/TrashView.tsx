import React, { useEffect, useState } from 'react';
import { ApiClient } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import {
  Trash2,
  HardDrive,
  FolderOpen,
  RotateCcw,
  RefreshCw,
  AlertTriangle,
  CheckCircle2,
  Image as ImageIcon
} from 'lucide-react';

export const TrashView: React.FC = () => {
  const { toast } = useToast();
  const [data, setData] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [selectedSourceId, setSelectedSourceId] = useState<string>('');
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const loadTrash = async () => {
    try {
      setLoading(true);
      const res = await ApiClient.getTrashedFiles();
      setData(res);
    } catch (err: any) {
      toast.error(err?.message || 'Impossibile caricare il cestino');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadTrash();
  }, []);

  const formatBytes = (bytes?: number) => {
    if (!bytes || bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  };

  const handleRevealTrashFolder = async (src: any) => {
    try {
      await ApiClient.revealTrashFolder(src.source_id);
      toast.success(`Cartella .pmm_trash aperta nel Finder (${src.source_name})`);
    } catch (err: any) {
      toast.error(err?.message || 'Impossibile aprire nel Finder');
    }
  };

  const handleRestoreFiles = async (fileIds: string[]) => {
    if (fileIds.length === 0) return;
    setBusyAction('restore');
    try {
      const res = await ApiClient.restoreTrashedFiles(fileIds);
      if (res.errors && res.errors.length > 0) {
        toast.info(`Ripristinati ${res.restored_count} file (${res.errors.length} errori).`);
      } else {
        toast.success(`Ripristinati ${res.restored_count} file nella posizione originale!`);
      }
      await loadTrash();
    } catch (err: any) {
      toast.error(err?.message || 'Errore durante il ripristino');
    } finally {
      setBusyAction(null);
    }
  };

  const handleEmptyTrash = async (opts?: { sourceId?: string; sourceName?: string; fileIds?: string[]; label?: string }) => {
    const label = opts?.label || (opts?.sourceName ? `sul disco "${opts.sourceName}"` : 'su TUTTI i dischi collegati');
    const confirmed = window.confirm(
      `ATTENZIONE — ELIMINAZIONE DEFINITIVA\n\n` +
      `Stai per svuotare definitivamente i file in .pmm_trash ${label}.\n` +
      `Lo spazio verrà liberato fisicamente e i file non potranno più essere recuperati.\n\nProcedere?`
    );
    if (!confirmed) return;

    setBusyAction(opts?.sourceId || 'empty-all');
    try {
      const res = await ApiClient.emptyTrash({
        source_id: opts?.sourceId,
        file_ids: opts?.fileIds
      });
      if (res.errors && res.errors.length > 0) {
        toast.info(`Eliminati ${res.deleted_files_count} file (${formatBytes(res.freed_bytes)} liberati). ${res.errors.length} errori/dischi offline.`);
      } else {
        toast.success(`Svuotato! Eliminati ${res.deleted_files_count} file e liberati ${formatBytes(res.freed_bytes)}.`);
      }
      await loadTrash();
    } catch (err: any) {
      toast.error(err?.message || 'Errore durante lo svuotamento del cestino');
    } finally {
      setBusyAction(null);
    }
  };

  const bySource: any[] = data?.by_source || [];
  const totalEffectiveBytes = data?.total_effective_bytes ?? data?.total_bytes ?? 0;
  const totalEffectiveCount = data?.total_effective_count ?? data?.total_count ?? 0;
  const items: any[] = (data?.items || []).filter((it: any) => !selectedSourceId || it.source_id === selectedSourceId);
  const sourcesWithTrash = bySource.filter((s) => (s.effective_count || 0) > 0 || (s.effective_bytes || 0) > 0);
  const cleanSources = bySource.filter((s) => (s.effective_count || 0) === 0 && (s.effective_bytes || 0) === 0);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      {/* Header Banner */}
      <div style={{
        background: '#1e293b',
        border: '1px solid #334155',
        borderRadius: '14px',
        padding: '20px 24px',
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'space-between',
        alignItems: 'center',
        gap: '16px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '44px',
            height: '44px',
            borderRadius: '12px',
            background: 'rgba(244, 63, 94, 0.15)',
            border: '1px solid rgba(244, 63, 94, 0.35)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#f43f5e'
          }}>
            <Trash2 size={22} />
          </div>
          <div>
            <h2 style={{ margin: 0, fontSize: '18px', fontWeight: 700, color: '#f8fafc' }}>
              Cestino per Dispositivo (.pmm_trash)
            </h2>
            <p style={{ margin: '4px 0 0', fontSize: '12px', color: '#94a3b8' }}>
              Controlla quanto spazio occupano le cartelle nascoste <code>.pmm_trash</code> su ogni disco, aprile nel Finder, ripristina o svuota definitivamente.
            </p>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
          <button
            type="button"
            onClick={loadTrash}
            disabled={loading}
            style={{
              background: '#0f172a',
              border: '1px solid #334155',
              color: '#cbd5e1',
              borderRadius: '8px',
              padding: '8px 14px',
              fontSize: '12px',
              fontWeight: 600,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              cursor: 'pointer'
            }}
          >
            <RefreshCw size={14} className={loading ? 'spin' : ''} /> Aggiorna
          </button>

          {totalEffectiveCount > 0 && (
            <button
              type="button"
              onClick={() => handleEmptyTrash()}
              disabled={busyAction !== null}
              style={{
                background: '#e11d48',
                border: 'none',
                color: 'white',
                borderRadius: '8px',
                padding: '9px 16px',
                fontSize: '12px',
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                cursor: busyAction ? 'wait' : 'pointer',
                boxShadow: '0 4px 12px rgba(225, 29, 72, 0.35)'
              }}
            >
              <Trash2 size={14} />
              Svuota Tutto ({formatBytes(totalEffectiveBytes)})
            </button>
          )}
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '14px' }}>
        <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '12px', padding: '16px' }}>
          <div style={{ fontSize: '11px', color: '#94a3b8', fontWeight: 600, textTransform: 'uppercase' }}>Spazio Totale Occupato</div>
          <div style={{ fontSize: '24px', fontWeight: 800, color: totalEffectiveBytes > 0 ? '#f87171' : '#4ade80', marginTop: '4px' }}>
            {formatBytes(totalEffectiveBytes)}
          </div>
        </div>
        <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '12px', padding: '16px' }}>
          <div style={{ fontSize: '11px', color: '#94a3b8', fontWeight: 600, textTransform: 'uppercase' }}>File in .pmm_trash</div>
          <div style={{ fontSize: '24px', fontWeight: 800, color: '#f8fafc', marginTop: '4px' }}>
            {totalEffectiveCount}
          </div>
        </div>
        <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '12px', padding: '16px' }}>
          <div style={{ fontSize: '11px', color: '#94a3b8', fontWeight: 600, textTransform: 'uppercase' }}>Dischi con Cestino Pieno</div>
          <div style={{ fontSize: '24px', fontWeight: 800, color: '#38bdf8', marginTop: '4px' }}>
            {sourcesWithTrash.length} <span style={{ fontSize: '13px', fontWeight: 500, color: '#94a3b8' }}>su {bySource.length}</span>
          </div>
        </div>
      </div>

      {/* Per-Device Cards */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <h3 style={{ margin: 0, fontSize: '15px', fontWeight: 700, color: '#e2e8f0' }}>
          Stato Cestino per Dispositivo di Archiviazione
        </h3>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '14px' }}>
          {bySource.map((src) => {
            const effBytes = src.effective_bytes || 0;
            const effCount = src.effective_count || 0;
            const sharePct = totalEffectiveBytes > 0 ? Math.round((effBytes / totalEffectiveBytes) * 100) : 0;
            const isSelected = selectedSourceId === src.source_id;
            const onlineIds = items.filter((i) => i.source_id === src.source_id && i.is_source_online).map((i) => i.file_id);

            return (
              <div
                key={src.source_id}
                style={{
                  background: '#1e293b',
                  border: isSelected ? '1px solid #38bdf8' : '1px solid #334155',
                  borderRadius: '12px',
                  padding: '16px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '12px'
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '10px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
                    <HardDrive size={18} color={src.is_online ? '#38bdf8' : '#64748b'} style={{ flexShrink: 0 }} />
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 700, fontSize: '14px', color: '#f8fafc', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {src.source_name}
                      </div>
                      <div style={{ fontSize: '11px', color: '#64748b', fontFamily: 'monospace', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={src.trash_folder_path || ''}>
                        {src.trash_folder_path || 'Percorso non configurato'}
                      </div>
                    </div>
                  </div>
                  <span style={{
                    fontSize: '11px',
                    fontWeight: 600,
                    padding: '2px 8px',
                    borderRadius: '999px',
                    background: src.is_online ? 'rgba(34, 197, 94, 0.15)' : 'rgba(100, 116, 139, 0.2)',
                    color: src.is_online ? '#4ade80' : '#94a3b8',
                    flexShrink: 0
                  }}>
                    {src.is_online ? 'Online' : 'Offline'}
                  </span>
                </div>

                {/* Usage bar */}
                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', marginBottom: '6px' }}>
                    <span style={{ color: '#cbd5e1' }}>
                      <strong>{effCount}</strong> {effCount === 1 ? 'file' : 'file'}
                      {src.disk_bytes > src.bytes && (
                        <span style={{ color: '#f59e0b', fontSize: '11px', marginLeft: '6px' }}>
                          (rilevati fisicamente su disco)
                        </span>
                      )}
                    </span>
                    <strong style={{ color: effBytes > 0 ? '#f87171' : '#4ade80' }}>
                      {formatBytes(effBytes)}
                    </strong>
                  </div>
                  <div style={{ height: '7px', background: '#0f172a', borderRadius: '999px', overflow: 'hidden' }}>
                    <div style={{
                      width: `${effBytes > 0 ? Math.max(4, sharePct) : 0}%`,
                      height: '100%',
                      background: effBytes > 0 ? 'linear-gradient(90deg, #f43f5e, #fb7185)' : '#22c55e',
                      transition: 'width 0.3s ease'
                    }} />
                  </div>
                </div>

                {/* Device actions */}
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '2px' }}>
                  {src.is_online && effBytes > 0 && (
                    <button
                      type="button"
                      onClick={() => handleRevealTrashFolder(src)}
                      title="Apri la cartella nascosta .pmm_trash direttamente nel Finder"
                      style={{
                        background: '#0f172a',
                        border: '1px solid #334155',
                        color: '#38bdf8',
                        borderRadius: '6px',
                        padding: '6px 10px',
                        fontSize: '11px',
                        fontWeight: 600,
                        cursor: 'pointer',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '5px'
                      }}
                    >
                      <FolderOpen size={13} /> Apri nel Finder
                    </button>
                  )}

                  {src.count > 0 && (
                    <button
                      type="button"
                      onClick={() => setSelectedSourceId(isSelected ? '' : src.source_id)}
                      style={{
                        background: isSelected ? 'rgba(56, 189, 248, 0.2)' : '#0f172a',
                        border: isSelected ? '1px solid #38bdf8' : '1px solid #334155',
                        color: isSelected ? '#38bdf8' : '#cbd5e1',
                        borderRadius: '6px',
                        padding: '6px 10px',
                        fontSize: '11px',
                        fontWeight: 600,
                        cursor: 'pointer'
                      }}
                    >
                      {isSelected ? 'Mostra Tutti' : `Vedi ${src.count} file`}
                    </button>
                  )}

                  {src.is_online && onlineIds.length > 0 && (
                    <button
                      type="button"
                      onClick={() => handleRestoreFiles(onlineIds)}
                      disabled={busyAction !== null}
                      style={{
                        background: 'rgba(34, 197, 94, 0.15)',
                        border: '1px solid rgba(34, 197, 94, 0.4)',
                        color: '#4ade80',
                        borderRadius: '6px',
                        padding: '6px 10px',
                        fontSize: '11px',
                        fontWeight: 600,
                        cursor: 'pointer',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '4px'
                      }}
                    >
                      <RotateCcw size={12} /> Ripristina
                    </button>
                  )}

                  {src.is_online && effBytes > 0 && (
                    <button
                      type="button"
                      onClick={() => handleEmptyTrash({ sourceId: src.source_id, sourceName: src.source_name })}
                      disabled={busyAction !== null}
                      style={{
                        background: 'rgba(244, 63, 94, 0.15)',
                        border: '1px solid rgba(244, 63, 94, 0.45)',
                        color: '#fda4af',
                        borderRadius: '6px',
                        padding: '6px 10px',
                        fontSize: '11px',
                        fontWeight: 700,
                        cursor: 'pointer',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '4px',
                        marginLeft: 'auto'
                      }}
                    >
                      <Trash2 size={12} /> Svuota Disco
                    </button>
                  )}

                  {!src.is_online && effBytes > 0 && (
                    <span style={{ fontSize: '11px', color: '#f59e0b', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                      <AlertTriangle size={12} /> Collega il disco per svuotare o aprire
                    </span>
                  )}

                  {effBytes === 0 && (
                    <span style={{ fontSize: '11px', color: '#4ade80', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                      <CheckCircle2 size={12} /> Cestino vuoto
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Trashed Files Table */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
          <h3 style={{ margin: 0, fontSize: '15px', fontWeight: 700, color: '#e2e8f0' }}>
            Dettaglio File nel Cestino ({items.length})
            {selectedSourceId && (
              <button
                type="button"
                onClick={() => setSelectedSourceId('')}
                style={{ marginLeft: '10px', fontSize: '11px', background: '#334155', color: 'white', border: 'none', borderRadius: '5px', padding: '3px 8px', cursor: 'pointer' }}
              >
                Rimuovi filtro disco ×
              </button>
            )}
          </h3>
        </div>

        {loading && !data ? (
          <div style={{ textAlign: 'center', padding: '50px', color: '#94a3b8' }}>
            Analisi cestini in corso...
          </div>
        ) : items.length === 0 ? (
          <div style={{
            background: '#1e293b',
            border: '1px dashed #334155',
            borderRadius: '14px',
            padding: '48px 20px',
            textAlign: 'center',
            color: '#94a3b8'
          }}>
            <CheckCircle2 size={40} color="#22c55e" style={{ margin: '0 auto 12px' }} />
            <div style={{ fontSize: '15px', fontWeight: 600, color: '#f8fafc' }}>
              {cleanSources.length === bySource.length ? 'Tutti i cestini sono vuoti' : 'Nessun file indicizzato nel cestino per questo filtro'}
            </div>
            <p style={{ fontSize: '12px', marginTop: '6px' }}>
              I file che cestini dalla Libreria o dai Duplicati vengono parcheggiati qui in sicurezza prima dell'eliminazione definitiva.
            </p>
          </div>
        ) : (
          <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '12px', overflow: 'hidden', overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '13px' }}>
              <thead>
                <tr style={{ background: '#0f172a', borderBottom: '1px solid #334155', color: '#94a3b8', fontSize: '11px', textTransform: 'uppercase' }}>
                  <th style={{ padding: '10px 12px' }}>File</th>
                  <th style={{ padding: '10px 10px' }}>Dispositivo</th>
                  <th style={{ padding: '10px 10px' }}>Percorso Originale</th>
                  <th style={{ padding: '10px 10px' }}>Dimensione</th>
                  <th style={{ padding: '10px 10px' }}>Data Cestino</th>
                  <th style={{ padding: '10px 12px', textAlign: 'right' }}>Azioni</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.file_id} style={{ borderBottom: '1px solid #1e293b' }}>
                    <td style={{ padding: '8px 12px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                        {item.has_thumbnail ? (
                          <img
                            src={ApiClient.getThumbnailUrl(item.media_id)}
                            alt={item.filename}
                            style={{ width: '36px', height: '36px', objectFit: 'cover', borderRadius: '6px', background: '#0f172a' }}
                          />
                        ) : (
                          <div style={{ width: '36px', height: '36px', borderRadius: '6px', background: '#0f172a', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b' }}>
                            <ImageIcon size={16} />
                          </div>
                        )}
                        <span style={{ fontWeight: 600, color: '#f8fafc' }}>{item.filename}</span>
                      </div>
                    </td>
                    <td style={{ padding: '8px 10px', whiteSpace: 'nowrap' }}>
                      <span style={{ color: item.is_source_online ? '#38bdf8' : '#94a3b8', fontWeight: 600, fontSize: '12px' }}>
                        {item.source_name}
                      </span>
                    </td>
                    <td style={{ padding: '8px 10px', color: '#94a3b8', fontSize: '11px', fontFamily: 'monospace', maxWidth: '300px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={item.original_relative_path}>
                      {item.original_relative_path}
                    </td>
                    <td style={{ padding: '8px 10px', color: '#cbd5e1', whiteSpace: 'nowrap' }}>
                      {formatBytes(item.size_bytes)}
                    </td>
                    <td style={{ padding: '8px 10px', color: '#94a3b8', fontSize: '12px', whiteSpace: 'nowrap' }}>
                      {item.trashed_at ? new Date(item.trashed_at).toLocaleDateString() : '—'}
                    </td>
                    <td style={{ padding: '8px 12px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                      <div style={{ display: 'inline-flex', gap: '6px' }}>
                        <button
                          type="button"
                          disabled={!item.is_source_online || busyAction !== null}
                          onClick={() => handleRestoreFiles([item.file_id])}
                          style={{
                            background: 'rgba(34, 197, 94, 0.15)',
                            border: '1px solid rgba(34, 197, 94, 0.4)',
                            color: item.is_source_online ? '#4ade80' : '#64748b',
                            borderRadius: '6px',
                            padding: '4px 10px',
                            fontSize: '11px',
                            fontWeight: 600,
                            cursor: item.is_source_online ? 'pointer' : 'not-allowed'
                          }}
                        >
                          Ripristina
                        </button>
                        <button
                          type="button"
                          disabled={!item.is_source_online || busyAction !== null}
                          onClick={() => handleEmptyTrash({ fileIds: [item.file_id], label: `"${item.filename}"` })}
                          style={{
                            background: 'rgba(244, 63, 94, 0.15)',
                            border: '1px solid rgba(244, 63, 94, 0.4)',
                            color: item.is_source_online ? '#fda4af' : '#64748b',
                            borderRadius: '6px',
                            padding: '4px 10px',
                            fontSize: '11px',
                            fontWeight: 600,
                            cursor: item.is_source_online ? 'pointer' : 'not-allowed'
                          }}
                        >
                          Elimina
                        </button>
                      </div>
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
