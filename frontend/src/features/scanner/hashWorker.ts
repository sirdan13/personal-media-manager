/// <reference lib="webworker" />
import { createSHA256, IHasher } from 'hash-wasm';

const DEFAULT_CHUNK_SIZE = 2 * 1024 * 1024;
const EMPTY_SHA256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';

let hasherPromise: Promise<IHasher> | null = null;

function getHasher(): Promise<IHasher> {
  if (!hasherPromise) {
    hasherPromise = createSHA256();
  }
  return hasherPromise;
}

self.onmessage = async (event: MessageEvent<{ id: number; file: File; chunkSize?: number }>) => {
  const { id, file, chunkSize = DEFAULT_CHUNK_SIZE } = event.data;
  try {
    const hasher = await getHasher();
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
        }
      }
      const hex = hasher.digest('hex');
      if (fileSize > 0 && (hex === EMPTY_SHA256 || bytesRead === 0)) {
        throw new Error('Stream returned 0 bytes for non-empty file');
      }
      self.postMessage({ id, hex });
      return;
    }

    let offset = 0;
    while (offset < fileSize) {
      const buffer = await file.slice(offset, offset + chunkSize).arrayBuffer();
      hasher.update(new Uint8Array(buffer));
      offset += buffer.byteLength;
    }
    const hex = hasher.digest('hex');
    if (fileSize > 0 && hex === EMPTY_SHA256) {
      throw new Error('Slice hashing produced empty SHA-256 for non-empty file');
    }
    self.postMessage({ id, hex });
  } catch (err) {
    self.postMessage({ id, error: (err as Error).message || 'Worker hashing error' });
  }
};
