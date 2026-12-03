import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Terminal as XTerm } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { ArrowLeft, RefreshCw, Terminal as TerminalIcon } from 'lucide-react';

async function createTerminalSession() {
  const res = await fetch('/api/v1/shell/session', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify({}),
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  const data = await res.json();
  if (!data.session_id) {
    throw new Error('Missing session_id');
  }
  return data.session_id;
}

const MAX_INPUT_CHUNK = 4096;
const MAX_LINE_LEN = 1024;
const MAX_PENDING = 3000;

export default function FakeTerminal({ onBackToConsole }) {
  const containerRef = useRef(null);
  const termRef = useRef(null);
  const fitAddonRef = useRef(null);
  const wsRef = useRef(null);

  const lineRef = useRef('');
  const cursorRef = useRef(0);
  const promptColRef = useRef(26); // length of "admin@prod-fin-srv-01:~$ "
  const historyRef = useRef([]);
  const historyIdxRef = useRef(-1);
  const draftLineRef = useRef('');
  const waitingRef = useRef(false);
  const pendingQueueRef = useRef([]);
  const waitTimeoutRef = useRef(null);
  const mountedRef = useRef(true);

  const [sessionId, setSessionId] = useState(() => {
    const sid = new URLSearchParams(window.location.search).get('sid');
    return sid || '';
  });
  const [status, setStatus] = useState('CONNECTING');
  const [reconnectTick, setReconnectTick] = useState(0);

  const moveTerminalCursor = useCallback((fromIdx, toIdx) => {
    const term = termRef.current;
    if (!term || fromIdx === toIdx) return;
    const cols = Math.max(1, term.cols || 80);
    const startCol = promptColRef.current;
    const fromRow = Math.floor((startCol + fromIdx) / cols);
    const toRow = Math.floor((startCol + toIdx) / cols);
    const toCol = (startCol + toIdx) % cols;
    const rowDiff = toRow - fromRow;
    let seq = '';
    if (rowDiff < 0) seq += `\x1b[${-rowDiff}A`;
    else if (rowDiff > 0) seq += `\x1b[${rowDiff}B`;
    seq += `\r`;
    if (toCol > 0) seq += `\x1b[${toCol}C`;
    term.write(seq);
  }, []);

  const replaceCurrentLine = useCallback(
    (nextLine) => {
      const term = termRef.current;
      if (!term) return;
      moveTerminalCursor(cursorRef.current, 0);
      term.write('\x1b[J');
      if (nextLine.length > 0) {
        term.write(nextLine);
      }
      lineRef.current = nextLine;
      cursorRef.current = nextLine.length;
    },
    [moveTerminalCursor],
  );

  const processInputRef = useRef(null);

  const submitLine = useCallback((cmd) => {
    const term = termRef.current;
    const ws = wsRef.current;
    if (!term) return;

    term.write('\r\n');
    if (cmd.trim().length > 0) {
      const hist = historyRef.current;
      if (hist[hist.length - 1] !== cmd) {
        hist.push(cmd);
      }
    }
    lineRef.current = '';
    cursorRef.current = 0;
    historyIdxRef.current = -1;
    draftLineRef.current = '';

    if (ws && ws.readyState === WebSocket.OPEN) {
      waitingRef.current = true;
      if (waitTimeoutRef.current) {
        clearTimeout(waitTimeoutRef.current);
      }
      waitTimeoutRef.current = setTimeout(() => {
        waitingRef.current = false;
        waitTimeoutRef.current = null;
        if (pendingQueueRef.current.length > 0 && processInputRef.current) {
          const queued = pendingQueueRef.current.splice(0).join('');
          processInputRef.current(queued, true);
        }
      }, 10000);
      ws.send(JSON.stringify({ cmd: String(cmd).slice(0, MAX_LINE_LEN) }));
    } else {
      term.write('\x1b[31m[Connection closed — click Reconnect to open a new shell]\x1b[0m\r\n');
    }
  }, []);

  const processInput = useCallback(
    (data, bypassWait = false) => {
      const term = termRef.current;
      const ws = wsRef.current;
      if (!term || !data) return;
      if (data.length > MAX_INPUT_CHUNK) data = data.slice(0, MAX_INPUT_CHUNK);

      const queuePending = (item) => {
        if (pendingQueueRef.current.length < MAX_PENDING) {
          pendingQueueRef.current.push(item);
        }
      };

      let i = 0;
      while (i < data.length) {
        const ch = data[i];

        // Ctrl+C always interrupts immediately
        if (ch === '\x03') {
          pendingQueueRef.current = [];
          const wasWaiting = waitingRef.current;
          lineRef.current = '';
          cursorRef.current = 0;
          historyIdxRef.current = -1;
          draftLineRef.current = '';
          term.write('^C\r\n');
          if (!wasWaiting && ws && ws.readyState === WebSocket.OPEN) {
            waitingRef.current = true;
            if (waitTimeoutRef.current) clearTimeout(waitTimeoutRef.current);
            waitTimeoutRef.current = setTimeout(() => {
              waitingRef.current = false;
              waitTimeoutRef.current = null;
            }, 10000);
            ws.send(JSON.stringify({ cmd: '' }));
          }
          i += 1;
          continue;
        }

        // Handle ANSI escape sequences (CSI and SS3)
        if (ch === '\x1b') {
          const rest = data.slice(i);
          if (rest.startsWith('\x1b[A')) {
            if (waitingRef.current && !bypassWait) {
              queuePending('\x1b[A');
            } else {
              const hist = historyRef.current;
              if (hist.length > 0) {
                if (historyIdxRef.current === -1) {
                  draftLineRef.current = lineRef.current;
                  historyIdxRef.current = hist.length - 1;
                } else if (historyIdxRef.current > 0) {
                  historyIdxRef.current -= 1;
                }
                replaceCurrentLine(hist[historyIdxRef.current]);
              }
            }
            i += 3;
            continue;
          }
          if (rest.startsWith('\x1b[B')) {
            if (waitingRef.current && !bypassWait) {
              queuePending('\x1b[B');
            } else if (historyIdxRef.current !== -1) {
              const hist = historyRef.current;
              if (historyIdxRef.current < hist.length - 1) {
                historyIdxRef.current += 1;
                replaceCurrentLine(hist[historyIdxRef.current]);
              } else {
                historyIdxRef.current = -1;
                replaceCurrentLine(draftLineRef.current);
              }
            }
            i += 3;
            continue;
          }
          if (rest.startsWith('\x1b[D')) {
            if (waitingRef.current && !bypassWait) {
              queuePending('\x1b[D');
            } else if (cursorRef.current > 0) {
              moveTerminalCursor(cursorRef.current, cursorRef.current - 1);
              cursorRef.current -= 1;
            }
            i += 3;
            continue;
          }
          if (rest.startsWith('\x1b[C')) {
            if (waitingRef.current && !bypassWait) {
              queuePending('\x1b[C');
            } else if (cursorRef.current < lineRef.current.length) {
              moveTerminalCursor(cursorRef.current, cursorRef.current + 1);
              cursorRef.current += 1;
            }
            i += 3;
            continue;
          }
          const match = rest.match(/^\x1b(\[[0-9;]*[A-Za-z~]|O[A-Za-z])/);
          if (match) {
            i += match[0].length;
            continue;
          }
          i += 1;
          continue;
        }

        // If waiting for server response, buffer subsequent keystrokes cleanly
        if (waitingRef.current && !bypassWait) {
          queuePending(ch);
          i += 1;
          continue;
        }

        // Enter (\r or \n; collapse \r\n)
        if (ch === '\r' || ch === '\n') {
          if (ch === '\r' && data[i + 1] === '\n') {
            i += 1;
          }
          submitLine(lineRef.current);
          i += 1;
          continue;
        }

        // Backspace (\x7f or \b)
        if (ch === '\x7f' || ch === '\b') {
          if (cursorRef.current > 0) {
            const line = lineRef.current;
            const pos = cursorRef.current;
            const before = line.slice(0, pos - 1);
            const after = line.slice(pos);
            moveTerminalCursor(pos, pos - 1);
            term.write(`\x1b[J${after}`);
            lineRef.current = before + after;
            cursorRef.current = pos - 1;
            moveTerminalCursor(lineRef.current.length, pos - 1);
          }
          i += 1;
          continue;
        }

        // Ctrl+U: clear current input line
        if (ch === '\x15') {
          replaceCurrentLine('');
          i += 1;
          continue;
        }

        // Ctrl+L: clear terminal viewport
        if (ch === '\x0c') {
          term.clear();
          i += 1;
          continue;
        }

        // Accept only printable ASCII (matching backend terminal sanitizer)
        const code = ch.charCodeAt(0);
        if (code < 32 || code > 126) {
          i += 1;
          continue;
        }

        // Printable character
        if (lineRef.current.length >= MAX_LINE_LEN) {
          i += 1;
          continue;
        }
        const line = lineRef.current;
        const pos = cursorRef.current;
        if (pos === line.length) {
          lineRef.current = line + ch;
          cursorRef.current = pos + 1;
          term.write(ch);
        } else {
          const before = line.slice(0, pos);
          const after = line.slice(pos);
          lineRef.current = before + ch + after;
          cursorRef.current = pos + 1;
          term.write(`\x1b[J${ch}${after}`);
          moveTerminalCursor(lineRef.current.length, pos + 1);
        }
        i += 1;
      }
    },
    [moveTerminalCursor, replaceCurrentLine, submitLine],
  );

  useEffect(() => {
    processInputRef.current = processInput;
  }, [processInput]);

  // Initialize xterm instance once
  useEffect(() => {
    mountedRef.current = true;
    const container = containerRef.current;
    if (!container) return undefined;

    const term = new XTerm({
      cursorBlink: true,
      convertEol: true,
      scrollback: 2000,
      fontFamily: '"JetBrains Mono", "Cascadia Mono", Menlo, Consolas, monospace',
      fontSize: 14,
      lineHeight: 1.3,
      theme: {
        background: '#0b1512',
        foreground: '#e3efe9',
        cursor: '#c8e86b',
        cursorAccent: '#0b1512',
        selectionBackground: 'rgba(200, 232, 107, 0.28)',
        black: '#14261f',
        red: '#ff8a7a',
        green: '#7fd69a',
        yellow: '#e9c46a',
        blue: '#7db4ff',
        magenta: '#c3a6ff',
        cyan: '#6fd6d0',
        white: '#e3efe9',
        brightBlack: '#5f7a6f',
        brightRed: '#ffa89c',
        brightGreen: '#a3e8b8',
        brightYellow: '#f4d88f',
        brightBlue: '#a2c9ff',
        brightMagenta: '#d8c7ff',
        brightCyan: '#93e6e1',
        brightWhite: '#ffffff',
      },
    });

    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(container);
    fitAddon.fit();
    term.focus();

    termRef.current = term;
    fitAddonRef.current = fitAddon;

    const dataSub = term.onData((data) => processInput(data, false));

    const handleResize = () => {
      try {
        fitAddon.fit();
      } catch {
        // Ignore resize errors during unmount
      }
    };
    window.addEventListener('resize', handleResize);
    const resizeObserver = new ResizeObserver(handleResize);
    resizeObserver.observe(container);

    return () => {
      mountedRef.current = false;
      dataSub.dispose();
      window.removeEventListener('resize', handleResize);
      resizeObserver.disconnect();
      if (waitTimeoutRef.current) {
        clearTimeout(waitTimeoutRef.current);
      }
      term.dispose();
      termRef.current = null;
      fitAddonRef.current = null;
    };
  }, [processInput]);

  // Establish WebSocket session
  useEffect(() => {
    let cancelled = false;
    let activeWs = null;

    async function connect() {
      setStatus('CONNECTING');
      let sid = new URLSearchParams(window.location.search).get('sid') || sessionId;
      let usedUrlSid = Boolean(sid);

      if (!sid) {
        try {
          sid = await createTerminalSession();
          if (cancelled) return;
          setSessionId(sid);
          window.history.replaceState(null, '', `/terminal?sid=${encodeURIComponent(sid)}`);
        } catch {
          if (!cancelled) {
            setStatus('DISCONNECTED');
            termRef.current?.write('\x1b[31mUnable to establish SSH gateway session.\x1b[0m\r\n');
          }
          return;
        }
      }

      const openSocket = (targetSid, allowFallback) => {
        if (cancelled) return;
        const wsProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${wsProto}//${window.location.host}/ws/shell/${encodeURIComponent(targetSid)}`;
        const ws = new WebSocket(wsUrl);
        activeWs = ws;
        wsRef.current = ws;

        let opened = false;

        ws.onopen = () => {
          opened = true;
          if (cancelled) {
            ws.close();
            return;
          }
          setStatus('CONNECTED');
          termRef.current?.focus();
        };

        ws.onmessage = (event) => {
          if (cancelled) return;
          if (waitTimeoutRef.current) {
            clearTimeout(waitTimeoutRef.current);
            waitTimeoutRef.current = null;
          }
          waitingRef.current = false;
          const payload = typeof event.data === 'string' ? event.data : '';
          if (payload) {
            termRef.current?.write(payload, () => {
              if (termRef.current) {
                promptColRef.current = termRef.current.buffer.active.cursorX;
              }
            });
          }
          if (pendingQueueRef.current.length > 0) {
            const queued = pendingQueueRef.current.splice(0).join('');
            processInput(queued, false);
          }
        };

        ws.onclose = async () => {
          if (cancelled) return;
          waitingRef.current = false;
          if (waitTimeoutRef.current) {
            clearTimeout(waitTimeoutRef.current);
            waitTimeoutRef.current = null;
          }

          // If the ?sid= from URL was rejected before opening, obtain a fresh session automatically
          if (!opened && allowFallback) {
            try {
              const freshSid = await createTerminalSession();
              if (cancelled) return;
              setSessionId(freshSid);
              window.history.replaceState(
                null,
                '',
                `/terminal?sid=${encodeURIComponent(freshSid)}`,
              );
              openSocket(freshSid, false);
              return;
            } catch {
              // Fall through to disconnected state
            }
          }

          setStatus('DISCONNECTED');
          termRef.current?.write('\r\n\x1b[33mConnection to prod-fin-srv-01 closed.\x1b[0m\r\n');
        };

        ws.onerror = () => {
          // Handled in onclose
        };
      };

      openSocket(sid, usedUrlSid);
    }

    connect();

    return () => {
      cancelled = true;
      if (activeWs) {
        activeWs.close();
      }
      wsRef.current = null;
    };
  }, [reconnectTick]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleReconnect = () => {
    lineRef.current = '';
    cursorRef.current = 0;
    waitingRef.current = false;
    pendingQueueRef.current = [];
    termRef.current?.write('\r\n\x1b[36mReconnecting to prod-fin-srv-01...\x1b[0m\r\n');
    setReconnectTick((n) => n + 1);
  };

  const dot =
    status === 'CONNECTED' ? 'bg-lime' : status === 'CONNECTING' ? 'bg-[#e9c46a] animate-pulse' : 'bg-[#ff8a7a]';

  return (
    <div className="on-pine flex h-screen w-screen flex-col overflow-hidden bg-[#0b1512] font-sans text-mist">
      <header className="flex h-14 shrink-0 items-center justify-between gap-4 border-b border-white/10 bg-pine-800 px-4">
        <div className="flex min-w-0 items-center gap-3">
          <a
            href="/admin"
            onClick={(e) => {
              e.preventDefault();
              onBackToConsole();
            }}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-white/25 px-2.5 py-1.5 text-sm font-medium text-white transition-colors hover:bg-white/10"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span className="hidden sm:inline">Ops Console</span>
          </a>

          <div className="flex min-w-0 items-center gap-2.5">
            <TerminalIcon className="h-[18px] w-[18px] shrink-0 text-lime" aria-hidden="true" />
            <span className="truncate text-sm font-semibold text-white">Web SSH Gateway</span>
            <span className="hidden truncate font-mono text-xs text-mist-2 md:inline">admin@prod-fin-srv-01</span>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-3">
          {sessionId && (
            <span className="hidden font-mono text-xs text-mist-2 sm:inline">sid {sessionId.slice(0, 8)}</span>
          )}

          <span className="inline-flex items-center gap-2 rounded-full border border-white/25 px-3 py-1 text-xs font-semibold text-white">
            <span className={`h-2 w-2 rounded-full ${dot}`} aria-hidden="true" />
            {status}
          </span>

          {status === 'DISCONNECTED' && (
            <button
              type="button"
              onClick={handleReconnect}
              className="inline-flex items-center gap-1.5 rounded-md bg-lime px-3 py-1.5 text-sm font-semibold text-pine-950 transition-colors hover:bg-lime-dark"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Reconnect</span>
            </button>
          )}
        </div>
      </header>

      <div
        ref={containerRef}
        onClick={() => termRef.current?.focus()}
        className="min-h-0 w-full flex-1 bg-[#0b1512] px-4 py-3"
      />
    </div>
  );
}
