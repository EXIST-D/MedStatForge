import { describe, expect, it } from 'vitest'
import { buildConfirmationPayload, resultHighlights } from './deliveryModel'

describe('research delivery view model', () => {
  it('requires every formal review acknowledgement before building a confirmation payload', () => {
    expect(() => buildConfirmationPayload({
      reviewedBy: 'local-researcher', reviewPacketHash: 'a'.repeat(64),
      acknowledgements: { data_scope: true, methods: true, risks: false }, comment: '',
    })).toThrow('请完成全部审阅确认')

    expect(buildConfirmationPayload({
      reviewedBy: 'local-researcher', reviewPacketHash: 'a'.repeat(64),
      acknowledgements: { data_scope: true, methods: true, risks: true }, comment: '已审阅',
    })).toEqual(expect.objectContaining({
      reviewed_by: 'local-researcher',
      acknowledged_sections: ['data_scope', 'methods', 'risks'],
    }))
  })

  it('turns a validated result bundle into concise, source-bound highlights', () => {
    const highlights = resultHighlights({
      status: 'completed', sample_summary: { n: 560, nodes: 14 },
      diagnostics: [{ diagnostic: 'Bootstrap成功比例', value: 1, status: 'pass' }],
      warnings: [], tables: ['30_网络分析/02_中心性.xlsx'], figures: ['30_网络分析/01_网络图.png'],
    })

    expect(highlights).toEqual(expect.objectContaining({
      sample: '560 个分析单位 · 14 个节点',
      diagnostics: '1 项诊断通过',
      deliverables: '1 张图 · 1 张表',
    }))
  })
})
