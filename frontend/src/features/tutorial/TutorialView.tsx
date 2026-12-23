import React from 'react';
import {
  Sparkles,
  LayoutDashboard,
  Grid,
  FolderOpen,
  Copy,
  ShieldCheck,
  Trash2,
  Clock,
  Settings,
  Brain,
  CheckCircle2,
  ArrowRight
} from 'lucide-react';

interface TutorialViewProps {
  onNavigate?: (tab: string) => void;
}

export const TutorialView: React.FC<TutorialViewProps> = ({ onNavigate }) => {
  const sections = [
    {
      id: 'dashboard',
      title: '1. Dashboard',
      icon: LayoutDashboard,
      color: '#38bdf8',
      points: [
        'Mostra a colpo d’occhio foto, video, spazio totale indicizzato, copie duplicate e percentuale di copertura backup (file protetti su 2+ dischi diversi).',
        'I dati sono pre-caricati e messi in cache sul server per un’apertura istantanea; usa il tasto Aggiorna per forzare un ricalcolo immediato.'
      ]
    },
    {
      id: 'library',
      title: '2. Libreria (Foto, Video & Filtri Avanzati)',
      icon: Grid,
      color: '#a855f7',
      points: [
        'Contiene tutti i media (Foto, Video, RAW, Live Photo) con viste Griglia, Timeline mensile ed Elenco tabellare.',
        'Filtri Avanzati & Dispositivi: puoi filtrare per Produttore con checkbox multi-selezione in modalità Includi o Escludi (es. escludi NIKON mantenendo i video iPhone senza EXIF), Modello, Estensione, Dimensione (Min/Max MB), Intervallo Date, GPS e "Non presente in: <disco>".',
        'Selezione multipla o tasto destro per aggiungere a Preferiti, Album, Tag o salvare direttamente in un Piano di Backup.'
      ]
    },
    {
      id: 'browse',
      title: '3. Sfoglia & Confronto Dischi (Split-View)',
      icon: FolderOpen,
      color: '#38bdf8',
      points: [
        'Naviga tra cartelle e file di qualsiasi disco indicizzato, anche quando il disco è Offline (scollegato).',
        'Attiva "Confronto Split-View (2 Dischi)" per affiancare Disco A e Disco B, vedere subito quali file sono "Solo qui" vs "Su entrambi" (confronto SHA-256) e aprire qualsiasi anteprima.'
      ]
    },
    {
      id: 'duplicates',
      title: '4. Duplicati & Pulizia Sicura',
      icon: Copy,
      color: '#f59e0b',
      points: [
        'Distingue chiaramente i "Duplicati Intra-Disco" (spreco sullo stesso disco) dai "Backup Sani Multi-Disco" (stesso file su 2+ dischi diversi).',
        'Puoi eliminare una copia specifica direttamente dal cestino rosso sul singolo file nel dettaglio media, oppure usare l’Advisor cartelle per pulire intere cartelle duplicate.'
      ]
    },
    {
      id: 'backup_plans',
      title: '5. Piani di Backup & Sync Differita',
      icon: ShieldCheck,
      color: '#34d399',
      points: [
        'Salva un filtro della Libreria (es. "Non presente in 006_Toshiba, no Nikon") o una selezione manuale in un Piano persistente.',
        'Rileva automaticamente la struttura delle cartelle del disco di destinazione (es. DL iPhone/{yyyy-mm}/{filename}) e mostra l’anteprima esatta di dove verrà salvato ogni file.',
        'Collega i dischi quando ti è comodo: vedi quanti file sono "Pronti Ora", quali dischi sorgenti mancano da collegare, ed esegui le copie in blocco o file per file con verifica SHA-256.',
        'Con "Modifica Piano" puoi cambiare nome, disco di destinazione, regola percorso o rimuovere più file selezionati.'
      ]
    },
    {
      id: 'trash',
      title: '6. Cestino (.pmm_trash)',
      icon: Trash2,
      color: '#f87171',
      points: [
        'I file eliminati vengono spostati in sicurezza nella cartella nascosta .pmm_trash del rispettivo disco invece di sparire subito.',
        'Puoi ispezionare, filtrare/ordinare, ripristinare i file nel percorso originale o svuotare il cestino disco per disco.'
      ]
    },
    {
      id: 'scans',
      title: '7. Fonti, Dischi & Scansioni Veloci',
      icon: Clock,
      color: '#22c55e',
      points: [
        'La Scansione Server gira in background con worker multi-thread, SHA-256 a chunk da 2 MB, skip automatico delle miniature per duplicati già noti e salvataggio incrementale ogni 50 file.',
        'Puoi interrompere con Annulla e riprendere dopo senza perdere nulla, oppure usare il campo "Sottocartella (opzionale)" per scansionare una cartella alla volta su dischi molto grandi (1 TB+).'
      ]
    }
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px', maxWidth: '1100px' }}>
      {/* Header */}
      <div>
        <h2 style={{ margin: 0, fontSize: '22px', fontWeight: 700, color: '#f8fafc', display: 'flex', alignItems: 'center', gap: '10px' }}>
          <Sparkles size={22} color="#38bdf8" />
          Guida Completa & Funzioni AI
        </h2>
        <p style={{ margin: '6px 0 0 0', fontSize: '13px', color: '#94a3b8' }}>
          Panoramica aggiornata di tutte le funzionalità del Personal Media Manager e di come sfruttare l’intelligenza artificiale opzionale.
        </p>
      </div>

      {/* AI Dedicated Section */}
      <div style={{
        background: 'linear-gradient(135deg, rgba(88, 28, 135, 0.28), rgba(15, 23, 42, 0.95))',
        border: '1px solid rgba(168, 85, 247, 0.4)',
        borderRadius: '14px',
        padding: '20px',
        display: 'flex',
        flexDirection: 'column',
        gap: '14px'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <Brain size={22} color="#c084fc" />
            <div>
              <h3 style={{ margin: 0, fontSize: '16px', fontWeight: 700, color: '#f8fafc' }}>
                A cosa serve l’AI nel tool? (100% Opzionale)
              </h3>
              <div style={{ fontSize: '12px', color: '#cbd5e1' }}>
                Funziona sia con <strong>Gemini / Ollama locale</strong> (configurabili in Impostazioni) sia con <strong>euristica locale gratuita</strong> se non attivi alcun modello.
              </div>
            </div>
          </div>

          {onNavigate && (
            <button
              type="button"
              onClick={() => onNavigate('settings')}
              style={{
                background: '#7c3aed',
                color: 'white',
                border: 'none',
                borderRadius: '8px',
                padding: '7px 14px',
                fontSize: '12px',
                fontWeight: 600,
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                cursor: 'pointer'
              }}
            >
              <Settings size={13} /> Configura AI in Impostazioni
            </button>
          )}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '12px' }}>
          <div style={{ background: 'rgba(2, 6, 23, 0.55)', border: '1px solid #334155', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '13px', fontWeight: 700, color: '#e9d5ff', marginBottom: '4px' }}>
              1. AI Folder Advisor (in Duplicati)
            </div>
            <div style={{ fontSize: '12px', color: '#94a3b8', lineHeight: 1.5 }}>
              Quando hai due cartelle con le stesse foto sullo stesso disco (es. <code>Export_2022</code> vs <code>2022-08</code>), analizza nomi e struttura e ti consiglia quale cartella tenere e quale spostare nel cestino.
            </div>
          </div>

          <div style={{ background: 'rgba(2, 6, 23, 0.55)', border: '1px solid #334155', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '13px', fontWeight: 700, color: '#e9d5ff', marginBottom: '4px' }}>
              2. Scatto Migliore / Best Shot (Simili)
            </div>
            <div style={{ fontSize: '12px', color: '#94a3b8', lineHeight: 1.5 }}>
              Confronta raffiche o foto quasi identiche (rilevate via dHash) e suggerisce quale scatto è più nitido/riuscito da conservare e quali scartare.
            </div>
          </div>

          <div style={{ background: 'rgba(2, 6, 23, 0.55)', border: '1px solid #334155', borderRadius: '10px', padding: '12px' }}>
            <div style={{ fontSize: '13px', fontWeight: 700, color: '#e9d5ff', marginBottom: '4px' }}>
              3. Smart Albums (in Album & Tag)
            </div>
            <div style={{ fontSize: '12px', color: '#94a3b8', lineHeight: 1.5 }}>
              Raggruppa automaticamente eventi e viaggi in base a date, GPS e cartelle, proponendo nome, descrizione e tag pronti da creare con un click.
            </div>
          </div>
        </div>
      </div>

      {/* Sections Guide */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(310px, 1fr))', gap: '14px' }}>
        {sections.map((sec) => {
          const Icon = sec.icon;
          return (
            <div
              key={sec.id}
              style={{
                background: '#0f172a',
                border: '1px solid #1e293b',
                borderRadius: '12px',
                padding: '16px',
                display: 'flex',
                flexDirection: 'column',
                gap: '10px'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '9px' }}>
                  <Icon size={18} color={sec.color} />
                  <h4 style={{ margin: 0, fontSize: '14px', fontWeight: 700, color: '#f8fafc' }}>{sec.title}</h4>
                </div>
                {onNavigate && (
                  <button
                    type="button"
                    onClick={() => onNavigate(sec.id)}
                    style={{
                      background: '#1e293b',
                      border: 'none',
                      color: '#38bdf8',
                      borderRadius: '6px',
                      padding: '4px 8px',
                      fontSize: '11px',
                      fontWeight: 600,
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '4px',
                      cursor: 'pointer'
                    }}
                  >
                    Apri <ArrowRight size={11} />
                  </button>
                )}
              </div>

              <ul style={{ margin: 0, paddingLeft: '16px', display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '12px', color: '#cbd5e1', lineHeight: 1.45 }}>
                {sec.points.map((pt, i) => (
                  <li key={i}>{pt}</li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>

      {/* Quick Workflow Tip */}
      <div style={{
        background: 'rgba(16, 185, 129, 0.08)',
        border: '1px solid rgba(16, 185, 129, 0.3)',
        borderRadius: '12px',
        padding: '14px 18px',
        display: 'flex',
        alignItems: 'center',
        gap: '12px',
        fontSize: '13px',
        color: '#a7f3d0'
      }}>
        <CheckCircle2 size={18} color="#34d399" style={{ flexShrink: 0 }} />
        <span>
          <strong>Flusso consigliato per nuovi dischi:</strong> Scansiona in <em>Fonti/Scansioni</em> → verifica la struttura in <em>Sfoglia</em> → trova ciò che manca su un disco di backup in <em>Libreria</em> → salva e completa il trasferimento in <em>Piani di Backup</em>.
        </span>
      </div>
    </div>
  );
};
