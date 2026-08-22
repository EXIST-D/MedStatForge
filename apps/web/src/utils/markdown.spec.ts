import { describe, expect, it } from 'vitest'
import { normalizeEvidenceExcerpt } from './evidence'
import { parseMarkdown } from './markdown'

describe('research answer rendering', () => {
  it('renders a GFM evidence table and keeps citations interactive', () => {
    const html = parseMarkdown([
      '## 参考文献来源汇总',
      '',
      '| 方法 | 章节 | 页码 |',
      '| --- | --- | --- |',
      '| 网络分析 [7, 8] | 结果 2.4 | 第 2 页 |',
    ].join('\n'), 3)

    expect(html).toContain('<table>')
    expect(html).toContain('<thead>')
    expect(html).toContain('<tbody>')
    expect(html).toContain('data-message-index="3"')
    expect(html).toContain('data-chunk-index="7"')
  })

  it('collapses line-fragmented PDF text into a readable evidence excerpt', () => {
    expect(normalizeEvidenceExcerpt('Chin J Nurs\n,\nOctober\n20\n25\n,\nVol\n. 60\n\nNo. 19')).toBe(
      'Chin J Nurs, October 20 25, Vol. 60 No. 19',
    )
  })

  it('rejoins Chinese characters that were split by PDF layout extraction', () => {
    expect(normalizeEvidenceExcerpt('中文 护理 杂志\n论 著\n研 究')).toBe('中文护理杂志论著研究')
  })
})
