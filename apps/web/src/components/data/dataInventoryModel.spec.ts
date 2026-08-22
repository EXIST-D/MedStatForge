import { describe, expect, it } from 'vitest'
import type { DatasetProfileSummary } from '@/types/workspace'
import { datasetInventoryDetails, datasetInventoryType, nextExpandedDatasetId } from './dataInventoryModel'

const profile: DatasetProfileSummary = {
  rows: 560,
  columns: 25,
  source_format: 'csv',
  source_name: '症状发生率',
  variables: [
    { name: 'symptom_01', missing_n: 0, missing_pct: 0 },
    { name: 'symptom_02', missing_n: 4, missing_pct: 0.7 },
  ],
}

describe('data inventory list model', () => {
  it('uses the normalized source format as the compact list type', () => {
    expect(datasetInventoryType(profile)).toBe('CSV')
  })

  it('returns only safe aggregate details after a row is expanded', () => {
    expect(datasetInventoryDetails(profile)).toEqual([
      { label: '记录数', value: '560' },
      { label: '字段数', value: '25' },
      { label: '已盘点变量', value: '2' },
      { label: '状态', value: '已完成盘点' },
      { label: '数据表', value: '症状发生率' },
    ])
  })

  it('opens one row on click and closes the same row on a second click', () => {
    expect(nextExpandedDatasetId('', 'dataset-a')).toBe('dataset-a')
    expect(nextExpandedDatasetId('dataset-a', 'dataset-a')).toBe('')
    expect(nextExpandedDatasetId('dataset-a', 'dataset-b')).toBe('dataset-b')
  })
})
