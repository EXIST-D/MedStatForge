/**
 * PDF/DOCX extractors often preserve a visual line break for every token in a
 * bibliography or a narrow two-column passage. The full source remains in
 * the knowledge base; this is deliberately a compact, readable preview.
 */
export function normalizeEvidenceExcerpt(value: unknown, maxLength = 520): string {
  if (typeof value !== 'string') return ''

  const normalized = value
    .normalize('NFC')
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, '')
    .replace(/[\u200B-\u200D\uFEFF]/g, '')
    .replace(/\s+/g, ' ')
    .replace(/\s+([,.;:!?%，。；：、）\]}])/g, '$1')
    .replace(/([（\[{])\s+/g, '$1')
    .replace(/([\u3400-\u9FFF])\s+(?=[\u3400-\u9FFF])/g, '$1')
    .trim()

  if (normalized.length <= maxLength) return normalized
  return `${normalized.slice(0, Math.max(0, maxLength - 1)).trimEnd()}…`
}

export function sourcePosition(source: { file_type?: string; filename?: string; page_number?: number }): string {
  if (!source.page_number) return ''
  const xml = /^n?xml$/i.test(source.file_type || '') || /\.n?xml$/i.test(source.filename || '')
  return '第 ' + source.page_number + (xml ? ' 节 · ' : ' 页 · ')
}
