import type { AppIconName } from './icons'
import type { View } from '@/types/workspace'

export const pages = {
  assistant: { title: '研究助手', icon: 'assistant' },
  knowledge: { title: '知识库', icon: 'knowledge' },
  data: { title: '数据盘点', icon: 'data' },
  memory: { title: '记忆库', icon: 'memory' },
  plan: { title: '统计方案', icon: 'plan' },
  runs: { title: '运行与审阅', icon: 'runs' },
  results: { title: '结果与交付', icon: 'interpretation' },
  trash: { title: '回收站', icon: 'trash' },
} as const satisfies Record<View, { title: string; icon: AppIconName }>

export const navigation: { label: string; items: View[] }[] = [
  { label: '研究空间', items: ['assistant', 'knowledge', 'data', 'memory'] },
  { label: '统计分析', items: ['plan', 'runs', 'results'] },
]
