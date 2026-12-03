import React, { useState } from 'react';
import {
  ChevronRight,
  ClipboardList,
  Database,
  DatabaseBackup,
  Download,
  FileText,
  LayoutDashboard,
  LogOut,
  Search,
  Server,
  ShieldCheck,
  Terminal,
  X,
} from 'lucide-react';
import { FinCoreWordmark } from '@/components/FinCoreMark.jsx';

const DEFAULT_SERVICES = [
  { name: 'fincore-ledger-api', status: 'active (running)', port: '8443/tcp', pid: '1842' },
  { name: 'postgresql@15-main', status: 'active (running)', port: '5432/tcp', pid: '1104' },
  { name: 'nginx-internal-gw', status: 'active (running)', port: '80/443', pid: '942' },
  { name: 'redis-session-store', status: 'active (running)', port: '6379/tcp', pid: '1289' },
];

const DEFAULT_FILES = [
  { name: '.env.bak', size: '1.8 KB', modified: '2026-11-28 03:14 UTC', note: 'Pre-migration app environment backup' },
  { name: 'db_credentials_legacy.conf', size: '942 B', modified: '2026-11-19 18:40 UTC', note: 'Legacy ledger read-replica creds' },
  { name: 'Q4_payroll_backup.docx', size: '48.4 KB', modified: '2026-11-30 22:05 UTC', note: 'Finance payroll reconciliation export' },
];

function normalizeFiles(raw) {
  const list = raw?.files || raw?.bait_files || raw?.artifacts;
  if (!Array.isArray(list) || list.length === 0) {
    return DEFAULT_FILES;
  }
  return list.map((item) => {
    if (typeof item === 'string') {
      return { name: item, size: '—', modified: 'Recent', note: 'Operations artifact' };
    }
    return {
      name: item.name || item.filename || 'artifact.dat',
      size: item.size || '—',
      modified: item.modified || item.updated_at || item.updated || 'Recent',
      note: item.note || item.description || (item.path ? `Archived at ${item.path}` : 'Configuration snapshot'),
      downloadUrl: item.download_url || null,
    };
  });
}

// Resource figures match the numbers the shell banner prints (load 0.42, memory 39%, disk 42%).
const RESOURCES = [
  { label: 'CPU', value: 11, text: '11% of 4 cores' },
  { label: 'Memory', value: 39, text: '39% of 16 GB' },
  { label: 'Disk /', value: 42, text: '42% of 77.85 GB' },
];

const NAV = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard, anchor: 'top' },
  { id: 'services', label: 'Services', icon: Server, anchor: 'services' },
  { id: 'backups', label: 'Backups', icon: DatabaseBackup, anchor: 'backups' },
  { id: 'databases', label: 'Databases', icon: Database, anchor: 'database' },
  { id: 'access', label: 'Access control', icon: ShieldCheck, restricted: true },
  { id: 'audit', label: 'Audit log', icon: ClipboardList, restricted: true },
];

const TH = 'px-5 py-2.5 text-left text-xs font-semibold text-ink-3 bg-work-2/60 border-b border-line';
const TD = 'px-5 py-3 text-sm';

function Panel({ id, title, hint, children, className = '' }) {
  return (
    <section id={id} className={`scroll-mt-20 rounded-lg border border-line bg-white ${className}`}>
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 px-5 pb-3 pt-4">
        <h2 className="text-[15px] font-bold tracking-tight">{title}</h2>
        {hint && <p className="text-xs text-ink-3">{hint}</p>}
      </header>
      {children}
    </section>
  );
}

function Meter({ label, value, text }) {
  const tone = value > 80 ? 'bg-state-bad' : value > 60 ? 'bg-[#d9941b]' : 'bg-pine-700';
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-sm font-semibold">{label}</span>
        <span className="tnum text-xs text-ink-3">{text}</span>
      </div>
      <div className="mt-2 h-2 overflow-hidden rounded-full bg-work-2" role="meter" aria-label={label} aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
        <div className={`h-full rounded-full ${tone}`} style={{ width: `${value}%` }} />
      </div>
    </div>
  );
}

export default function FakeInternalPortal({
  sessionId,
  username,
  portalData,
  onOpenTerminal,
  onSignOut,
}) {
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');

  const hostname = portalData?.hostname || portalData?.server?.hostname || portalData?.host || 'prod-fin-srv-01.corp.fincore.internal';
  const osInfo = portalData?.os || portalData?.server?.os || 'Ubuntu 22.04.4 LTS (GNU/Linux 5.15.0-105-generic x86_64)';
  const uptime = portalData?.uptime || portalData?.server?.uptime || '47d 14h 22m';
  const loadAvg = portalData?.load || portalData?.server?.load || '0.42, 0.38, 0.31';
  const dbNotice =
    portalData?.db_notice ||
    portalData?.connection_string ||
    portalData?.db?.connection_string ||
    portalData?.db_admin?.endpoint ||
    'postgresql://svc_payroll:FinC0re_Pr0d#2025@10.24.8.14:5432/fincore_prod';
  const dbHost = portalData?.db?.host || 'db-admin.corp.fincore.internal (10.24.8.14:5432)';
  const services = Array.isArray(portalData?.services) && portalData.services.length > 0
    ? portalData.services
    : DEFAULT_SERVICES;
  const files = normalizeFiles(portalData);
  const terminalHref = sessionId
    ? `/terminal?sid=${encodeURIComponent(sessionId)}`
    : '/terminal';

  // The account is shown as the directory would return it, never as the raw text typed into the form.
  const account = /^[A-Za-z0-9_.\\-]{1,32}$/.test(username || '') ? username : 'admin';

  const openTerminal = (e) => {
    e.preventDefault();
    onOpenTerminal(sessionId);
  };

  const go = (item) => {
    if (item.restricted) {
      setNotice(`${item.label} requires the platform-admin role. Your role: sys_ops_admin.`);
      return;
    }
    setNotice('');
    if (item.anchor === 'top') window.scrollTo({ top: 0 });
    else document.getElementById(item.anchor)?.scrollIntoView();
  };

  const runSearch = (e) => {
    e.preventDefault();
    if (query.trim()) setNotice(`No results for "${query.trim().slice(0, 60)}" in hosts, services or files you can access.`);
  };

  return (
    <div className="flex min-h-screen bg-work font-sans text-ink">
      {/* Sidebar */}
      <aside className="on-pine sticky top-0 hidden h-screen w-64 shrink-0 flex-col bg-pine-800 text-mist lg:flex">
        <div className="px-5 pb-4 pt-5">
          <FinCoreWordmark light tone="lime" />
        </div>

        <nav aria-label="Console" className="mt-2 flex-1 space-y-0.5 px-3">
          {NAV.map((item) => {
            const Icon = item.icon;
            const active = item.id === 'overview';
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => go(item)}
                aria-current={active ? 'page' : undefined}
                className={`flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm font-medium transition-colors ${
                  active ? 'bg-lime text-pine-950' : 'text-mist hover:bg-white/10'
                }`}
              >
                <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="border-t border-white/12 p-4">
          <div className="flex items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-lime text-sm font-bold uppercase text-pine-950" aria-hidden="true">
              {account.slice(0, 1)}
            </span>
            <div className="min-w-0 leading-tight">
              <p className="truncate text-sm font-semibold text-white">{account}</p>
              <p className="truncate text-xs text-mist-2">sys_ops_admin</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onSignOut}
            className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-md border border-white/25 px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-white/10"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top bar */}
        <header className="sticky top-0 z-20 border-b border-line bg-white/95 backdrop-blur-sm">
          <div className="flex h-14 items-center gap-4 px-5 sm:px-8">
            <div className="lg:hidden">
              <FinCoreWordmark />
            </div>
            <nav aria-label="Breadcrumb" className="hidden min-w-0 items-center gap-1.5 text-sm text-ink-3 lg:flex">
              <span>Production</span>
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Hosts</span>
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="font-mono text-[13px] font-medium text-ink">prod-fin-srv-01</span>
            </nav>

            <form onSubmit={runSearch} className="relative ml-auto hidden w-full max-w-sm md:block" role="search">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-3" aria-hidden="true" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search hosts, services, files"
                aria-label="Search"
                className="w-full rounded-md border border-line bg-work py-2 pl-9 pr-3 text-sm placeholder:text-ink-3 focus:border-pine-800 focus:bg-white focus:outline-none focus:ring-2 focus:ring-pine-800/25"
              />
            </form>

            <span className="ml-auto inline-flex shrink-0 items-center gap-1.5 rounded-md border border-[#e6c27a] bg-[#fdf3dc] px-2.5 py-1 text-xs font-semibold text-[#7a4b00] md:ml-0">
              <span className="h-1.5 w-1.5 rounded-full bg-[#d9941b]" aria-hidden="true" />
              Production
            </span>
            <button
              type="button"
              onClick={onSignOut}
              className="inline-flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1.5 text-sm font-medium transition-colors hover:border-ink-3 lg:hidden"
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">Sign out</span>
            </button>
          </div>
        </header>

        <main id="top" className="mx-auto w-full max-w-6xl flex-1 space-y-6 px-5 py-7 sm:px-8">
          {notice && (
            <div role="status" className="flex items-start justify-between gap-3 rounded-md border border-line bg-white px-4 py-3 text-sm">
              <span className="flex items-start gap-2.5">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-ink-3" aria-hidden="true" />
                {notice}
              </span>
              <button type="button" onClick={() => setNotice('')} aria-label="Dismiss" className="rounded p-0.5 text-ink-3 hover:text-ink">
                <X className="h-4 w-4" />
              </button>
            </div>
          )}

          {/* Host header */}
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="min-w-0">
              <h1 className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="break-all font-mono text-[26px] font-medium leading-tight tracking-tight">prod-fin-srv-01</span>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-state-ok/10 px-2.5 py-0.5 text-xs font-semibold text-state-ok">
                  <span className="h-1.5 w-1.5 rounded-full bg-state-ok" aria-hidden="true" />
                  Online
                </span>
              </h1>
              <p className="mt-1.5 break-words text-sm text-ink-2">
                <span className="font-mono text-[13px]">{hostname}</span>
              </p>
            </div>

            <a
              href={terminalHref}
              onClick={openTerminal}
              className="inline-flex items-center gap-2 rounded-md bg-pine-800 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-pine-700 active:bg-pine-900"
            >
              <Terminal className="h-4 w-4" aria-hidden="true" />
              <span>Open Web SSH Terminal</span>
            </a>
          </div>

          {/* Row 1: how the host is doing, and what it is */}
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Panel title="Resources" hint={`Load average ${loadAvg}`} className="h-full">
              <div className="space-y-4 px-5 pb-5 pt-1">
                {RESOURCES.map((r) => (
                  <Meter key={r.label} {...r} />
                ))}
              </div>
            </Panel>

            <Panel title="Host details" className="h-full">
              <dl className="divide-y divide-line text-sm">
                {[
                  ['Address', '10.24.8.12'],
                  ['Region', 'us-east-1a'],
                  ['Uptime', uptime],
                  ['System', osInfo.split(' (')[0]],
                ].map(([k, v]) => (
                  <div key={k} className="flex items-baseline justify-between gap-4 px-5 py-2.5">
                    <dt className="text-ink-3">{k}</dt>
                    <dd className="min-w-0 truncate text-right font-medium">{v}</dd>
                  </div>
                ))}
              </dl>
            </Panel>
          </div>

          {/* Row 2: services and database access, equal height */}
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Panel id="services" title="Running services" hint="All services nominal" className="h-full overflow-hidden">
              <div className="relative overflow-x-auto">
                <table className="w-full sm:min-w-[460px]">
                  <thead>
                    <tr>
                      <th className={TH}>Service</th>
                      <th className={`${TH} hidden sm:table-cell`}>PID</th>
                      <th className={`${TH} hidden sm:table-cell`}>Port</th>
                      <th className={TH}>State</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {services.map((svc) => (
                      <tr key={svc.name} className="transition-colors hover:bg-work/70">
                        <td className={`${TD} font-mono text-[13px] font-medium`}>{svc.name}</td>
                        <td className={`${TD} hidden font-mono text-[13px] text-ink-2 sm:table-cell`}>{svc.pid || '—'}</td>
                        <td className={`${TD} hidden font-mono text-[13px] text-ink-2 sm:table-cell`}>{svc.port || '—'}</td>
                        <td className={TD}>
                          <span className="inline-flex items-center gap-1.5 font-medium text-state-ok">
                            <span className="h-1.5 w-1.5 rounded-full bg-state-ok" aria-hidden="true" />
                            {svc.status || 'active'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel id="database" title="Database access" hint={dbHost.split(' ')[0]} className="h-full">
              <div className="px-5 pb-5">
                <p className="text-sm leading-relaxed text-ink-2">
                  The pgAdmin web interface is limited to the internal VPC. From this host, connect with psql or check
                  the nightly dumps in <span className="font-mono text-[13px] text-ink">/opt/backups/</span>.
                </p>
                <div className="mt-3 select-all break-all rounded-md border border-line bg-work px-3 py-2.5 font-mono text-xs leading-relaxed">
                  {dbNotice}
                </div>
                <a
                  href={terminalHref}
                  onClick={openTerminal}
                  className="mt-4 inline-flex items-center gap-2 rounded-md border border-pine-800 px-3.5 py-2 text-sm font-semibold text-pine-800 transition-colors hover:bg-pine-800 hover:text-white"
                >
                  <Terminal className="h-4 w-4" aria-hidden="true" />
                  <span>Open Web SSH Terminal</span>
                </a>
              </div>
            </Panel>
          </div>

          <Panel id="backups" title="Backups and configuration snapshots" hint="Staged from /opt/backups/ and the application root" className="overflow-hidden">
            <div className="relative overflow-x-auto">
              <table className="w-full min-w-[560px]">
                <thead>
                  <tr>
                    <th className={TH}>File</th>
                    <th className={`${TH} hidden md:table-cell`}>Size</th>
                    <th className={`${TH} hidden md:table-cell`}>Modified</th>
                    <th className={`${TH} text-right`}>
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {files.map((file) => {
                    const href = file.downloadUrl || `/api/v1/files/${encodeURIComponent(file.name)}`;
                    const safeHref = typeof href === 'string' && href.startsWith('/api/v1/files/');
                    return (
                      <tr key={file.name} className="transition-colors hover:bg-work/70">
                        <td className={TD}>
                          <div className="flex min-w-0 items-start gap-3">
                            <FileText className="mt-0.5 h-4 w-4 shrink-0 text-ink-3" aria-hidden="true" />
                            <div className="min-w-0">
                              <div className="break-all font-mono text-[13px] font-medium">{file.name}</div>
                              <div className="mt-0.5 text-xs text-ink-3">{file.note}</div>
                            </div>
                          </div>
                        </td>
                        <td className={`${TD} hidden whitespace-nowrap font-mono text-[13px] text-ink-2 md:table-cell`}>{file.size}</td>
                        <td className={`${TD} hidden whitespace-nowrap font-mono text-[13px] text-ink-2 md:table-cell`}>{file.modified}</td>
                        <td className={`${TD} text-right`}>
                          {safeHref ? (
                            <a
                              href={href}
                              download={file.name}
                              className="inline-flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1.5 text-xs font-semibold transition-colors hover:border-pine-800 hover:text-pine-800"
                            >
                              <Download className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Download</span>
                            </a>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>

          <footer className="pb-2 pt-2 text-center text-xs text-ink-3">
            FinCore Financial Technologies Ltd. Internal Operations Gateway v4.18.2. Authorised use only.
          </footer>
        </main>
      </div>
    </div>
  );
}
