import type { Dataset, DatasetFolder } from '@/types/workspace'

export type DatasetFolderGroup = { id: string; name: string; datasetIds: string[] }

/**
 * A folder is only a project-local organizing label.  Unknown labels are
 * intentionally rendered as unclassified instead of hiding a dataset.
 */
export function datasetFolderGroups(folders: DatasetFolder[], datasets: Dataset[]): DatasetFolderGroup[] {
  const knownFolderIds = new Set(folders.map((folder) => folder.id))
  const groups: DatasetFolderGroup[] = [
    { id: '', name: '未分类', datasetIds: [] },
    ...folders.map((folder) => ({ id: folder.id, name: folder.name, datasetIds: [] })),
  ]
  const byId = new Map(groups.map((group) => [group.id, group]))
  for (const dataset of datasets) {
    const folderId = dataset.folder_id && knownFolderIds.has(dataset.folder_id) ? dataset.folder_id : ''
    byId.get(folderId)?.datasetIds.push(dataset.id)
  }
  return groups
}
