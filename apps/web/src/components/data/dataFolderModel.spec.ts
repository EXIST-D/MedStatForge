import { describe, expect, it } from 'vitest'
import type { Dataset, DatasetFolder } from '@/types/workspace'
import { datasetFolderGroups } from './dataFolderModel'

const folders: DatasetFolder[] = [
  { id: 'baseline', project_id: 'project-1', name: '基线资料', dataset_count: 1 },
  { id: 'follow-up', project_id: 'project-1', name: '随访资料', dataset_count: 0 },
]

const datasets: Dataset[] = [
  { id: 'a', name: 'baseline.csv', folder_id: 'baseline', profile: { rows: 10, columns: 3 } },
  { id: 'b', name: 'unclassified.csv', folder_id: null, profile: { rows: 8, columns: 2 } },
]

describe('dataset folder groups', () => {
  it('keeps every project dataset in exactly one visible drop destination', () => {
    expect(datasetFolderGroups(folders, datasets)).toEqual([
      { id: '', name: '未分类', datasetIds: ['b'] },
      { id: 'baseline', name: '基线资料', datasetIds: ['a'] },
      { id: 'follow-up', name: '随访资料', datasetIds: [] },
    ])
  })

  it('treats a deleted or unknown folder reference as unclassified', () => {
    const orphaned: Dataset[] = [{ id: 'orphan', name: 'orphan.csv', folder_id: 'gone', profile: { rows: 1, columns: 1 } }]
    expect(datasetFolderGroups(folders, orphaned)[0].datasetIds).toEqual(['orphan'])
  })
})
