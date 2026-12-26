import { createSHA256, IHasher } from 'hash-wasm';

const DEFAULT_CHUNK_SIZE = 2 * 1024 * 1024; // 2 MB chunks
const EMPTY_SHA256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';

// Main-thread fallback pool (used when progress callbacks are requested or Workers are unavailable)
const hasherPool: IHasher[] = [];

// Dedicated off-main-thread Web Worker pool for streaming SHA-256 hashing
interface PendingJob {
  resolve: (hex: string) => void;
  reject: (err: Error) => void;
}
const workerPool: Worker[] = [];
const pendingJobs = new Map<number, PendingJob>();
let nextJobId = 1;
let roundRobinIdx = 0;
let workerDisabled = false;

function getWorker(): Worker | null {
  if (workerDisabled || typeof Worker === 'undefined') return null;
  const maxWorkers = Math.min(4, Math.max(1, (navigator.hardwareConcurrency || 2)));
  if (workerPool.length < maxWorkers) {
    try {
      const w = new Worker(new URL('./hashWorker.ts', import.meta.url), { type: 'module' });
      w.onmessage = (event: MessageEvent<{ id: number; hex?: string; error?: string }>) => {
        const job = pendingJobs.get(event.data.id);
        if (!job) return;
        pendingJobs.delete(event.data.id);
        if (event.data.error || !event.data.hex) {
          job.reject(new Error(event.data.error || 'Worker SHA-256 failed'));
        } else {
          job.resolve(event.data.hex);
        }
      };
      w.onerror = () => {
        workerDisabled = true;
        // Reject pending jobs on this worker so callers fall back cleanly to main thread
        for (const [id, job] of pendingJobs.entries()) {
          pendingJobs.delete(id);
          job.reject(new Error('Web Worker error'));
        }
      };
      workerPool.push(w);
    } catch {
      workerDisabled = true;
      return null;
    }
  }
  const chosen = workerPool[roundRobinIdx % workerPool.length];
  roundRobinIdx = (roundRobinIdx + 1) % workerPool.length;
  return chosen;
}

async function computeViaWorker(file: File, chunkSize: number): Promise<string> {
  const worker = getWorker();
  if (!worker) throw new Error('Web Worker unavailable');
  const id = nextJobId++;
  return new Promise<string>((resolve, reject) => {
    pendingJobs.set(id, { resolve, reject });
    worker.postMessage({ id, file, chunkSize });
  });
}

async function acquireHasher(): Promise<IHasher> {
  const existing = hasherPool.pop();
  if (existing) return existing;
  return createSHA256();
}

function releaseHasher(hasher: IHasher): void {
  hasherPool.push(hasher);
}

/**
 * Computes SHA-256 hash in streaming chunks using off-main-thread Web Workers
 * when available, with automatic fallback to main-thread WASM/Web Crypto.
 */
export async function computeFileSHA256(
  file: File,
  chunkSize = DEFAULT_CHUNK_SIZE,
  onProgress?: (bytesProcessed: number, totalBytes: number) => void
): Promise<string> {
  if (!onProgress && typeof Worker !== 'undefined' && !workerDisabled) {
    try {
      return await computeViaWorker(file, chunkSize);
    } catch {
      // Seamless fallback to main-thread streaming WASM below
    }
  }

  const hasher = await acquireHasher();
  try {
    hasher.init();
    const fileSize = file.size;

    if (typeof file.stream === 'function') {
      const reader = file.stream().getReader();
      let bytesRead = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value && value.byteLength > 0) {
          hasher.update(value);
          bytesRead += value.byteLength;
          if (onProgress) onProgress(bytesRead, fileSize);
        }
      }
      const hex = hasher.digest('hex');
      if (fileSize > 0 && (hex === EMPTY_SHA256 || bytesRead === 0)) {
        throw new Error('Stream returned 0 bytes for non-empty file');
      }
      return hex;
    }

    let offset = 0;
    while (offset < fileSize) {
      const buffer = await file.slice(offset, offset + chunkSize).arrayBuffer();
      hasher.update(new Uint8Array(buffer));
      offset += buffer.byteLength;
      if (onProgress) onProgress(offset, fileSize);
    }

    const hex = hasher.digest('hex');
    if (fileSize > 0 && hex === EMPTY_SHA256) {
      throw new Error('Slice hashing produced empty SHA-256 for non-empty file');
    }
    return hex;
  } catch (err) {
    if (file.size <= 100 * 1024 * 1024 && window.crypto?.subtle) {
      const buffer = await file.arrayBuffer();
      const digest = await window.crypto.subtle.digest('SHA-256', buffer);
      return Array.from(new Uint8Array(digest))
        .map(b => b.toString(16).padStart(2, '0'))
        .join('');
    }
    throw new Error(`Failed to compute SHA-256 hash for ${file.name}: ${(err as Error).message}`);
  } finally {
    releaseHasher(hasher);
  }
}
