import React, { useEffect, useState, useCallback } from 'react';
import {
  ApiClient,
  BrowseFileItem,
  BrowseFolderItem,
  BrowseSourceResponse
} from '../../services/api';
import { MediaDetailModal } from '../library/MediaDetailModal';
import {
  Folder,
  FolderOpen,
  HardDrive,
  ChevronRight,
  ArrowUp,
  Search,
  Columns2,
  Square,
  Image as ImageIcon,
  Film,
  CheckCircle2,
  AlertCircle
} from 'lucide-react';

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

interface DiskBrowserPaneProps {
  title?: string;
  sources: any[];
  sourceId: string;
  onChangeSourceId: (id: string) => void;
  compareSourceId?: string;
  compareSourceName?: string;
  onOpenMedia: (mediaId: string) => void;
}

const DiskBrowserPane: React.FC<DiskBrowserPaneProps> = ({
  title,
  sources,
  sourceId,
  onChangeSourceId,
  compareSourceId,
  compareSourceName,
  onOpenMedia
}) => {
  const [currentPath, setCurrentPath] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sortBy, setSortBy] = useState<'name_asc' | 'name_desc' | 'size_desc' | 'size_asc' | 'date_desc' | 'date_asc'>('name_asc');
  const [diffFilter, setDiffFilter] = useState<'all' | 'only_here' | 'both'>('all');
  const [offset, setOffset] = useState(0);
  const limit = 250;

  const [data, setData] = useState<BrowseSourceResponse | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setOffset(0);
    }, 200);
    return () => clearTimeout(t);
  }, [searchInput]);

  useEffect(() => {
    setCurrentPath('');
    setOffset(0);
  }, [sourceId]);

  const loadFolder = useCallback(async () => {
    if (!sourceId) return;
    setLoading(true);
    try {
      const res = await ApiClient.browseSource(sourceId, {
        path: currentPath,
        compare_source_id: compareSourceId && compareSourceId !== sourceId ? compareSourceId : undefined,
        search: debouncedSearch || undefined,
        sort_by: sortBy,
        offset,
        limit
      });
      setData(res);
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [sourceId, currentPath, compareSourceId, debouncedSearch, sortBy, offset]);

  useEffect(() => {
    loadFolder();
  }, [loadFolder]);

  const selectedSourceObj = sources.find((s) => s.id === sourceId);
  const isComparing = Boolean(compareSourceId && compareSourceId !== sourceId);

  const visibleFiles: BrowseFileItem[] = (data?.files || []).filter((f) => {
    if (!isComparing || diffFilter === 'all') return true;
    if (diffFilter === 'only_here') return f.exists_on_other === false;
    if (diffFilter === 'both') return f.exists_on_other === true;
    return true;
  });

  const navigateTo = (path: string) => {
    setCurrentPath(path);
    setOffset(0);
  };

  const goUp = () => {
    if (!currentPath) return;
    const parts = currentPath.split('/');
    parts.pop();
    navigateTo(parts.join('/'));
  };

  return (
    <div style={{
      background: '#0f172a',
      border: '1px solid #1e293b',
      borderRadius: '12px',
      padding: '16px',
      display: 'flex',
      flexDirection: 'column',
      gap: '12px',
      minWidth: 0,
      overflow: 'hidden'
    }}>
      {/* Source selector row */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flex: '1 1 200px', minWidth: 0 }}>
          <HardDrive size={16} color={selectedSourceObj?.status === 'online' ? '#4ade80' : '#94a3b8'} />
          {title && <span style={{ fontSize: '12px', fontWeight: 700, color: '#94a3b8' }}>{title}</span>}
          <select
            value={sourceId}
            onChange={(e) => onChangeSourceId(e.target.value)}
            style={{
              flex: 1,
              minWidth: 0,
              background: '#020617',
              border: '1px solid #334155',
              borderRadius: '8px',
              padding: '6px 10px',
              color: '#f8fafc',
              fontSize: '13px',
              fontWeight: 600
            }}
          >
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.status === 'online' ? 'Online' : 'Offline'})
              </option>
            ))}
          </select>
        </div>

        {data && (
          <div style={{ fontSize: '11px', color: '#94a3b8', whiteSpace: 'nowrap' }}>
            <strong style={{ color: '#e2e8f0' }}>{data.total_subtree_files.toLocaleString()}</strong> file ·{' '}
            <strong style={{ color: '#38bdf8' }}>{formatBytes(data.total_subtree_bytes)}</strong>
          </div>
        )}
      </div>

      {/* Breadcrumbs & Up button */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: '6px',
        background: '#020617',
        border: '1px solid #1e293b',
        borderRadius: '8px',
        padding: '7px 10px',
        overflowX: 'auto'
      }}>
        <button
          type="button"
          onClick={goUp}
          disabled={!currentPath}
          title="Cartella superiore"
          style={{
            background: '#1e293b',
            border: 'none',
            color: currentPath ? '#e2e8f0' : '#475569',
            borderRadius: '5px',
            padding: '3px 6px',
            cursor: currentPath ? 'pointer' : 'not-allowed',
            display: 'inline-flex',
            alignItems: 'center',
            flexShrink: 0
          }}
        >
          <ArrowUp size={13} />
        </button>

        <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '12px', flexWrap: 'wrap' }}>
          {(data?.breadcrumbs || [{ name: 'Radice', path: '' }]).map((bc, idx, arr) => (
            <React.Fragment key={bc.path || 'root'}>
              <button
                type="button"
                onClick={() => navigateTo(bc.path)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: idx === arr.length - 1 ? '#38bdf8' : '#cbd5e1',
                  fontWeight: idx === arr.length - 1 ? 700 : 500,
                  cursor: 'pointer',
                  padding: '2px 4px',
                  fontSize: '12px'
                }}
              >
                {bc.name}
              </button>
              {idx < arr.length - 1 && <ChevronRight size={12} color="#475569" />}
            </React.Fragment>
          ))}
        </div>
      </div>

      {/* Search + Sort + Compare filter */}
      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
        <div style={{ position: 'relative', flex: '1 1 160px', minWidth: 0 }}>
          <Search size={13} color="#64748b" style={{ position: 'absolute', left: '9px', top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }} />
          <input
            type="text"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Filtra cartelle o file..."
            style={{
              width: '100%',
              background: '#020617',
              border: '1px solid #334155',
              borderRadius: '6px',
              padding: '5px 8px 5px 28px',
              color: '#f8fafc',
              fontSize: '12px'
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
            fontSize: '12px'
          }}
        >
          <option value="name_asc">Nome (A-Z)</option>
          <option value="name_desc">Nome (Z-A)</option>
          <option value="size_desc">Dimensione (maggiore)</option>
          <option value="size_asc">Dimensione (minore)</option>
          <option value="date_desc">Data (più recente)</option>
          <option value="date_asc">Data (meno recente)</option>
        </select>
      </div>

      {isComparing && (
        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap', alignItems: 'center', fontSize: '11px' }}>
          <span style={{ color: '#94a3b8' }}>Confronto con <strong>{compareSourceName}</strong>:</span>
          {[
            { id: 'all', label: 'Tutti i file' },
            { id: 'only_here', label: `Mancanti su ${compareSourceName}` },
            { id: 'both', label: 'Presenti su entrambi' }
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setDiffFilter(opt.id as any)}
              style={{
                background: diffFilter === opt.id ? '#0284c7' : '#1e293b',
                color: diffFilter === opt.id ? 'white' : '#cbd5e1',
                border: 'none',
                borderRadius: '6px',
                padding: '4px 9px',
                fontSize: '11px',
                fontWeight: 600,
                cursor: 'pointer'
              }}
            >
              {opt.label}
            </button>
          ))}
        </div>
      )}

      {/* Content */}
      {loading && !data ? (
        <div style={{ padding: '28px', textAlign: 'center', color: '#94a3b8', fontSize: '13px' }}>
          Caricamento cartella...
        </div>
      ) : !data || (data.folders.length === 0 && visibleFiles.length === 0) ? (
        <div style={{ padding: '32px', textAlign: 'center', color: '#64748b', fontSize: '13px' }}>
          Nessuna cartella o file in questo percorso.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', maxHeight: '620px', overflowY: 'auto', paddingRight: '4px' }}>
          {/* Folders */}
          {data.folders.length > 0 && (
            <div>
              <div style={{ fontSize: '11px', fontWeight: 700, color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: '6px' }}>
                Cartelle ({data.folders.length})
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(185px, 1fr))', gap: '8px' }}>
                {data.folders.map((folder: BrowseFolderItem) => (
                  <button
                    key={folder.path}
                    type="button"
                    onClick={() => navigateTo(folder.path)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '10px',
                      background: '#020617',
                      border: '1px solid #1e293b',
                      borderRadius: '8px',
                      padding: '9px 11px',
                      cursor: 'pointer',
                      textAlign: 'left',
                      minWidth: 0
                    }}
                  >
                    <Folder size={18} color="#38bdf8" style={{ flexShrink: 0 }} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ fontSize: '12px', fontWeight: 600, color: '#f8fafc', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={folder.name}>
                        {folder.name}
                      </div>
                      <div style={{ fontSize: '10px', color: '#94a3b8', marginTop: '2px' }}>
                        {folder.file_count.toLocaleString()} file · {formatBytes(folder.total_bytes)}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Files */}
          {visibleFiles.length > 0 && (
            <div>
              <div style={{ fontSize: '11px', fontWeight: 700, color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.04em', marginBottom: '6px' }}>
                File in questa cartella ({data.total_direct_files.toLocaleString()})
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                {visibleFiles.map((file) => (
                  <button
                    key={file.file_id}
                    type="button"
                    onClick={() => onOpenMedia(file.media_id)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: '10px',
                      background: 'rgba(2, 6, 23, 0.55)',
                      border: '1px solid #1e293b',
                      borderRadius: '8px',
                      padding: '6px 10px',
                      cursor: 'pointer',
                      textAlign: 'left',
                      width: '100%'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '9px', minWidth: 0, flex: 1 }}>
                      {file.has_thumbnail ? (
                        <img
                          src={ApiClient.getThumbnailUrl(file.media_id)}
                          alt={file.filename}
                          loading="lazy"
                          style={{ width: '30px', height: '30px', objectFit: 'cover', borderRadius: '5px', flexShrink: 0, background: '#0f172a' }}
                        />
                      ) : (
                        <span style={{ width: '30px', height: '30px', borderRadius: '5px', background: '#1e293b', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                          {file.media_type === 'video' ? <Film size={13} color="#38bdf8" /> : <ImageIcon size={13} color="#94a3b8" />}
                        </span>
                      )}
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: '12px', fontWeight: 600, color: '#f8fafc', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {file.filename}
                        </div>
                        <div style={{ fontSize: '10px', color: '#94a3b8' }}>
                          {formatBytes(file.size_bytes)}
                          {file.captured_at ? ` · ${new Date(file.captured_at).toLocaleDateString('it-IT')}` : ''}
                        </div>
                      </div>
                    </div>

                    {isComparing && file.exists_on_other !== null && file.exists_on_other !== undefined && (
                      <span style={{
                        fontSize: '10px',
                        fontWeight: 700,
                        padding: '2px 7px',
                        borderRadius: '999px',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '4px',
                        whiteSpace: 'nowrap',
                        flexShrink: 0,
                        background: file.exists_on_other ? 'rgba(34, 197, 94, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                        color: file.exists_on_other ? '#4ade80' : '#fbbf24'
                      }}>
                        {file.exists_on_other ? <CheckCircle2 size={11} /> : <AlertCircle size={11} />}
                        {file.exists_on_other ? 'Su entrambi' : 'Solo qui'}
                      </span>
                    )}
                  </button>
                ))}
              </div>

              {data.total_direct_files > limit && (
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '8px', fontSize: '11px', color: '#94a3b8' }}>
                  <span>Mostrati {offset + 1}–{Math.min(offset + limit, data.total_direct_files)} di {data.total_direct_files}</span>
                  <div style={{ display: 'flex', gap: '6px' }}>
                    <button
                      type="button"
                      disabled={offset === 0}
                      onClick={() => setOffset((o) => Math.max(0, o - limit))}
                      style={{ background: '#1e293b', border: '1px solid #334155', color: '#e2e8f0', borderRadius: '5px', padding: '3px 8px', cursor: offset === 0 ? 'not-allowed' : 'pointer' }}
                    >
                      Prec
                    </button>
                    <button
                      type="button"
                      disabled={offset + limit >= data.total_direct_files}
                      onClick={() => setOffset((o) => o + limit)}
                      style={{ background: '#1e293b', border: '1px solid #334155', color: '#e2e8f0', borderRadius: '5px', padding: '3px 8px', cursor: offset + limit >= data.total_direct_files ? 'not-allowed' : 'pointer' }}
                    >
                      Succ
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export const BrowseView: React.FC = () => {
  const [sources, setSources] = useState<any[]>([]);
  const [splitMode, setSplitMode] = useState(false);
  const [leftSourceId, setLeftSourceId] = useState('');
  const [rightSourceId, setRightSourceId] = useState('');
  const [selectedMediaId, setSelectedMediaId] = useState<string | null>(null);

  useEffect(() => {
    ApiClient.getSources()
      .then((list) => {
        setSources(list || []);
        if (list && list.length > 0) {
          setLeftSourceId(list[0].id);
          setRightSourceId(list[1]?.id || list[0].id);
        }
      })
      .catch(() => {});
  }, []);

  const leftName = sources.find((s) => s.id === leftSourceId)?.name || 'Disco A';
  const rightName = sources.find((s) => s.id === rightSourceId)?.name || 'Disco B';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: '20px', fontWeight: 700, color: '#f8fafc', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <FolderOpen size={22} color="#38bdf8" />
            Sfoglia Dischi & Confronto Cartelle
          </h2>
          <p style={{ margin: '4px 0 0 0', fontSize: '13px', color: '#94a3b8' }}>
            Esplora cartelle e file di qualsiasi disco indicizzato — anche quando è <strong>Offline</strong> — e confronta due dischi affiancati.
          </p>
        </div>

        <div style={{ display: 'flex', gap: '8px' }}>
          <button
            type="button"
            onClick={() => setSplitMode(false)}
            style={{
              background: !splitMode ? '#0284c7' : '#1e293b',
              color: !splitMode ? 'white' : '#cbd5e1',
              border: '1px solid #334155',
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
            <Square size={14} /> Vista Singola
          </button>
          <button
            type="button"
            onClick={() => setSplitMode(true)}
            style={{
              background: splitMode ? '#0284c7' : '#1e293b',
              color: splitMode ? 'white' : '#cbd5e1',
              border: '1px solid #334155',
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
            <Columns2 size={14} /> Confronto Split-View (2 Dischi)
          </button>
        </div>
      </div>

      {sources.length === 0 ? (
        <div style={{ padding: '48px', textAlign: 'center', color: '#94a3b8', background: '#0f172a', borderRadius: '12px', border: '1px solid #1e293b' }}>
          Nessuna fonte indicizzata trovata. Aggiungi e scansiona un disco in <strong>Fonti & Dischi</strong>.
        </div>
      ) : (
        <div style={{
          display: 'grid',
          gridTemplateColumns: splitMode ? 'minmax(0, 1fr) minmax(0, 1fr)' : 'minmax(0, 1fr)',
          gap: '16px',
          alignItems: 'start'
        }}>
          <DiskBrowserPane
            title={splitMode ? 'Disco A' : undefined}
            sources={sources}
            sourceId={leftSourceId}
            onChangeSourceId={setLeftSourceId}
            compareSourceId={splitMode ? rightSourceId : undefined}
            compareSourceName={splitMode ? rightName : undefined}
            onOpenMedia={setSelectedMediaId}
          />
          {splitMode && (
            <DiskBrowserPane
              title="Disco B"
              sources={sources}
              sourceId={rightSourceId}
              onChangeSourceId={setRightSourceId}
              compareSourceId={leftSourceId}
              compareSourceName={leftName}
              onOpenMedia={setSelectedMediaId}
            />
          )}
        </div>
      )}

      {selectedMediaId && (
        <MediaDetailModal
          mediaId={selectedMediaId}
          onClose={() => setSelectedMediaId(null)}
        />
      )}
    </div>
  );
};
