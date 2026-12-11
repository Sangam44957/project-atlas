export const BLACK_BOX_STATUS = {
  implemented: true,
  message: 'Edit candidate/black-box/handover.md to update the shift handover.',
};

// The dashboard and CLI read the same reviewable, version-controlled document.
async function readHandover() {
  const url = new URL('./handover.md', import.meta.url);
  if (url.protocol === 'file:') {
    const { readFile } = await import('node:fs/promises');
    return readFile(url, 'utf8');
  }
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Cannot load handover (HTTP ${response.status})`);
  return response.text();
}

export async function exportHandover() {
  try {
    const summary = await readHandover();
    return { ok: true, summary };
  } catch (error) {
    return { ok: false, summary: null, message: error.message };
  }
}

export async function listEntries() {
  const handover = await exportHandover();
  if (!handover.ok) return { ok: false, entries: [], message: handover.message };
  const entries = handover.summary.split(/^## /m).slice(1).map(section => {
    const [title, ...lines] = section.split(/\r?\n/);
    return { title, text: lines.join('\n').trim() };
  });
  return { ok: true, entries };
}

export async function queryEntries(query = '') {
  const result = await listEntries();
  if (!result.ok) return result;
  const term = (typeof query === 'string' ? query : query.text ?? '').trim().toLowerCase();
  const entries = result.entries.filter(({ title, text }) =>
    `${title}\n${text}`.toLowerCase().includes(term)
  );
  return { ok: true, entries };
}

// Changes go through the Markdown file so every correction retains its citation.
export async function saveEntry() {
  return { ok: false, message: BLACK_BOX_STATUS.message };
}
