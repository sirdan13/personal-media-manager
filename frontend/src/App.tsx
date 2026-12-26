import React, { useState, useEffect, useRef, Suspense, lazy } from 'react';
import { ApiClient } from './services/api';
import { useToast } from './context/ToastContext';
import { Sidebar } from './components/Sidebar';
import { Topbar } from './components/Topbar';
import { AuthModal } from './features/auth/AuthModal';
import { TutorialModal } from './components/TutorialModal';
import { Grid, Heart, MapPin, Menu } from 'lucide-react';

const DashboardView = lazy(() => import('./features/dashboard/DashboardView').then(m => ({ default: m.DashboardView })));
const LibraryView = lazy(() => import('./features/library/LibraryView').then(m => ({ default: m.LibraryView })));
const DuplicatesView = lazy(() => import('./features/duplicates/DuplicatesView').then(m => ({ default: m.DuplicatesView })));
const SourcesView = lazy(() => import('./features/sources/SourcesView').then(m => ({ default: m.SourcesView })));
const ScansView = lazy(() => import('./features/scans/ScansView').then(m => ({ default: m.ScansView })));
const SettingsView = lazy(() => import('./features/settings/SettingsView').then(m => ({ default: m.SettingsView })));
const MapView = lazy(() => import('./features/map/MapView').then(m => ({ default: m.MapView })));
const AlbumsView = lazy(() => import('./features/albums/AlbumsView').then(m => ({ default: m.AlbumsView })));
const TrashView = lazy(() => import('./features/trash/TrashView').then(m => ({ default: m.TrashView })));
const BackupPlansView = lazy(() => import('./features/backup/BackupPlansView').then(m => ({ default: m.BackupPlansView })));
const BrowseView = lazy(() => import('./features/browse/BrowseView').then(m => ({ default: m.BrowseView })));
const TutorialView = lazy(() => import('./features/tutorial/TutorialView').then(m => ({ default: m.TutorialView })));

const VALID_TABS = new Set([
  'dashboard', 'library', 'photos', 'videos', 'favorites', 'albums',
  'map', 'duplicates', 'trash', 'backup_plans', 'browse', 'sources',
  'scans', 'settings', 'tutorial'
]);

const readTabFromHash = (): string => {
  const raw = window.location.hash.replace(/^#\/?/, '').split('?')[0].replace(/-/g, '_');
  return VALID_TABS.has(raw) ? raw : 'dashboard';
};

export const App: React.FC = () => {
  const { toast } = useToast();
  const lastProactiveEventIdRef = useRef<string | undefined>(undefined);
  const [currentUser, setCurrentUser] = useState<any | null>(null);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [isTutorialOpen, setIsTutorialOpen] = useState(false);
  const [currentTab, setCurrentTabState] = useState<string>(() => readTabFromHash());
  const [sourceToScan, setSourceToScan] = useState<any | null>(null);
  const [selectedAlbumId, setSelectedAlbumId] = useState<string | null>(null);
  const [selectedTagId, setSelectedTagId] = useState<string | null>(null);
  const [geoFilter, setGeoFilter] = useState<{ latMin: number; latMax: number; lonMin: number; lonMax: number; label?: string } | null>(null);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  const [initializing, setInitializing] = useState(true);

  const setCurrentTab = (tab: string) => {
    const next = VALID_TABS.has(tab) ? tab : 'dashboard';
    setCurrentTabState(next);
    const nextHash = `#/${next.replace(/_/g, '-')}`;
    if (window.location.hash !== nextHash) {
      window.location.hash = nextHash;
    }
  };

  // Sync browser Back/Forward with currentTab
  useEffect(() => {
    const handleHashChange = () => setCurrentTabState(readTabFromHash());
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  // Global 401 handler -> prompt re-authentication cleanly
  useEffect(() => {
    ApiClient.setOnUnauthorized(() => {
      setCurrentUser(null);
      setIsAuthModalOpen(true);
    });
    return () => ApiClient.setOnUnauthorized(null);
  }, []);

  // Check login on load via HttpOnly session cookie (purges any legacy localStorage token)
  useEffect(() => {
    ApiClient.setToken(null);
    ApiClient.getMe()
      .then((user) => {
        setCurrentUser(user);
      })
      .catch(() => {
        setIsAuthModalOpen(true);
      })
      .finally(() => setInitializing(false));
  }, []);

  // Poll proactive background monitor events (USB drive mount/unmount & local folder integrity)
  useEffect(() => {
    if (!currentUser) return;
    let cancelled = false;

    // Seed initial cursor without replaying historical events
    ApiClient.getSourceEvents()
      .then((res) => {
        if (!cancelled && res.events.length > 0) {
          lastProactiveEventIdRef.current = res.events[res.events.length - 1].id;
        }
      })
      .catch(() => {});

    const interval = setInterval(async () => {
      if (document.hidden) return;
      try {
        const res = await ApiClient.getSourceEvents(lastProactiveEventIdRef.current);
        if (cancelled || !res.events || res.events.length === 0) return;
        lastProactiveEventIdRef.current = res.events[res.events.length - 1].id;
        for (const ev of res.events) {
          if (ev.event_type === 'disk_connected') {
            toast.success(ev.message);
          } else if (ev.event_type === 'disk_disconnected') {
            toast.error(ev.message);
          } else {
            toast.info(ev.message);
          }
        }
      } catch {
        // Ignore transient network errors during polling
      }
    }, 30000);

    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [currentUser]);

  const handleLogout = () => {
    void ApiClient.logout();
    setCurrentUser(null);
    setIsAuthModalOpen(true);
  };

  const handleAuthSuccess = (user: any) => {
    setCurrentUser(user);
    setIsAuthModalOpen(false);
  };

  const handleStartScanForSource = (source: any) => {
    setSourceToScan(source);
    setCurrentTab('scans');
  };

  const handleNavigateToLocation = (lat: number, lon: number, radiusKm = 3) => {
    // 1 deg lat ~= 111km, 1 deg lon ~= 111 * cos(lat)
    const latDelta = radiusKm / 111.0;
    const lonDelta = radiusKm / (111.0 * Math.cos((lat * Math.PI) / 180.0));
    setGeoFilter({
      latMin: lat - latDelta,
      latMax: lat + latDelta,
      lonMin: lon - lonDelta,
      lonMax: lon + lonDelta,
      label: `${lat.toFixed(4)}, ${lon.toFixed(4)} (raggio ~${radiusKm}km)`
    });
    setCurrentTab('library');
  };

  if (initializing) {
    return (
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        height: '100vh',
        background: '#0f172a',
        color: '#94a3b8',
        fontSize: '14px'
      }}>
        Inizializzazione Personal Media Manager...
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', minHeight: '100vh', background: '#0b1120' }}>
      {/* Sidebar Navigation */}
      <Sidebar
        currentTab={currentTab}
        onTabChange={(tab) => {
          setCurrentTab(tab);
          setIsMobileSidebarOpen(false);
        }}
        currentUser={currentUser}
        onLogout={handleLogout}
        isOpenMobile={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
      />

      {/* Main Content Area */}
      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0 }}>
        <Topbar
          currentTab={currentTab}
          onOpenScanner={() => setCurrentTab('scans')}
          onOpenTutorial={() => setIsTutorialOpen(true)}
          onToggleMobileSidebar={() => setIsMobileSidebarOpen(!isMobileSidebarOpen)}
        />

        <main className="main-content-layout" style={{ flex: 1, padding: '32px', overflowY: 'auto', display: 'flex', flexDirection: 'column' }}>
          <Suspense fallback={
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '240px', color: '#94a3b8', fontSize: '14px' }}>
              Caricamento sezione...
            </div>
          }>
          {currentTab === 'dashboard' && (
            <DashboardView
              key={currentUser?.id || 'anon'}
              onNavigate={setCurrentTab}
              onOpenScanner={() => setCurrentTab('scans')}
              onOpenTutorial={() => setIsTutorialOpen(true)}
            />
          )}

          {(currentTab === 'library' || currentTab === 'photos' || currentTab === 'videos') && (
            <LibraryView
              key={currentTab}
              initialType={currentTab === 'videos' ? 'video' : currentTab === 'photos' ? 'image' : 'all'}
              initialGeoFilter={geoFilter}
              initialAlbumId={selectedAlbumId}
              initialTagId={selectedTagId}
              onClearGeoFilter={() => setGeoFilter(null)}
              onClearAlbumFilter={() => setSelectedAlbumId(null)}
              onClearTagFilter={() => setSelectedTagId(null)}
            />
          )}

          {currentTab === 'favorites' && (
            <LibraryView
              initialType="all"
              initialFavorite={true}
              initialGeoFilter={geoFilter}
              initialAlbumId={selectedAlbumId}
              initialTagId={selectedTagId}
              onClearGeoFilter={() => setGeoFilter(null)}
              onClearAlbumFilter={() => setSelectedAlbumId(null)}
              onClearTagFilter={() => setSelectedTagId(null)}
            />
          )}

          {currentTab === 'albums' && (
            <AlbumsView
              onSelectAlbum={(albumId) => {
                setSelectedAlbumId(albumId);
                setSelectedTagId(null);
                setCurrentTab('library');
              }}
              onSelectTag={(tagId) => {
                setSelectedTagId(tagId);
                setSelectedAlbumId(null);
                setCurrentTab('library');
              }}
            />
          )}

          {currentTab === 'map' && (
            <MapView onNavigateToLocation={handleNavigateToLocation} />
          )}

          {currentTab === 'duplicates' && (
            <DuplicatesView />
          )}

          {currentTab === 'trash' && (
            <TrashView />
          )}

          {currentTab === 'backup_plans' && (
            <BackupPlansView />
          )}

          {currentTab === 'browse' && (
            <BrowseView />
          )}

          {currentTab === 'tutorial' && (
            <TutorialView onNavigate={setCurrentTab} />
          )}

          {currentTab === 'sources' && (
            <SourcesView
              onStartScanForSource={handleStartScanForSource}
            />
          )}

          {currentTab === 'scans' && (
            <ScansView
              selectedSourceForScan={sourceToScan}
              onScanCompleted={() => setSourceToScan(null)}
            />
          )}

          {currentTab === 'settings' && (
            <SettingsView currentUser={currentUser} />
          )}
          </Suspense>
        </main>
      </div>

      {/* Mobile Bottom Navigation Bar (iOS / Android Native Style) */}
      <nav className="mobile-bottom-nav" style={{
        position: 'fixed',
        bottom: 0,
        left: 0,
        right: 0,
        height: '60px',
        background: '#0f172a',
        borderTop: '1px solid #1e293b',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-around',
        zIndex: 140,
        paddingBottom: 'env(safe-area-inset-bottom)'
      }}>
        <button
          type="button"
          onClick={() => setCurrentTab('library')}
          style={{
            background: 'transparent',
            border: 'none',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '3px',
            color: currentTab === 'library' || currentTab === 'photos' || currentTab === 'videos' ? '#38bdf8' : '#94a3b8',
            fontSize: '12px',
            fontWeight: 600,
            minWidth: '56px',
            minHeight: '44px',
            justifyContent: 'center'
          }}
        >
          <Grid size={18} />
          Libreria
        </button>

        <button
          type="button"
          onClick={() => setCurrentTab('favorites')}
          style={{
            background: 'transparent',
            border: 'none',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '3px',
            color: currentTab === 'favorites' ? '#f43f5e' : '#94a3b8',
            fontSize: '12px',
            fontWeight: 600,
            minWidth: '56px',
            minHeight: '44px',
            justifyContent: 'center'
          }}
        >
          <Heart size={18} fill={currentTab === 'favorites' ? '#f43f5e' : 'none'} />
          Preferiti
        </button>

        <button
          type="button"
          onClick={() => setCurrentTab('map')}
          style={{
            background: 'transparent',
            border: 'none',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '3px',
            color: currentTab === 'map' ? '#22c55e' : '#94a3b8',
            fontSize: '12px',
            fontWeight: 600,
            minWidth: '56px',
            minHeight: '44px',
            justifyContent: 'center'
          }}
        >
          <MapPin size={18} />
          Mappa
        </button>

        <button
          type="button"
          aria-label="Apri menu sezioni"
          onClick={() => setIsMobileSidebarOpen((v) => !v)}
          style={{
            background: 'transparent',
            border: 'none',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '3px',
            color: isMobileSidebarOpen ? '#38bdf8' : '#94a3b8',
            fontSize: '12px',
            fontWeight: 600,
            minWidth: '56px',
            minHeight: '44px',
            justifyContent: 'center'
          }}
        >
          <Menu size={18} />
          Menu
        </button>
      </nav>

      {/* Tutorial Guide Modal */}
      <TutorialModal
        isOpen={isTutorialOpen}
        onClose={() => setIsTutorialOpen(false)}
      />

      {/* Auth Modal */}
      <AuthModal
        isOpen={isAuthModalOpen}
        onSuccess={handleAuthSuccess}
      />
    </div>
  );
};
