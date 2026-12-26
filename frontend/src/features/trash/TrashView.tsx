import React, { useEffect, useState, useMemo } from 'react';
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
  Image as ImageIcon,
  Search,
  X,
  ArrowUp,
  ArrowDown,
  CheckSquare,
  Square
} from 'lucide-react';

type TrashSortKey = 'filename' | 'extension' | 'source_name' | 'original_relative_path' | 'size_bytes' | 'trashed_at';

export const TrashView: React.FC = () => {
  const { toast } = useToast();
  const [data, setData] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [selectedSourceId, setSelectedSourceId] = useState<string>('');
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [extFilter, setExtFilter] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<'' | 'online' | 'offline'>('');
  const [sortKey, setSortKey] = useState<TrashSortKey>('trashed_at');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [selectedFileIds, setSelectedFileIds] = useState<Set<string>>(new Set());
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

  // Avoid batch actions targeting rows hidden by changed filters/search
  useEffect(() => {
    setSelectedFileIds(new Set());
  }, [selectedSourceId, extFilter, statusFilter, searchTerm]);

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
  const allItems: any[] = data?.items || [];

  const getExt = (filename: string) => {
    const idx = (filename || '').lastIndexOf('.');
    return idx >= 0 ? filename.slice(idx + 1).toUpperCase() : '—';
  };

  const availableExtensions = useMemo(() => {
    const set = new Set<string>();
    allItems.forEach((it) => {
      const e = getExt(it.filename);
      if (e !== '—') set.add(e);
    });
    return Array.from(set).sort();
  }, [allItems]);

  const items = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    const filtered = allItems.filter((it) => {
      if (selectedSourceId && it.source_id !== selectedSourceId) return false;
      if (extFilter && getExt(it.filename) !== extFilter) return false;
      if (statusFilter === 'online' && !it.is_source_online) return false;
      if (statusFilter === 'offline' && it.is_source_online) return false;
      if (q) {
        const hay = `${it.filename || ''} ${it.original_relative_path || ''} ${it.source_name || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sorted = [...filtered].sort((a, b) => {
      let cmp = 0;
      if (sortKey === 'size_bytes') {
        cmp = (a.size_bytes || 0) - (b.size_bytes || 0);
      } else if (sortKey === 'trashed_at') {
        const ta = a.trashed_at ? new Date(a.trashed_at).getTime() : 0;
        const tb = b.trashed_at ? new Date(b.trashed_at).getTime() : 0;
        cmp = ta - tb;
      } else if (sortKey === 'extension') {
        cmp = getExt(a.filename).localeCompare(getExt(b.filename));
      } else {
        cmp = String(a[sortKey] || '').localeCompare(String(b[sortKey] || ''));
      }
      return sortDir === 'asc' ? cmp : -cmp;
    });
    return sorted;
  }, [allItems, selectedSourceId, extFilter, statusFilter, searchTerm, sortKey, sortDir]);

  const handleSort = (key: TrashSortKey) => {
    if (sortKey === key) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDir(key === 'size_bytes' || key === 'trashed_at' ? 'desc' : 'asc');
    }
  };

  const toggleSelectFile = (fileId: string) => {
    setSelectedFileIds((prev) => {
      const next = new Set(prev);
      if (next.has(fileId)) next.delete(fileId);
      else next.add(fileId);
      return next;
    });
  };

  const toggleSelectAllVisible = () => {
    if (items.length > 0 && items.every((it) => selectedFileIds.has(it.file_id))) {
      setSelectedFileIds(new Set());
    } else {
      setSelectedFileIds(new Set(items.map((it) => it.file_id)));
    }
  };

  const renderSortHeader = (label: string, key: TrashSortKey) => {
    const active = sortKey === key;
    return (
      <th
        onClick={() => handleSort(key)}
        style={{
          padding: '10px 10px',
          cursor: 'pointer',
          userSelect: 'none',
          color: active ? '#38bdf8' : '#94a3b8',
          whiteSpace: 'nowrap'
        }}
        title={`Ordina per ${label}`}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
          {label}
          {active && (sortDir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
        </span>
      </th>
    );
  };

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
            Dettaglio File nel Cestino ({items.length}{items.length !== allItems.length ? ` di ${allItems.length}` : ''})
          </h3>

          {selectedFileIds.size > 0 && (
            <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
              <span style={{ fontSize: '12px', color: '#38bdf8', fontWeight: 600 }}>
                {selectedFileIds.size} selezionati
              </span>
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={async () => {
                  const ids = Array.from(selectedFileIds);
                  await handleRestoreFiles(ids);
                  setSelectedFileIds(new Set());
                }}
                style={{
                  background: 'rgba(34, 197, 94, 0.18)',
                  border: '1px solid rgba(34, 197, 94, 0.45)',
                  color: '#4ade80',
                  borderRadius: '6px',
                  padding: '5px 10px',
                  fontSize: '11px',
                  fontWeight: 600,
                  cursor: 'pointer'
                }}
              >
                Ripristina selezionati
              </button>
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={async () => {
                  const ids = Array.from(selectedFileIds);
                  await handleEmptyTrash({ fileIds: ids, label: `${ids.length} file selezionati` });
                  setSelectedFileIds(new Set());
                }}
                style={{
                  background: '#e11d48',
                  border: 'none',
                  color: 'white',
                  borderRadius: '6px',
                  padding: '5px 10px',
                  fontSize: '11px',
                  fontWeight: 700,
                  cursor: 'pointer'
                }}
              >
                Elimina selezionati
              </button>
            </div>
          )}
        </div>

        {/* Filter Bar for Trashed Files */}
        {allItems.length > 0 && (
          <div style={{
            background: '#1e293b',
            border: '1px solid #334155',
            borderRadius: '10px',
            padding: '10px 12px',
            display: 'flex',
            flexWrap: 'wrap',
            gap: '10px',
            alignItems: 'center'
          }}>
            <div style={{ position: 'relative', flex: '1 1 220px' }}>
              <Search size={14} color="#64748b" style={{ position: 'absolute', left: '10px', top: '9px' }} />
              <input
                type="text"
                placeholder="Cerca per nome file o percorso..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                style={{
                  width: '100%',
                  background: '#0f172a',
                  border: '1px solid #334155',
                  borderRadius: '7px',
                  padding: '6px 28px 6px 30px',
                  color: 'white',
                  fontSize: '12px'
                }}
              />
              {searchTerm && (
                <button
                  type="button"
                  onClick={() => setSearchTerm('')}
                  style={{ position: 'absolute', right: '8px', top: '7px', background: 'transparent', border: 'none', color: '#94a3b8', cursor: 'pointer', padding: 0 }}
                >
                  <X size={13} />
                </button>
              )}
            </div>

            <select
              value={selectedSourceId}
              onChange={(e) => setSelectedSourceId(e.target.value)}
              style={{ background: '#0f172a', border: '1px solid #334155', borderRadius: '7px', padding: '6px 10px', color: 'white', fontSize: '12px' }}
            >
              <option value="">Tutti i dispositivi</option>
              {bySource.filter((s) => s.count > 0).map((s) => (
                <option key={s.source_id} value={s.source_id}>{s.source_name} ({s.count})</option>
              ))}
            </select>

            <select
              value={extFilter}
              onChange={(e) => setExtFilter(e.target.value)}
              style={{ background: '#0f172a', border: '1px solid #334155', borderRadius: '7px', padding: '6px 10px', color: 'white', fontSize: '12px' }}
            >
              <option value="">Tutti i formati</option>
              {availableExtensions.map((ext) => (
                <option key={ext} value={ext}>{ext}</option>
              ))}
            </select>

            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as '' | 'online' | 'offline')}
              style={{ background: '#0f172a', border: '1px solid #334155', borderRadius: '7px', padding: '6px 10px', color: 'white', fontSize: '12px' }}
            >
              <option value="">Tutti gli stati</option>
              <option value="online">Solo dischi Online</option>
              <option value="offline">Solo dischi Offline</option>
            </select>

            {(searchTerm || selectedSourceId || extFilter || statusFilter) && (
              <button
                type="button"
                onClick={() => { setSearchTerm(''); setSelectedSourceId(''); setExtFilter(''); setStatusFilter(''); }}
                style={{ background: '#334155', border: 'none', color: '#f8fafc', borderRadius: '7px', padding: '6px 10px', fontSize: '11px', fontWeight: 600, cursor: 'pointer' }}
              >
                Ripristina filtri
              </button>
            )}
          </div>
        )}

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
              {cleanSources.length === bySource.length ? 'Tutti i cestini sono vuoti' : 'Nessun file trovato per i filtri selezionati'}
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
                  <th style={{ padding: '10px 12px', width: '34px' }}>
                    <button
                      type="button"
                      onClick={toggleSelectAllVisible}
                      style={{ background: 'transparent', border: 'none', color: items.length > 0 && items.every((it) => selectedFileIds.has(it.file_id)) ? '#38bdf8' : '#64748b', cursor: 'pointer', display: 'flex', padding: 0 }}
                      title="Seleziona / deseleziona tutti"
                    >
                      {items.length > 0 && items.every((it) => selectedFileIds.has(it.file_id)) ? <CheckSquare size={15} /> : <Square size={15} />}
                    </button>
                  </th>
                  {renderSortHeader('File', 'filename')}
                  {renderSortHeader('Formato', 'extension')}
                  {renderSortHeader('Dispositivo', 'source_name')}
                  {renderSortHeader('Percorso Originale', 'original_relative_path')}
                  {renderSortHeader('Dimensione', 'size_bytes')}
                  {renderSortHeader('Data Cestino', 'trashed_at')}
                  <th style={{ padding: '10px 12px', textAlign: 'right' }}>Azioni</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const isChecked = selectedFileIds.has(item.file_id);
                  return (
                  <tr key={item.file_id} style={{ borderBottom: '1px solid #1e293b', background: isChecked ? 'rgba(2, 132, 199, 0.14)' : 'transparent' }}>
                    <td style={{ padding: '8px 12px' }}>
                      <button
                        type="button"
                        onClick={() => toggleSelectFile(item.file_id)}
                        style={{ background: 'transparent', border: 'none', color: isChecked ? '#38bdf8' : '#64748b', cursor: 'pointer', display: 'flex', padding: 0 }}
                      >
                        {isChecked ? <CheckSquare size={15} /> : <Square size={15} />}
                      </button>
                    </td>
                    <td style={{ padding: '8px 10px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                        {item.has_thumbnail ? (
                          <img
                            src={ApiClient.getThumbnailUrl(item.media_id)}
                            alt={item.filename}
                            loading="lazy"
                            decoding="async"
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
                    <td style={{ padding: '8px 10px', color: '#94a3b8', fontSize: '11px', fontWeight: 600 }}>
                      {getExt(item.filename)}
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
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
