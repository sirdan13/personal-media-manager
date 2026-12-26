import React, { useEffect, useState, useCallback, useRef } from 'react';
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
  AlertCircle,
  LayoutList,
  Columns3,
  ExternalLink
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

interface ColumnState {
  path: string;
  label: string;
  data: BrowseSourceResponse | null;
  loading: boolean;
  selectedChildPath: string | null;
}

interface DiskBrowserPaneProps {
  title?: string;
  sources: any[];
  sourceId: string;
  onChangeSourceId: (id: string) => void;
  compareSourceId?: string;
  compareSourceName?: string;
  viewStyle: 'columns' | 'grid';
  onOpenMedia: (mediaId: string) => void;
}

const DiskBrowserPane: React.FC<DiskBrowserPaneProps> = ({
  title,
  sources,
  sourceId,
  onChangeSourceId,
  compareSourceId,
  compareSourceName,
  viewStyle,
  onOpenMedia
}) => {
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sortBy, setSortBy] = useState<'name_asc' | 'name_desc' | 'size_desc' | 'size_asc' | 'date_desc' | 'date_asc'>('name_asc');
  const [diffFilter, setDiffFilter] = useState<'all' | 'only_here' | 'both'>('all');

  // Miller Columns state
  const [columns, setColumns] = useState<ColumnState[]>([
    { path: '', label: 'Radice', data: null, loading: false, selectedChildPath: null }
  ]);
  const [selectedFile, setSelectedFile] = useState<BrowseFileItem | null>(null);
  const columnsContainerRef = useRef<HTMLDivElement | null>(null);

  // Classic grid/list state
  const [gridPath, setGridPath] = useState('');
  const [gridData, setGridData] = useState<BrowseSourceResponse | null>(null);
  const [gridLoading, setGridLoading] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
    }, 200);
    return () => clearTimeout(t);
  }, [searchInput]);

  const fetchPath = useCallback(
    async (path: string) => {
      return ApiClient.browseSource(sourceId, {
        path,
        compare_source_id: compareSourceId && compareSourceId !== sourceId ? compareSourceId : undefined,
        search: debouncedSearch || undefined,
        sort_by: sortBy,
        offset: 0,
        limit: 400
      });
    },
    [sourceId, compareSourceId, debouncedSearch, sortBy]
  );

  // Reset & load root whenever sourceId, compareSourceId, sortBy, or debouncedSearch changes
  const reloadRootColumns = useCallback(async () => {
    if (!sourceId) return;
    setSelectedFile(null);
    setColumns([{ path: '', label: 'Radice', data: null, loading: true, selectedChildPath: null }]);
    try {
      const res = await fetchPath('');
      setColumns([{ path: '', label: 'Radice', data: res, loading: false, selectedChildPath: null }]);
    } catch {
      setColumns([{ path: '', label: 'Radice', data: null, loading: false, selectedChildPath: null }]);
    }
  }, [sourceId, fetchPath]);

  useEffect(() => {
    if (viewStyle === 'columns') {
      reloadRootColumns();
    }
  }, [viewStyle, reloadRootColumns]);

  // Grid mode loader
  const loadGridFolder = useCallback(async () => {
    if (!sourceId || viewStyle !== 'grid') return;
    setGridLoading(true);
    try {
      const res = await fetchPath(gridPath);
      setGridData(res);
    } catch {
      setGridData(null);
    } finally {
      setGridLoading(false);
    }
  }, [sourceId, viewStyle, gridPath, fetchPath]);

  useEffect(() => {
    setGridPath('');
  }, [sourceId]);

  useEffect(() => {
    loadGridFolder();
  }, [loadGridFolder]);

  // Scroll Finder columns to the rightmost column when a new column or preview opens
  useEffect(() => {
    if (columnsContainerRef.current) {
      columnsContainerRef.current.scrollTo({
        left: columnsContainerRef.current.scrollWidth,
        behavior: 'smooth'
      });
    }
  }, [columns.length, selectedFile?.file_id]);

  const handleSelectFolderInColumn = async (colIdx: number, folder: BrowseFolderItem) => {
    setSelectedFile(null);
    setColumns((prev) => {
      const base = prev.slice(0, colIdx + 1).map((c, idx) =>
        idx === colIdx ? { ...c, selectedChildPath: folder.path } : c
      );
      return [
        ...base,
        { path: folder.path, label: folder.name, data: null, loading: true, selectedChildPath: null }
      ];
    });

    try {
      const res = await fetchPath(folder.path);
      setColumns((prev) =>
        prev.map((c, idx) =>
          idx === colIdx + 1 && c.path === folder.path ? { ...c, data: res, loading: false } : c
        )
      );
    } catch {
      setColumns((prev) =>
        prev.map((c, idx) =>
          idx === colIdx + 1 && c.path === folder.path ? { ...c, loading: false } : c
        )
      );
    }
  };

  const handleClickBreadcrumbColumn = async (bcIdx: number) => {
    setSelectedFile(null);
    if (viewStyle === 'grid') {
      const targetPath = gridData?.breadcrumbs[bcIdx]?.path ?? '';
      if (targetPath === gridPath) {
        setSearchInput('');
        loadGridFolder();
      } else {
        setGridPath(targetPath);
      }
      return;
    }

    if (bcIdx === 0) {
      if (searchInput) setSearchInput('');
      await reloadRootColumns();
      return;
    }

    const targetCol = columns[bcIdx];
    if (!targetCol) return;
    setColumns((prev) =>
      prev.slice(0, bcIdx + 1).map((c, idx) =>
        idx === bcIdx ? { ...c, selectedChildPath: null } : c
      )
    );
  };

  const selectedSourceObj = sources.find((s) => s.id === sourceId);
  const isComparing = Boolean(compareSourceId && compareSourceId !== sourceId);

  const filterFiles = (files: BrowseFileItem[]) =>
    files.filter((f) => {
      if (!isComparing || diffFilter === 'all') return true;
      if (diffFilter === 'only_here') return f.exists_on_other === false;
      if (diffFilter === 'both') return f.exists_on_other === true;
      return true;
    });

  const activeBreadcrumbs =
    viewStyle === 'columns'
      ? columns.map((c) => ({ name: c.label, path: c.path }))
      : gridData?.breadcrumbs || [{ name: 'Radice', path: '' }];

  const rootStats = viewStyle === 'columns' ? columns[0]?.data : gridData;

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

        {rootStats && (
          <div style={{ fontSize: '11px', color: '#94a3b8', whiteSpace: 'nowrap' }}>
            <strong style={{ color: '#e2e8f0' }}>{rootStats.total_subtree_files.toLocaleString()}</strong> file ·{' '}
            <strong style={{ color: '#38bdf8' }}>{formatBytes(rootStats.total_subtree_bytes)}</strong>
          </div>
        )}
      </div>

      {/* Breadcrumbs */}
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
          onClick={() => {
            if (viewStyle === 'columns') {
              if (columns.length > 1) {
                handleClickBreadcrumbColumn(columns.length - 2);
              } else {
                handleClickBreadcrumbColumn(0);
              }
            } else if (gridPath) {
              const parts = gridPath.split('/');
              parts.pop();
              setGridPath(parts.join('/'));
            }
          }}
          disabled={viewStyle === 'columns' ? columns.length <= 1 : !gridPath}
          title="Cartella superiore"
          style={{
            background: '#1e293b',
            border: 'none',
            color: (viewStyle === 'columns' ? columns.length > 1 : Boolean(gridPath)) ? '#e2e8f0' : '#475569',
            borderRadius: '5px',
            padding: '3px 6px',
            cursor: (viewStyle === 'columns' ? columns.length > 1 : Boolean(gridPath)) ? 'pointer' : 'not-allowed',
            display: 'inline-flex',
            alignItems: 'center',
            flexShrink: 0
          }}
        >
          <ArrowUp size={13} />
        </button>

        <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '12px', flexWrap: 'wrap' }}>
          {activeBreadcrumbs.map((bc, idx, arr) => (
            <React.Fragment key={`${bc.path || 'root'}-${idx}`}>
              <button
                type="button"
                onClick={() => handleClickBreadcrumbColumn(idx)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: idx === arr.length - 1 ? '#38bdf8' : '#cbd5e1',
                  fontWeight: idx === arr.length - 1 ? 700 : 500,
                  cursor: 'pointer',
                  padding: '2px 5px',
                  borderRadius: '4px',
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
          onChange={(e) => setSortBy(e.target.value as any)}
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

      {/* VIEW MODE 1: FINDER MILLER COLUMNS */}
      {viewStyle === 'columns' ? (
        <div
          ref={columnsContainerRef}
          style={{
            display: 'flex',
            overflowX: 'auto',
            background: '#020617',
            border: '1px solid #1e293b',
            borderRadius: '10px',
            height: '520px',
            alignItems: 'stretch'
          }}
        >
          {columns.map((col, colIdx) => {
            const folders = col.data?.folders || [];
            const files = filterFiles(col.data?.files || []);
            return (
              <div
                key={`${col.path || 'root'}-${colIdx}`}
                style={{
                  width: '245px',
                  minWidth: '245px',
                  borderRight: '1px solid #1e293b',
                  display: 'flex',
                  flexDirection: 'column',
                  overflowY: 'auto',
                  padding: '6px'
                }}
              >
                <div style={{
                  fontSize: '10px',
                  fontWeight: 700,
                  color: '#64748b',
                  textTransform: 'uppercase',
                  padding: '4px 6px 6px 6px',
                  borderBottom: '1px solid rgba(30, 41, 59, 0.7)',
                  marginBottom: '4px',
                  display: 'flex',
                  justifyContent: 'space-between'
                }}>
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{col.label}</span>
                  {col.data && <span>{folders.length + files.length}</span>}
                </div>

                {col.loading ? (
                  <div style={{ padding: '20px', textAlign: 'center', color: '#64748b', fontSize: '12px' }}>
                    Caricamento...
                  </div>
                ) : folders.length === 0 && files.length === 0 ? (
                  <div style={{ padding: '20px', textAlign: 'center', color: '#475569', fontSize: '12px' }}>
                    Vuoto
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                    {folders.map((folder) => {
                      const isActive = col.selectedChildPath === folder.path;
                      return (
                        <button
                          key={folder.path}
                          type="button"
                          onClick={() => handleSelectFolderInColumn(colIdx, folder)}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: '6px',
                            width: '100%',
                            padding: '6px 8px',
                            borderRadius: '6px',
                            border: 'none',
                            background: isActive ? '#0284c7' : 'transparent',
                            color: isActive ? 'white' : '#e2e8f0',
                            cursor: 'pointer',
                            textAlign: 'left',
                            fontSize: '12px'
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: '7px', minWidth: 0, flex: 1 }}>
                            <Folder size={14} color={isActive ? 'white' : '#38bdf8'} style={{ flexShrink: 0 }} />
                            <div style={{ minWidth: 0, flex: 1 }}>
                              <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 600 }} title={folder.name}>
                                {folder.name}
                              </div>
                              <div style={{ fontSize: '10px', color: isActive ? '#bae6fd' : '#64748b' }}>
                                {folder.file_count.toLocaleString()} · {formatBytes(folder.total_bytes)}
                              </div>
                            </div>
                          </div>
                          <ChevronRight size={13} color={isActive ? 'white' : '#475569'} style={{ flexShrink: 0 }} />
                        </button>
                      );
                    })}

                    {files.map((file) => {
                      const isSelectedFile = selectedFile?.file_id === file.file_id;
                      return (
                        <button
                          key={file.file_id}
                          type="button"
                          onClick={() => setSelectedFile(file)}
                          onDoubleClick={() => onOpenMedia(file.media_id)}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: '6px',
                            width: '100%',
                            padding: '5px 8px',
                            borderRadius: '6px',
                            border: 'none',
                            background: isSelectedFile ? '#334155' : 'transparent',
                            color: '#f8fafc',
                            cursor: 'pointer',
                            textAlign: 'left',
                            fontSize: '12px'
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: '7px', minWidth: 0, flex: 1 }}>
                            {file.has_thumbnail ? (
                              <img
                                src={ApiClient.getThumbnailUrl(file.media_id)}
                                alt={file.filename}
                                loading="lazy"
                                decoding="async"
                                style={{ width: '22px', height: '22px', objectFit: 'cover', borderRadius: '4px', flexShrink: 0 }}
                              />
                            ) : file.media_type === 'video' ? (
                              <Film size={14} color="#38bdf8" style={{ flexShrink: 0 }} />
                            ) : (
                              <ImageIcon size={14} color="#94a3b8" style={{ flexShrink: 0 }} />
                            )}
                            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={file.filename}>
                              {file.filename}
                            </span>
                          </div>
                          {isComparing && file.exists_on_other !== null && file.exists_on_other !== undefined && (
                            <span
                              title={file.exists_on_other ? 'Presente su entrambi' : 'Solo in questo disco'}
                              style={{
                                width: '8px',
                                height: '8px',
                                borderRadius: '50%',
                                flexShrink: 0,
                                background: file.exists_on_other ? '#4ade80' : '#fbbf24'
                              }}
                            />
                          )}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}

          {/* Finder Quick Preview Column when a file is selected */}
          {selectedFile && (
            <div style={{
              width: '250px',
              minWidth: '250px',
              padding: '14px',
              display: 'flex',
              flexDirection: 'column',
              gap: '10px',
              background: '#0b1220',
              overflowY: 'auto'
            }}>
              {selectedFile.has_thumbnail ? (
                <img
                  src={ApiClient.getThumbnailUrl(selectedFile.media_id)}
                  alt={selectedFile.filename}
                  loading="lazy"
                  decoding="async"
                  style={{ width: '100%', height: '160px', objectFit: 'contain', borderRadius: '8px', background: '#020617' }}
                />
              ) : (
                <div style={{ width: '100%', height: '120px', borderRadius: '8px', background: '#0f172a', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  {selectedFile.media_type === 'video' ? <Film size={32} color="#38bdf8" /> : <ImageIcon size={32} color="#64748b" />}
                </div>
              )}

              <div style={{ fontSize: '13px', fontWeight: 700, color: '#f8fafc', wordBreak: 'break-word' }}>
                {selectedFile.filename}
              </div>

              <div style={{ fontSize: '11px', color: '#94a3b8', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                <div>Dimensione: <strong style={{ color: '#e2e8f0' }}>{formatBytes(selectedFile.size_bytes)}</strong></div>
                {selectedFile.captured_at && (
                  <div>Data: <strong style={{ color: '#e2e8f0' }}>{new Date(selectedFile.captured_at).toLocaleString('it-IT')}</strong></div>
                )}
                <div style={{ wordBreak: 'break-all' }}>Percorso: <code style={{ color: '#38bdf8' }}>{selectedFile.relative_path}</code></div>
              </div>

              {isComparing && selectedFile.exists_on_other !== null && selectedFile.exists_on_other !== undefined && (
                <div style={{
                  fontSize: '11px',
                  fontWeight: 700,
                  padding: '5px 8px',
                  borderRadius: '6px',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  background: selectedFile.exists_on_other ? 'rgba(34, 197, 94, 0.15)' : 'rgba(245, 158, 11, 0.15)',
                  color: selectedFile.exists_on_other ? '#4ade80' : '#fbbf24'
                }}>
                  {selectedFile.exists_on_other ? <CheckCircle2 size={13} /> : <AlertCircle size={13} />}
                  {selectedFile.exists_on_other ? `Presente anche su ${compareSourceName}` : `Mancante su ${compareSourceName}`}
                </div>
              )}

              <button
                type="button"
                onClick={() => onOpenMedia(selectedFile.media_id)}
                style={{
                  marginTop: 'auto',
                  background: '#0284c7',
                  color: 'white',
                  border: 'none',
                  borderRadius: '8px',
                  padding: '8px 12px',
                  fontSize: '12px',
                  fontWeight: 600,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '6px',
                  cursor: 'pointer'
                }}
              >
                <ExternalLink size={13} /> Apri Dettagli / Media
              </button>
            </div>
          )}
        </div>
      ) : (
        /* VIEW MODE 2: CLASSIC GRID / LIST */
        gridLoading && !gridData ? (
          <div style={{ padding: '28px', textAlign: 'center', color: '#94a3b8', fontSize: '13px' }}>
            Caricamento cartella...
          </div>
        ) : !gridData || (gridData.folders.length === 0 && filterFiles(gridData.files).length === 0) ? (
          <div style={{ padding: '32px', textAlign: 'center', color: '#64748b', fontSize: '13px' }}>
            Nessuna cartella o file in questo percorso.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', maxHeight: '520px', overflowY: 'auto', paddingRight: '4px' }}>
            {gridData.folders.length > 0 && (
              <div>
                <div style={{ fontSize: '11px', fontWeight: 700, color: '#94a3b8', textTransform: 'uppercase', marginBottom: '6px' }}>
                  Cartelle ({gridData.folders.length})
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(185px, 1fr))', gap: '8px' }}>
                  {gridData.folders.map((folder: BrowseFolderItem) => (
                    <button
                      key={folder.path}
                      type="button"
                      onClick={() => setGridPath(folder.path)}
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
                        <div style={{ fontSize: '12px', fontWeight: 600, color: '#f8fafc', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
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

            {filterFiles(gridData.files).length > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                {filterFiles(gridData.files).map((file) => (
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
                          decoding="async"
                          style={{ width: '30px', height: '30px', objectFit: 'cover', borderRadius: '5px', flexShrink: 0 }}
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
                  </button>
                ))}
              </div>
            )}
          </div>
        )
      )}
    </div>
  );
};

export const BrowseView: React.FC = () => {
  const [sources, setSources] = useState<any[]>([]);
  const [splitMode, setSplitMode] = useState(false);
  const [viewStyle, setViewStyle] = useState<'columns' | 'grid'>('columns');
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
            Naviga a colonne stile Finder (o a griglia) tra le cartelle di qualsiasi disco, anche <strong>Offline</strong>, e confronta due dischi in Split-View.
          </p>
        </div>

        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', background: '#0f172a', border: '1px solid #334155', borderRadius: '8px', padding: '2px' }}>
            <button
              type="button"
              onClick={() => setViewStyle('columns')}
              style={{
                background: viewStyle === 'columns' ? '#0284c7' : 'transparent',
                color: viewStyle === 'columns' ? 'white' : '#cbd5e1',
                border: 'none',
                borderRadius: '6px',
                padding: '6px 11px',
                fontSize: '12px',
                fontWeight: 600,
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                cursor: 'pointer'
              }}
            >
              <Columns3 size={14} /> Colonne (Finder)
            </button>
            <button
              type="button"
              onClick={() => setViewStyle('grid')}
              style={{
                background: viewStyle === 'grid' ? '#0284c7' : 'transparent',
                color: viewStyle === 'grid' ? 'white' : '#cbd5e1',
                border: 'none',
                borderRadius: '6px',
                padding: '6px 11px',
                fontSize: '12px',
                fontWeight: 600,
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
                cursor: 'pointer'
              }}
            >
              <LayoutList size={14} /> Griglia
            </button>
          </div>

          <button
            type="button"
            onClick={() => setSplitMode(false)}
            style={{
              background: !splitMode ? '#0284c7' : '#1e293b',
              color: !splitMode ? 'white' : '#cbd5e1',
              border: '1px solid #334155',
              borderRadius: '8px',
              padding: '8px 13px',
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
              padding: '8px 13px',
              fontSize: '12px',
              fontWeight: 600,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              cursor: 'pointer'
            }}
          >
            <Columns2 size={14} /> Confronto Split-View
          </button>
        </div>
      </div>

      {sources.length === 0 ? (
        <div style={{ padding: '48px', textAlign: 'center', color: '#94a3b8', background: '#0f172a', borderRadius: '12px', border: '1px solid #1e293b' }}>
          Nessuna fonte indicizzata trovata. Aggiungi e scansiona un disco in <strong>Fonti & Dischi</strong>.
        </div>
      ) : (
        <div className="browse-split-grid" style={{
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
            viewStyle={viewStyle}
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
              viewStyle={viewStyle}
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
