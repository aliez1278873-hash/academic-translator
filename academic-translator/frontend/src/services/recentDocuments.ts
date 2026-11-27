import { createStore, delMany, get, promisifyRequest } from 'idb-keyval';

export interface RecentDocument {
  documentId: string;
  name: string;
  pageCount: number;
  openedAt: number;
}

const store = createStore('academic-reader-library', 'documents');
export const libraryChanged = 'academic-reader-library-changed';
const metaKey = (id: string) => 'meta:' + id;
const fileKey = (id: string) => 'pdf:' + id;

export async function identifyDocument(buffer: ArrayBuffer, fingerprint: string): Promise<string> {
  if (!globalThis.crypto?.subtle) return `pdf:${fingerprint}:${buffer.byteLength}`;
  const digest = await crypto.subtle.digest('SHA-256', buffer);
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
}

export async function listRecentDocuments(): Promise<RecentDocument[]> {
  const documents = await store('readonly', objectStore =>
    promisifyRequest<RecentDocument[]>(objectStore.getAll(IDBKeyRange.bound('meta:', 'meta:\uffff'))));
  return documents.sort((a, b) => b.openedAt - a.openedAt || a.name.localeCompare(b.name));
}

export async function rememberDocument(entry: RecentDocument, bytes: ArrayBuffer): Promise<void> {
  // Store the encrypted/original bytes and metadata together. Never persist a PDF password.
  await store('readwrite', objectStore => {
    const id = fileKey(entry.documentId);
    const lookup = objectStore.getKey(id);
    lookup.onsuccess = () => {
      if (lookup.result === undefined) objectStore.put(new Blob([bytes], { type: 'application/pdf' }), id);
      objectStore.put(entry, metaKey(entry.documentId));
    };
    return promisifyRequest(objectStore.transaction);
  });
  window.dispatchEvent(new Event(libraryChanged));
}

export async function readRecentDocument(entry: RecentDocument): Promise<File> {
  const blob = await get<Blob>(fileKey(entry.documentId), store);
  if (!blob) throw new Error('这份文献的本地副本已不可用，请重新打开原 PDF。');
  return new File([blob], entry.name, { type: 'application/pdf' });
}

export async function removeRecentDocument(id: string): Promise<void> {
  await delMany([metaKey(id), fileKey(id)], store);
  window.dispatchEvent(new Event(libraryChanged));
}
