import React, { useEffect, useState, useCallback } from 'react';
import {
  ApiClient,
  BackupPlanDetailResponse,
  BackupPlanItemDetail,
  BackupPlanSummary
} from '../../services/api';
import { useToast } from '../../context/ToastContext';
import { useConfirm } from '../../components/ConfirmDialog';
import { formatBytes } from '../../utils/format';
import {
  ShieldCheck,
  HardDrive,
  RefreshCw,
  Trash2,
  Play,
  CheckCircle2,
  Clock,
  AlertTriangle,
  Copy,
  Image as ImageIcon,
  Film,
  Search
} from 'lucide-react';
import { MediaDetailModal } from '../library/MediaDetailModal';



export const BackupPlansView: React.FC = () => {
  const { toast } = useToast();
  const { confirm } = useConfirm();
  const [plans, setPlans] = useState<BackupPlanSummary[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [detail, setDetail] = useState<BackupPlanDetailResponse | null>(null);
  const [loadingPlans, setLoadingPlans] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [executingItemId, setExecutingItemId] = useState<string | null>(null);

  const [itemFilter, setItemFilter] = useState<'all' | 'ready' | 'pending' | 'completed' | 'error'>('all');
  const [sortBy, setSortBy] = useState<'date_desc' | 'date_asc' | 'size_desc' | 'size_asc' | 'name_asc' | 'name_desc'>('size_desc');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [selectedMediaId, setSelectedMediaId] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const limit = 150;

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setOffset(0);
    }, 250);
    return () => clearTimeout(t);
  }, [searchInput]);

  const [sources, setSources] = useState<any[]>([]);
  const [selectedItemIds, setSelectedItemIds] = useState<Set<string>>(new Set());
  const [removingBatch, setRemovingBatch] = useState(false);

  const [editingPath, setEditingPath] = useState(false);
  const [editName, setEditName] = useState('');
  const [editTargetSourceId, setEditTargetSourceId] = useState('');
  const [editStrategy, setEditStrategy] = useState<'mirror_source' | 'pattern'>('mirror_source');
  const [editSubfolder, setEditSubfolder] = useState('');
  const [editPattern, setEditPattern] = useState('{yyyy-mm}/{filename}');
  const [savingPath, setSavingPath] = useState(false);

  useEffect(() => {
    ApiClient.getSources().then(setSources).catch(() => {});
  }, []);

  useEffect(() => {
    setSelectedItemIds(new Set());
  }, [selectedPlanId, itemFilter, offset, debouncedSearch]);

  const loadPlans = useCallback(async (preserveSelection = true) => {
    setLoadingPlans(true);
    try {
      const res = await ApiClient.getBackupPlans();
      setPlans(res.plans || []);
      if (res.plans.length > 0) {
        if (!preserveSelection || !selectedPlanId || !res.plans.some((p) => p.id === selectedPlanId)) {
          setSelectedPlanId(res.plans[0].id);
        }
      } else {
        setSelectedPlanId(null);
        setDetail(null);
      }
    } catch (err) {
      toast.error((err as Error).message || 'Errore nel caricamento dei piani di backup');
    } finally {
      setLoadingPlans(false);
    }
  }, [selectedPlanId]);

  const loadDetail = useCallback(async () => {
    if (!selectedPlanId) {
      setDetail(null);
      return;
    }
    setLoadingDetail(true);
    try {
      const params: { status_filter?: string; ready_only?: boolean; sort_by?: string; search?: string; offset: number; limit: number } = {
        sort_by: sortBy,
        offset,
        limit
      };
      if (debouncedSearch) {
        params.search = debouncedSearch;
      }
      if (itemFilter === 'ready') {
        params.ready_only = true;
      } else if (itemFilter !== 'all') {
        params.status_filter = itemFilter;
      }
      const res = await ApiClient.getBackupPlanDetail(selectedPlanId, params);
      setDetail(res);
      setPlans((prev) => prev.map((p) => (p.id === res.plan.id ? res.plan : p)));
    } catch (err) {
      const msg = (err as Error).message || 'Errore nel caricamento del dettaglio piano';
      toast.error(msg);
      if (msg.toLowerCase().includes('non trovato')) {
        setSelectedPlanId(null);
        setDetail(null);
      }
    } finally {
      setLoadingDetail(false);
    }
  }, [selectedPlanId, itemFilter, sortBy, debouncedSearch, offset]);

  useEffect(() => {
    loadPlans(false);
  }, []);

  useEffect(() => {
    loadDetail();
  }, [selectedPlanId, itemFilter, sortBy, debouncedSearch, offset]);

  const handleExecuteAllReady = async () => {
    if (!detail) return;
    setExecuting(true);
    try {
      const res = await ApiClient.executeBackupPlan(detail.plan.id);
      if (res.copied_count > 0) {
        toast.success(
          `Copiati ${res.copied_count} file (${formatBytes(res.copied_bytes)}) su ${detail.plan.target_source_name || 'destinazione'}!`
        );
      } else if (res.skipped_count > 0) {
        toast.info(`Nessun nuovo file da copiare (${res.skipped_count} già presenti su destinazione).`);
      } else {
        toast.info('Nessun file pronto per la copia al momento.');
      }
      if (res.errors && res.errors.length > 0) {
        toast.error(`${res.errors.length} errori durante la copia.`);
      }
      await loadDetail();
    } catch (err) {
      toast.error((err as Error).message || 'Errore durante l’esecuzione del piano');
    } finally {
      setExecuting(false);
    }
  };

  const handleExecuteSingle = async (item: BackupPlanItemDetail) => {
    if (!detail) return;
    setExecutingItemId(item.id);
    try {
      const res = await ApiClient.executeBackupPlan(detail.plan.id, [item.id]);
      if (res.copied_count > 0) {
        toast.success(`Copiato "${item.filename}" su ${detail.plan.target_source_name}!`);
      } else if (res.errors && res.errors.length > 0) {
        toast.error(res.errors[0].error || 'Errore durante la copia');
      } else {
        toast.info('File già presente o disco sorgente non collegato.');
      }
      await loadDetail();
    } catch (err) {
      toast.error((err as Error).message || 'Errore copia singolo file');
    } finally {
      setExecutingItemId(null);
    }
  };

  const handleRemoveItem = async (item: BackupPlanItemDetail) => {
    if (!detail) return;
    if (!(await confirm({
      title: 'Rimuovi elemento dal piano',
      message: `Rimuovere "${item.filename}" dal piano di backup? (Il file sul disco non verrà toccato)`,
      confirmLabel: 'Rimuovi',
    }))) {
      return;
    }
    try {
      await ApiClient.removeBackupPlanItem(detail.plan.id, item.id);
      toast.success(`"${item.filename}" rimosso dal piano.`);
      await loadDetail();
    } catch (err) {
      toast.error((err as Error).message);
    }
  };

  const handleDeletePlan = async (plan: BackupPlanSummary) => {
    if (!(await confirm({
      title: 'Elimina piano di backup',
      message: `Eliminare il piano di backup "${plan.name}"? (I file sui dischi non verranno toccati)`,
      confirmLabel: 'Elimina piano',
      danger: true,
    }))) {
      return;
    }
    try {
      await ApiClient.deleteBackupPlan(plan.id);
      if (plan.id === selectedPlanId) {
        setSelectedPlanId(null);
        setDetail(null);
      }
      toast.success(`Piano "${plan.name}" eliminato.`);
      await loadPlans(false);
    } catch (err) {
      toast.error((err as Error).message);
    }
  };

  const activePlan = detail?.plan || plans.find((p) => p.id === selectedPlanId) || null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
      {/* Top header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: '20px', fontWeight: 700, color: '#f8fafc', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <ShieldCheck size={22} color="#34d399" />
            Piani di Backup & Sync Differita
          </h2>
          <p style={{ margin: '4px 0 0 0', fontSize: '13px', color: '#94a3b8' }}>
            Salva selezioni o filtri dalla Libreria, collega i dischi esterni quando ti è comodo ed esegui le copie in blocco o singolarmente.
          </p>
        </div>
        <button
          onClick={() => { loadPlans(true); loadDetail(); }}
          disabled={loadingPlans || loadingDetail}
          style={{
            background: '#1e293b',
            border: '1px solid #334155',
            color: '#e2e8f0',
            borderRadius: '8px',
            padding: '8px 14px',
            fontSize: '13px',
            fontWeight: 600,
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            cursor: 'pointer'
          }}
        >
          <RefreshCw size={14} className={loadingPlans || loadingDetail ? 'animate-spin' : ''} />
          Verifica Dischi Collegati
        </button>
      </div>

      {loadingPlans && plans.length === 0 ? (
        <div style={{ padding: '48px', textAlign: 'center', color: '#94a3b8', background: '#0f172a', borderRadius: '12px', border: '1px solid #1e293b' }}>
          Caricamento piani di backup...
        </div>
      ) : plans.length === 0 ? (
        <div style={{ padding: '56px 24px', textAlign: 'center', background: '#0f172a', borderRadius: '12px', border: '1px solid #1e293b' }}>
          <ShieldCheck size={40} color="#334155" style={{ margin: '0 auto 12px auto' }} />
          <div style={{ fontSize: '16px', fontWeight: 600, color: '#e2e8f0', marginBottom: '6px' }}>
            Nessun Piano di Backup salvato
          </div>
          <div style={{ fontSize: '13px', color: '#94a3b8', maxWidth: '520px', margin: '0 auto' }}>
            Vai nella <strong>Libreria</strong>, imposta i filtri (es. Produttore Apple, Non presente in 006_Toshiba, A rischio 1 disco) o seleziona manualmente i media, poi clicca <strong>"Salva in Piano di Backup"</strong>.
          </div>
        </div>
      ) : (
        <div className="backup-plans-split" style={{ display: 'grid', gridTemplateColumns: '270px minmax(0, 1fr)', gap: '18px', alignItems: 'start', width: '100%', maxWidth: '100%' }}>
          {/* Left column: Plans list */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', minWidth: 0 }}>
            {plans.map((p) => {
              const isSelected = p.id === selectedPlanId;
              const pct = p.total_items > 0 ? Math.round((p.completed_items / p.total_items) * 100) : 0;
              return (
                <div
                  key={p.id}
                  onClick={() => { setSelectedPlanId(p.id); setOffset(0); setItemFilter('all'); }}
                  style={{
                    background: isSelected ? '#1e293b' : '#0f172a',
                    border: isSelected ? '1px solid #38bdf8' : '1px solid #1e293b',
                    borderRadius: '12px',
                    padding: '14px',
                    cursor: 'pointer',
                    transition: 'all 0.15s ease'
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
                    <div style={{ fontWeight: 700, fontSize: '14px', color: '#f8fafc', wordBreak: 'break-word' }}>
                      {p.name}
                    </div>
                    <button
                      onClick={(e) => { e.stopPropagation(); handleDeletePlan(p); }}
                      title="Elimina piano"
                      style={{ background: 'transparent', border: 'none', color: '#64748b', cursor: 'pointer', padding: '2px' }}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginTop: '6px', fontSize: '12px', color: '#94a3b8' }}>
                    <HardDrive size={12} color={p.target_online ? '#4ade80' : '#64748b'} />
                    <span>Dest: <strong style={{ color: '#e2e8f0' }}>{p.target_source_name || 'N/D'}</strong></span>
                    <span style={{
                      fontSize: '10px',
                      padding: '1px 6px',
                      borderRadius: '999px',
                      background: p.target_online ? 'rgba(34, 197, 94, 0.15)' : 'rgba(100, 116, 139, 0.2)',
                      color: p.target_online ? '#4ade80' : '#94a3b8',
                      fontWeight: 600
                    }}>
                      {p.target_online ? 'Online' : 'Offline'}
                    </span>
                  </div>

                  {/* Progress bar */}
                  <div style={{ marginTop: '10px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: '#94a3b8', marginBottom: '4px' }}>
                      <span>{p.completed_items} / {p.total_items} copiati ({pct}%)</span>
                      <span>{formatBytes(p.pending_bytes)} rimasti</span>
                    </div>
                    <div style={{ height: '6px', background: '#020617', borderRadius: '999px', overflow: 'hidden' }}>
                      <div style={{ width: `${pct}%`, height: '100%', background: pct === 100 ? '#22c55e' : '#38bdf8', transition: 'width 0.3s ease' }} />
                    </div>
                  </div>

                  {p.ready_now_count > 0 && (
                    <div style={{
                      marginTop: '8px',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '5px',
                      fontSize: '11px',
                      fontWeight: 700,
                      color: '#4ade80',
                      background: 'rgba(34, 197, 94, 0.12)',
                      border: '1px solid rgba(34, 197, 94, 0.3)',
                      borderRadius: '6px',
                      padding: '2px 8px'
                    }}>
                      <Play size={10} fill="#4ade80" /> {p.ready_now_count} pronti ora
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Right column: Selected plan detail */}
          {activePlan && (
            <div style={{ background: '#0f172a', border: '1px solid #1e293b', borderRadius: '12px', padding: '18px', display: 'flex', flexDirection: 'column', gap: '14px', minWidth: 0, overflow: 'hidden' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px', minWidth: 0 }}>
                <div style={{ minWidth: 0, flex: '1 1 300px' }}>
                  <h3 style={{ margin: 0, fontSize: '18px', fontWeight: 700, color: '#f8fafc' }}>{activePlan.name}</h3>
                  {activePlan.description && (
                    <p style={{ margin: '4px 0 0 0', fontSize: '13px', color: '#94a3b8' }}>{activePlan.description}</p>
                  )}
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginTop: '8px', fontSize: '12px', color: '#cbd5e1', flexWrap: 'wrap' }}>
                    <span>
                      Destinazione: <strong>{activePlan.target_source_name}</strong>{' '}
                      ({activePlan.target_online ? <span style={{ color: '#4ade80' }}>Online</span> : <span style={{ color: '#f87171' }}>Offline — collegare il disco</span>})
                    </span>
                    {activePlan.target_subfolder && (
                      <span>Sottocartella: <code>{activePlan.target_subfolder}</code></span>
                    )}
                    <span>
                      Regola percorso:{' '}
                      <code style={{ color: '#38bdf8' }}>
                        {activePlan.path_strategy === 'pattern'
                          ? `${activePlan.target_subfolder ? `${activePlan.target_subfolder}/` : ''}${activePlan.path_pattern || '{yyyy-mm}/{filename}'}`
                          : 'Struttura originale sorgente'}
                      </code>
                    </span>
                    <button
                      onClick={() => {
                        setEditName(activePlan.name || '');
                        setEditTargetSourceId(activePlan.target_source_id || '');
                        setEditStrategy(activePlan.path_strategy || 'mirror_source');
                        setEditSubfolder(activePlan.target_subfolder || '');
                        setEditPattern(activePlan.path_pattern || '{yyyy-mm}/{filename}');
                        setEditingPath((v) => !v);
                      }}
                      style={{
                        background: '#1e293b',
                        border: '1px solid #334155',
                        color: '#e2e8f0',
                        borderRadius: '6px',
                        padding: '2px 8px',
                        fontSize: '11px',
                        cursor: 'pointer'
                      }}
                    >
                      {editingPath ? 'Chiudi' : 'Modifica Piano'}
                    </button>
                  </div>

                  {editingPath && (
                    <div style={{ marginTop: '10px', background: '#020617', border: '1px solid #334155', borderRadius: '8px', padding: '12px', display: 'flex', flexWrap: 'wrap', gap: '10px', alignItems: 'flex-end' }}>
                      <div>
                        <label style={{ display: 'block', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>Nome Piano</label>
                        <input
                          type="text"
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          style={{ background: '#0f172a', border: '1px solid #334155', color: '#f8fafc', borderRadius: '6px', padding: '5px 8px', fontSize: '12px', width: '210px' }}
                        />
                      </div>
                      {sources.length > 0 && (
                        <div>
                          <label style={{ display: 'block', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>Disco Destinazione</label>
                          <select
                            value={editTargetSourceId}
                            onChange={(e) => setEditTargetSourceId(e.target.value)}
                            style={{ background: '#0f172a', border: '1px solid #334155', color: '#f8fafc', borderRadius: '6px', padding: '5px 8px', fontSize: '12px' }}
                          >
                            {sources.map((s) => (
                              <option key={s.id} value={s.id}>{s.name}</option>
                            ))}
                          </select>
                        </div>
                      )}
                      <div>
                        <label style={{ display: 'block', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>Strategia</label>
                        <select
                          value={editStrategy}
                          onChange={(e) => setEditStrategy(e.target.value as 'mirror_source' | 'pattern')}
                          style={{ background: '#0f172a', border: '1px solid #334155', color: '#f8fafc', borderRadius: '6px', padding: '5px 8px', fontSize: '12px' }}
                        >
                          <option value="pattern">Modello Data</option>
                          <option value="mirror_source">Struttura Sorgente</option>
                        </select>
                      </div>
                      <div>
                        <label style={{ display: 'block', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>Cartella base</label>
                        <input
                          type="text"
                          value={editSubfolder}
                          onChange={(e) => setEditSubfolder(e.target.value)}
                          placeholder="es. DL iPhone"
                          style={{ background: '#0f172a', border: '1px solid #334155', color: '#f8fafc', borderRadius: '6px', padding: '5px 8px', fontSize: '12px', width: '130px' }}
                        />
                      </div>
                      {editStrategy === 'pattern' && (
                        <div>
                          <label style={{ display: 'block', fontSize: '11px', color: '#94a3b8', marginBottom: '3px' }}>Modello</label>
                          <input
                            type="text"
                            value={editPattern}
                            onChange={(e) => setEditPattern(e.target.value)}
                            placeholder="{yyyy-mm}/{filename}"
                            style={{ background: '#0f172a', border: '1px solid #334155', color: '#f8fafc', borderRadius: '6px', padding: '5px 8px', fontSize: '12px', fontFamily: 'monospace', width: '175px' }}
                          />
                        </div>
                      )}
                      <button
                        disabled={savingPath}
                        onClick={async () => {
                          setSavingPath(true);
                          try {
                            await ApiClient.updateBackupPlan(activePlan.id, {
                              name: editName.trim() || undefined,
                              target_source_id: editTargetSourceId || undefined,
                              path_strategy: editStrategy,
                              target_subfolder: editSubfolder.trim(),
                              path_pattern: editPattern.trim()
                            });
                            toast.success('Piano di backup aggiornato!');
                            setEditingPath(false);
                            await loadDetail();
                          } catch (err) {
                            toast.error((err as Error).message);
                          } finally {
                            setSavingPath(false);
                          }
                        }}
                        style={{ background: '#0284c7', border: 'none', color: 'white', borderRadius: '6px', padding: '6px 12px', fontSize: '12px', fontWeight: 600, cursor: 'pointer' }}
                      >
                        {savingPath ? 'Salvo...' : 'Salva Modifiche'}
                      </button>
                    </div>
                  )}
                </div>

                <button
                  onClick={handleExecuteAllReady}
                  disabled={executing || activePlan.ready_now_count === 0}
                  style={{
                    background: activePlan.ready_now_count > 0 ? 'linear-gradient(135deg, #16a34a, #15803d)' : '#1e293b',
                    border: 'none',
                    color: activePlan.ready_now_count > 0 ? 'white' : '#64748b',
                    borderRadius: '8px',
                    padding: '10px 16px',
                    fontSize: '13px',
                    fontWeight: 700,
                    display: 'flex',
                    alignItems: 'center',
                    gap: '8px',
                    cursor: activePlan.ready_now_count > 0 && !executing ? 'pointer' : 'not-allowed'
                  }}
                >
                  <Copy size={15} />
                  {executing
                    ? 'Copia in corso...'
                    : `Copia Pronti Ora (${activePlan.ready_now_count})`}
                </button>
              </div>

              {/* Needed source disks */}
              {activePlan.needed_sources.length > 0 && (
                <div style={{ background: '#020617', border: '1px solid #1e293b', borderRadius: '8px', padding: '12px' }}>
                  <div style={{ fontSize: '11px', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: '#94a3b8', marginBottom: '8px' }}>
                    Dischi sorgenti necessari per i file rimanenti
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                    {activePlan.needed_sources.map((ns) => (
                      <div
                        key={ns.id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '6px',
                          padding: '4px 10px',
                          borderRadius: '999px',
                          fontSize: '12px',
                          background: ns.online ? 'rgba(34, 197, 94, 0.12)' : 'rgba(100, 116, 139, 0.15)',
                          border: `1px solid ${ns.online ? 'rgba(34, 197, 94, 0.35)' : '#334155'}`,
                          color: ns.online ? '#86efac' : '#cbd5e1'
                        }}
                      >
                        <span style={{ width: '7px', height: '7px', borderRadius: '50%', background: ns.online ? '#4ade80' : '#64748b' }} />
                        <strong>{ns.name}</strong>
                        <span style={{ color: '#94a3b8' }}>({ns.pending_count} file)</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Filter tabs + Sort + Search */}
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '10px', flexWrap: 'wrap', borderBottom: '1px solid #1e293b', paddingBottom: '10px' }}>
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  {[
                    { id: 'all', label: `Tutti (${activePlan.total_items})` },
                    { id: 'ready', label: `Pronti Ora (${activePlan.ready_now_count})` },
                    { id: 'pending', label: `In Attesa (${activePlan.pending_items})` },
                    { id: 'completed', label: `Completati (${activePlan.completed_items})` },
                    { id: 'error', label: `Errori (${activePlan.error_items})` }
                  ].map((tab) => (
                    <button
                      key={tab.id}
                      onClick={() => { setItemFilter(tab.id as any); setOffset(0); }}
                      style={{
                        background: itemFilter === tab.id ? '#0284c7' : '#1e293b',
                        color: itemFilter === tab.id ? 'white' : '#cbd5e1',
                        border: 'none',
                        borderRadius: '6px',
                        padding: '6px 11px',
                        fontSize: '12px',
                        fontWeight: 600,
                        cursor: 'pointer'
                      }}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>

                <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
                  {selectedItemIds.size > 0 && (
                    <button
                      type="button"
                      disabled={removingBatch}
                      onClick={async () => {
                        if (!activePlan) return;
                        setRemovingBatch(true);
                        try {
                          const res = await ApiClient.removeBackupPlanItemsBatch(activePlan.id, Array.from(selectedItemIds));
                          toast.success(`Rimossi ${res.deleted_count} file dal piano.`);
                          setSelectedItemIds(new Set());
                          await loadDetail();
                        } catch (err) {
                          toast.error((err as Error).message);
                        } finally {
                          setRemovingBatch(false);
                        }
                      }}
                      style={{
                        background: 'rgba(225, 29, 72, 0.18)',
                        border: '1px solid rgba(244, 63, 94, 0.45)',
                        color: '#fda4af',
                        borderRadius: '6px',
                        padding: '5px 10px',
                        fontSize: '12px',
                        fontWeight: 600,
                        cursor: removingBatch ? 'not-allowed' : 'pointer'
                      }}
                    >
                      {removingBatch ? 'Rimozione...' : `Rimuovi selezionati (${selectedItemIds.size})`}
                    </button>
                  )}
                  <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                    <Search size={13} color="#64748b" style={{ position: 'absolute', left: '9px', pointerEvents: 'none' }} />
                    <input
                      type="text"
                      value={searchInput}
                      onChange={(e) => setSearchInput(e.target.value)}
                      placeholder="Cerca file o percorso..."
                      style={{
                        background: '#020617',
                        border: '1px solid #334155',
                        borderRadius: '6px',
                        padding: '5px 10px 5px 28px',
                        color: '#f8fafc',
                        fontSize: '12px',
                        width: '175px'
                      }}
                    />
                  </div>
                  <select
                    value={sortBy}
                    onChange={(e) => { setSortBy(e.target.value as any); setOffset(0); }}
                    style={{
                      background: '#020617',
                      border: '1px solid #334155',
                      borderRadius: '6px',
                      padding: '5px 8px',
                      color: '#e2e8f0',
                      fontSize: '12px',
                      cursor: 'pointer'
                    }}
                  >
                    <option value="size_desc">Dimensione (maggiore)</option>
                    <option value="size_asc">Dimensione (minore)</option>
                    <option value="date_desc">Data scatto (più recente)</option>
                    <option value="date_asc">Data scatto (meno recente)</option>
                    <option value="name_asc">Nome (A-Z)</option>
                    <option value="name_desc">Nome (Z-A)</option>
                  </select>
                </div>
              </div>

              {/* Items table */}
              {loadingDetail && !detail ? (
                <div style={{ padding: '24px', textAlign: 'center', color: '#94a3b8' }}>Caricamento elementi...</div>
              ) : (detail?.items.length || 0) === 0 ? (
                <div style={{ padding: '32px', textAlign: 'center', color: '#64748b', fontSize: '13px' }}>
                  Nessun file corrisponde a questo filtro nel piano.
                </div>
              ) : (
                <div style={{ overflowX: 'auto', width: '100%' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
                    <thead>
                      <tr style={{ borderBottom: '1px solid #1e293b', color: '#94a3b8', textAlign: 'left' }}>
                        <th style={{ padding: '8px 6px', width: '28px' }}>
                          <input
                            type="checkbox"
                            checked={detail!.items.length > 0 && detail!.items.every((it) => selectedItemIds.has(it.id))}
                            onChange={(e) => {
                              if (e.target.checked) {
                                setSelectedItemIds(new Set(detail!.items.map((it) => it.id)));
                              } else {
                                setSelectedItemIds(new Set());
                              }
                            }}
                            style={{ cursor: 'pointer' }}
                          />
                        </th>
                        <th style={{ padding: '8px 8px' }}>File</th>
                        <th style={{ padding: '8px 8px' }}>Percorso Destinazione</th>
                        <th style={{ padding: '8px 8px', whiteSpace: 'nowrap' }}>Dimensione</th>
                        <th style={{ padding: '8px 8px', whiteSpace: 'nowrap' }}>Dischi</th>
                        <th style={{ padding: '8px 8px', whiteSpace: 'nowrap' }}>Protezione</th>
                        <th style={{ padding: '8px 8px', whiteSpace: 'nowrap' }}>Stato</th>
                        <th style={{ padding: '8px 8px', textAlign: 'right', whiteSpace: 'nowrap' }}>Azioni</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail!.items.map((item) => (
                        <tr
                          key={item.id}
                          style={{ borderBottom: '1px solid rgba(30, 41, 59, 0.7)' }}
                        >
                          <td style={{ padding: '7px 6px' }}>
                            <input
                              type="checkbox"
                              checked={selectedItemIds.has(item.id)}
                              onChange={() => {
                                setSelectedItemIds((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(item.id)) next.delete(item.id);
                                  else next.add(item.id);
                                  return next;
                                });
                              }}
                              style={{ cursor: 'pointer' }}
                            />
                          </td>
                          <td style={{ padding: '7px 8px', color: '#f8fafc', fontWeight: 600, maxWidth: '210px' }}>
                            <button
                              type="button"
                              onClick={() => setSelectedMediaId(item.media_id)}
                              title="Apri anteprima e dettagli media"
                              style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: '8px',
                                background: 'transparent',
                                border: 'none',
                                color: '#f8fafc',
                                fontWeight: 600,
                                fontSize: '12px',
                                padding: 0,
                                cursor: 'pointer',
                                textAlign: 'left',
                                maxWidth: '100%'
                              }}
                            >
                              {item.has_thumbnail ? (
                                <img
                                  src={ApiClient.getThumbnailUrl(item.media_id)}
                                  alt={item.filename}
                                  loading="lazy"
                                  decoding="async"
                                  style={{ width: '32px', height: '32px', objectFit: 'cover', borderRadius: '6px', flexShrink: 0, background: '#020617' }}
                                />
                              ) : (
                                <span style={{ width: '32px', height: '32px', borderRadius: '6px', background: '#1e293b', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                                  {item.media_type === 'video' ? <Film size={14} color="#38bdf8" /> : <ImageIcon size={14} color="#94a3b8" />}
                                </span>
                              )}
                              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', textDecoration: 'underline', textDecorationColor: 'rgba(56, 189, 248, 0.35)' }}>
                                {item.filename}
                              </span>
                            </button>
                          </td>
                          <td
                            title={item.dest_relative_path || ''}
                            style={{ padding: '7px 8px', color: '#38bdf8', fontFamily: 'monospace', fontSize: '11px', maxWidth: '220px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                          >
                            {item.dest_relative_path || '—'}
                          </td>
                          <td style={{ padding: '7px 8px', color: '#cbd5e1', whiteSpace: 'nowrap' }}>{formatBytes(item.size_bytes)}</td>
                          <td style={{ padding: '7px 8px', color: '#94a3b8', whiteSpace: 'nowrap' }}>
                            {item.source_names.join(', ') || '—'}
                          </td>
                          <td style={{ padding: '7px 8px', whiteSpace: 'nowrap' }}>
                            <span style={{
                              padding: '2px 7px',
                              borderRadius: '999px',
                              fontSize: '11px',
                              fontWeight: 600,
                              whiteSpace: 'nowrap',
                              background: item.protection_status === 'protected'
                                ? 'rgba(34, 197, 94, 0.15)'
                                : 'rgba(245, 158, 11, 0.15)',
                              color: item.protection_status === 'protected' ? '#4ade80' : '#fbbf24'
                            }}>
                              {item.protection_status === 'protected' ? 'Protetto' : 'A rischio'}
                            </span>
                          </td>
                          <td style={{ padding: '7px 8px', whiteSpace: 'nowrap' }}>
                            {item.status === 'completed' ? (
                              <span style={{ color: '#4ade80', display: 'inline-flex', alignItems: 'center', gap: '4px', fontWeight: 600 }}>
                                <CheckCircle2 size={13} /> Copiato
                              </span>
                            ) : item.status === 'error' ? (
                              <span title={item.error_message || ''} style={{ color: '#f87171', display: 'inline-flex', alignItems: 'center', gap: '4px', fontWeight: 600 }}>
                                <AlertTriangle size={13} /> Errore
                              </span>
                            ) : item.is_ready_now ? (
                              <span style={{ color: '#38bdf8', display: 'inline-flex', alignItems: 'center', gap: '4px', fontWeight: 600 }}>
                                <Play size={12} /> Pronto ora
                              </span>
                            ) : (
                              <span style={{ color: '#94a3b8', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                                <Clock size={12} /> In attesa disco
                              </span>
                            )}
                          </td>
                          <td style={{ padding: '8px 10px', textAlign: 'right' }}>
                            <div style={{ display: 'inline-flex', gap: '6px' }}>
                              {item.status !== 'completed' && (
                                <button
                                  onClick={() => handleExecuteSingle(item)}
                                  disabled={!item.is_ready_now || executingItemId === item.id}
                                  title={item.is_ready_now ? 'Copia questo file ora' : 'Collega sorgente e destinazione per copiare'}
                                  style={{
                                    background: item.is_ready_now ? '#0284c7' : '#1e293b',
                                    color: item.is_ready_now ? 'white' : '#64748b',
                                    border: 'none',
                                    borderRadius: '6px',
                                    padding: '4px 10px',
                                    fontSize: '11px',
                                    fontWeight: 600,
                                    cursor: item.is_ready_now ? 'pointer' : 'not-allowed'
                                  }}
                                >
                                  {executingItemId === item.id ? 'Copia...' : 'Copia ora'}
                                </button>
                              )}
                              <button
                                onClick={() => handleRemoveItem(item)}
                                title="Rimuovi dal piano"
                                style={{
                                  background: 'transparent',
                                  border: '1px solid #334155',
                                  color: '#94a3b8',
                                  borderRadius: '6px',
                                  padding: '4px 8px',
                                  fontSize: '11px',
                                  cursor: 'pointer'
                                }}
                              >
                                Rimuovi
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>

                  {/* Pagination */}
                  {detail && detail.total_filtered_items > limit && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '12px', fontSize: '12px', color: '#94a3b8' }}>
                      <span>
                        Mostrati {offset + 1}–{Math.min(offset + limit, detail.total_filtered_items)} di {detail.total_filtered_items}
                      </span>
                      <div style={{ display: 'flex', gap: '8px' }}>
                        <button
                          disabled={offset === 0}
                          onClick={() => setOffset((o) => Math.max(0, o - limit))}
                          style={{ background: '#1e293b', border: '1px solid #334155', color: '#e2e8f0', borderRadius: '6px', padding: '4px 10px', cursor: offset === 0 ? 'not-allowed' : 'pointer' }}
                        >
                          Precedenti
                        </button>
                        <button
                          disabled={offset + limit >= detail.total_filtered_items}
                          onClick={() => setOffset((o) => o + limit)}
                          style={{ background: '#1e293b', border: '1px solid #334155', color: '#e2e8f0', borderRadius: '6px', padding: '4px 10px', cursor: offset + limit >= detail.total_filtered_items ? 'not-allowed' : 'pointer' }}
                        >
                          Successivi
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {selectedMediaId && (() => {
        const itemsList = detail?.items || [];
        const idx = itemsList.findIndex((it) => it.media_id === selectedMediaId);
        const hasPrev = idx > 0;
        const hasNext = idx >= 0 && idx < itemsList.length - 1;
        return (
          <MediaDetailModal
            mediaId={selectedMediaId}
            onClose={() => setSelectedMediaId(null)}
            hasPrev={hasPrev}
            hasNext={hasNext}
            onPrev={() => hasPrev && setSelectedMediaId(itemsList[idx - 1].media_id)}
            onNext={() => hasNext && setSelectedMediaId(itemsList[idx + 1].media_id)}
            onMediaUpdated={() => loadDetail()}
          />
        );
      })()}
    </div>
  );
};
