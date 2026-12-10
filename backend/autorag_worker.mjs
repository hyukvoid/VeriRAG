#!/usr/bin/env node
/**
 * Persistent Node subprocess hosting a process-scoped @autorag/librarian AutoRAGLite runtime.
 * Satisfies AGENTS.md Binding Invariant #6: reuse AutoRAGLite safely at process scope while
 * isolating per-request traces and releasing resources cleanly on shutdown.
 *
 * Protocol: newline-delimited JSON on stdin -> newline-delimited JSON on stdout.
 * Logs/warnings go to stderr so stdout stays strictly machine-readable JSON.
 */

import readline from 'node:readline';
import { createRequire } from 'node:module';
import path from 'node:path';

const require = createRequire(import.meta.url);

// Resolve globally installed @autorag/librarian package cleanly on Windows/POSIX
function loadLibrarian() {
  const candidates = [];
  if (process.env.AUTORAG_LIBRARIAN_PATH) {
    candidates.push(process.env.AUTORAG_LIBRARIAN_PATH);
  }
  if (process.env.APPDATA) {
    candidates.push(
      path.join(process.env.APPDATA, 'npm', 'node_modules', '@autorag', 'librarian', 'dist', 'index.js')
    );
  }
  candidates.push('@autorag/librarian');

  let lastErr;
  for (const modPath of candidates) {
    try {
      return require(modPath);
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr || new Error('Unable to load @autorag/librarian');
}

const configPath = process.env.AUTORAG_CONFIG || '';
const lib = loadLibrarian();
const lite = lib.createAutoRAGLite({
  flags: configPath ? { config: configPath } : {},
  env: process.env,
  cwd: process.cwd(),
  readOnly: false,
});

// Signal readiness to parent Python process
process.stdout.write(JSON.stringify({ ready: true }) + '\n');

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

rl.on('line', async (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;
  let req;
  try {
    req = JSON.parse(trimmed);
  } catch (err) {
    process.stdout.write(JSON.stringify({ id: null, ok: false, error: 'invalid_json' }) + '\n');
    return;
  }

  const { id, op, params = {} } = req;
  try {
    if (op === 'status') {
      const data = await lite.status();
      process.stdout.write(JSON.stringify({ id, ok: true, data }) + '\n');
    } else if (op === 'retrieve') {
      const data = await lite.retrieve(String(params.query || ''), {
        topK: Number(params.topK || 10),
      });
      process.stdout.write(JSON.stringify({ id, ok: true, data }) + '\n');
    } else if (op === 'refresh') {
      const data = await lite.refresh(Boolean(params.force));
      process.stdout.write(JSON.stringify({ id, ok: true, data }) + '\n');
    } else if (op === 'report') {
      const data = lite.recordReport(String(params.query || ''), params.details || {});
      process.stdout.write(JSON.stringify({ id, ok: true, data }) + '\n');
    } else if (op === 'shutdown') {
      process.stdout.write(JSON.stringify({ id, ok: true, data: { shutdown: true } }) + '\n');
      process.exit(0);
    } else {
      process.stdout.write(JSON.stringify({ id, ok: false, error: `unknown_op:${op}` }) + '\n');
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    process.stdout.write(JSON.stringify({ id, ok: false, error: msg }) + '\n');
  }
});

rl.on('close', () => {
  process.exit(0);
});
