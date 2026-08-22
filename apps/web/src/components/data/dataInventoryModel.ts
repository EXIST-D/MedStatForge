import type { DatasetProfileSummary } from '@/types/workspace'

export type DatasetInventoryDetail = { label: string; value: string }

/**
 * The inventory deliberately shows only aggregate facts.  This helper keeps
 * row-level data out of the default list and out of the expanded disclosure.
 */
export function datasetInventoryDetails(profile: DatasetProfileSummary): DatasetInventoryDetail[] {
  const details: DatasetInventoryDetail[] = [
    { label: '记录数', value: String(profile.rows) },
    { label: '字段数', value: String(profile.columns) },
    { label: '已盘点变量', value: String(profile.variables?.length || 0) },
    { label: '状态', value: '已完成盘点' },
  ]
  if (profile.source_name) details.push({ label: '数据表', value: profile.source_name })
  return details
}

export function datasetInventoryType(profile: DatasetProfileSummary): string {
  return String(profile.source_format || 'csv').toUpperCase()
}

export function nextExpandedDatasetId(currentId: string, datasetId: string): string {
  return currentId === datasetId ? '' : datasetId
}
