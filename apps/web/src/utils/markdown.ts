import MarkdownIt from 'markdown-it'

/**
 * The answer renderer accepts model-produced CommonMark/GFM, but never model
 * HTML. Citation references are converted from text tokens only, so they stay
 * safe and remain available to the knowledge-source navigation in Vue.
 */
const markdown = new MarkdownIt({ html: false, linkify: true, typographer: false, breaks: false })

markdown.renderer.rules.text = (tokens, index, _options, env) => {
  const messageIndex = typeof env?.messageIndex === 'number' ? env.messageIndex : 0
  return cite(escapeHtml(tokens[index].content), messageIndex)
}
markdown.renderer.rules.table_open = () => '<div class="markdown-table-scroll" role="region" aria-label="Markdown 表格"><table>'
markdown.renderer.rules.table_close = () => '</table></div>'

export function escapeHtml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

export function parseMarkdown(text: string, messageIndex: number): string {
  return markdown.render(text || '', { messageIndex })
}

function cite(value: string, messageIndex: number): string {
  return value.replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, (_match, references: string) => references.split(',').map((reference) => {
    const index = Number(reference.trim())
    return `<sup class="cite-ref" data-message-index="${messageIndex}" data-chunk-index="${index}">[${index}]</sup>`
  }).join(''))
}
