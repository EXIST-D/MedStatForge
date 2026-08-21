export type ReviewAcknowledgements = { data_scope: boolean; methods: boolean; risks: boolean }

export type ReviewSubmissionState = {
  reviewedBy: string
  reviewPacketHash: string
  acknowledgements: ReviewAcknowledgements
  comment: string
}

export type ResultBundleLike = {
  status?: string
  sample_summary?: Record<string, unknown>
  diagnostics?: Array<Record<string, unknown>>
  warnings?: unknown[]
  tables?: unknown[]
  figures?: unknown[]
}

export function buildConfirmationPayload(state: ReviewSubmissionState) {
  if (!state.reviewedBy.trim()) throw new Error('请填写审阅人')
  if (!/^[a-f0-9]{64}$/.test(state.reviewPacketHash)) throw new Error('审阅包已失效，请刷新后重试')
  if (!state.acknowledgements.data_scope || !state.acknowledgements.methods || !state.acknowledgements.risks) {
    throw new Error('请完成全部审阅确认')
  }
  return {
    reviewed_by: state.reviewedBy.trim(),
    review_packet_hash: state.reviewPacketHash,
    acknowledged_sections: ['data_scope', 'methods', 'risks'],
    comment: state.comment.trim(),
  }
}

export function resultHighlights(bundle: ResultBundleLike) {
  const summary = bundle.sample_summary || {}
  const n = summary.n ?? summary.sample_size ?? summary.n_complete
  const nodes = summary.nodes
  const sample = n === undefined ? '样本量见审计结果' : `${n} 个分析单位${nodes === undefined ? '' : ` · ${nodes} 个节点`}`
  const diagnostics = bundle.diagnostics || []
  const passing = diagnostics.filter((item) => ['pass', 'passed', 'completed'].includes(String(item.status).toLowerCase())).length
  return {
    sample,
    diagnostics: diagnostics.length ? `${passing} 项诊断通过` : '未提供结构化诊断',
    deliverables: `${(bundle.figures || []).length} 张图 · ${(bundle.tables || []).length} 张表`,
    warningCount: (bundle.warnings || []).length,
  }
}

export function artifactLabel(path: string) {
  return path.split('/').at(-1) || path
}

export function humanBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
