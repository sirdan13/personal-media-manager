import React from 'react';
import {
  LayoutDashboard,
  Grid,
  Copy,
  HardDrive,
  Clock,
  Settings,
  LogOut,
  MapPin,
  Heart,
  Folder,
  FolderOpen,
  Trash2,
  ShieldCheck,
  HelpCircle
} from 'lucide-react';

interface SidebarProps {
  currentTab: string;
  onTabChange: (tab: string) => void;
  currentUser: any;
  onLogout: () => void;
  isOpenMobile?: boolean;
  onCloseMobile?: () => void;
}

interface MenuItem {
  id: string;
  label: string;
  icon: any;
  accent?: string;
}

const MENU_GROUPS: Array<{ title: string; items: MenuItem[] }> = [
  {
    title: 'Esplora',
    items: [
      { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
      { id: 'library', label: 'Libreria', icon: Grid },
      { id: 'browse', label: 'Sfoglia Dischi', icon: FolderOpen, accent: '#38bdf8' },
      { id: 'favorites', label: 'Preferiti', icon: Heart, accent: '#fb7185' },
      { id: 'albums', label: 'Album & Tag', icon: Folder },
      { id: 'map', label: 'Mappa GPS', icon: MapPin, accent: '#4ade80' },
    ],
  },
  {
    title: 'Proteggi',
    items: [
      { id: 'duplicates', label: 'Duplicati', icon: Copy },
      { id: 'backup_plans', label: 'Piani di Backup', icon: ShieldCheck, accent: '#34d399' },
      { id: 'trash', label: 'Cestino', icon: Trash2, accent: '#f87171' },
    ],
  },
  {
    title: 'Archivio',
    items: [
      { id: 'sources', label: 'Fonti & Dischi', icon: HardDrive },
      { id: 'scans', label: 'Scansioni', icon: Clock },
    ],
  },
  {
    title: 'Sistema',
    items: [
      { id: 'settings', label: 'Impostazioni', icon: Settings },
      { id: 'tutorial', label: 'Guida & AI', icon: HelpCircle, accent: '#c084fc' },
    ],
  },
];

export const Sidebar: React.FC<SidebarProps> = ({
  currentTab,
  onTabChange,
  currentUser,
  onLogout,
  isOpenMobile = false,
  onCloseMobile
}) => {
  return (
    <>
      {isOpenMobile && (
        <div
          className="mobile-sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0, 0, 0, 0.65)',
            backdropFilter: 'blur(3px)',
            WebkitBackdropFilter: 'blur(3px)',
            zIndex: 150
          }}
        />
      )}

      <aside
        aria-label="Navigazione principale"
        style={{
          width: '260px',
          background: '#0f172a',
          borderRight: '1px solid #1e293b',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between',
          padding: '20px 14px',
          height: '100dvh',
          maxHeight: '100vh',
          overflowY: 'auto',
          position: 'fixed',
          top: 0,
          left: 0,
          zIndex: 160,
          transform: isOpenMobile ? 'translateX(0)' : undefined,
          transition: 'transform 0.25s ease-in-out',
          flexShrink: 0
        }}
        className={isOpenMobile ? 'sidebar-open' : 'sidebar-desktop'}
      >
        <div>
          {/* Logo and Brand */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '0 8px 18px', borderBottom: '1px solid #1e293b' }}>
            <div style={{
              width: '36px',
              height: '36px',
              borderRadius: '10px',
              background: '#0369a1',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: 'white'
            }}>
              <HardDrive size={20} />
            </div>
            <div>
              <div style={{ fontWeight: 'bold', fontSize: '15px', color: '#f8fafc', letterSpacing: '-0.3px' }}>
                Media Manager
              </div>
              <div style={{ fontSize: '12px', color: '#38bdf8', fontWeight: 600 }}>
                Personal Edition
              </div>
            </div>
          </div>

          {/* Grouped Navigation */}
          <nav style={{ display: 'flex', flexDirection: 'column', gap: '14px', marginTop: '16px' }}>
            {MENU_GROUPS.map((group) => (
              <div key={group.title} style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                <div style={{
                  fontSize: '11px',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '0.06em',
                  color: '#94a3b8',
                  padding: '0 12px 4px',
                }}>
                  {group.title}
                </div>
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const isActive =
                    currentTab === item.id ||
                    (item.id === 'library' && (currentTab === 'photos' || currentTab === 'videos'));
                  const activeColor = item.accent || '#38bdf8';
                  return (
                    <button
                      key={item.id}
                      type="button"
                      aria-current={isActive ? 'page' : undefined}
                      onClick={() => {
                        onTabChange(item.id);
                        if (onCloseMobile) onCloseMobile();
                      }}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '12px',
                        padding: '9px 12px',
                        borderRadius: '10px',
                        border: 'none',
                        background: isActive ? '#1e293b' : 'transparent',
                        color: isActive ? activeColor : '#cbd5e1',
                        fontSize: '13px',
                        fontWeight: isActive ? 600 : 500,
                        textAlign: 'left',
                      }}
                    >
                      <Icon size={17} color={isActive ? activeColor : '#94a3b8'} />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
        </div>

        {/* User Card & Logout */}
        <div style={{ borderTop: '1px solid #1e293b', paddingTop: '14px', marginTop: '16px' }}>
          <div style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '8px 10px',
            background: '#1e293b',
            borderRadius: '10px'
          }}>
            <div
              title={currentUser?.email || currentUser?.display_name || 'Utente'}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '10px',
                minWidth: 0,
                paddingRight: '8px',
                cursor: 'default'
              }}
            >
              <div style={{
                width: '28px',
                height: '28px',
                borderRadius: '50%',
                background: '#334155',
                color: '#38bdf8',
                fontSize: '12px',
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0
              }}>
                {(currentUser?.display_name || currentUser?.username || 'U').charAt(0).toUpperCase()}
              </div>
              <div style={{
                fontSize: '13px',
                fontWeight: 600,
                color: '#f8fafc',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap'
              }}>
                {currentUser?.display_name || 'Utente'}
              </div>
            </div>
            <button
              type="button"
              onClick={onLogout}
              title="Disconnetti"
              aria-label="Disconnetti"
              style={{
                background: 'transparent',
                border: 'none',
                color: '#cbd5e1',
                padding: '6px',
                borderRadius: '6px',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                minWidth: '32px',
                minHeight: '32px'
              }}
            >
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>
    </>
  );
};
