/** Small dependency-free Markdown renderer for the SuperMew message contract.
 * It deliberately keeps source citations as DOM elements so they can open the
 * corresponding evidence card instead of becoming inert plain text. */
export function escapeHtml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

export function parseMarkdown(text: string, messageIndex: number): string {
  const lines = escapeHtml(text || '').split('\n')
  let listOpen = false
  const closeList = () => { const value = listOpen ? '</ul>' : ''; listOpen = false; return value }
  const output: string[] = []
  for (const raw of lines) {
    const line = raw.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`(.+?)`/g, '<code>$1</code>')
    if (/^\s*[-*]\s+/.test(line)) {
      if (!listOpen) { output.push('<ul>'); listOpen = true }
      output.push(`<li>${cite(line.replace(/^\s*[-*]\s+/, ''), messageIndex)}</li>`)
    } else if (/^#{1,3}\s+/.test(line)) {
      output.push(closeList() + `<h3>${cite(line.replace(/^#{1,3}\s+/, ''), messageIndex)}</h3>`)
    } else if (!line.trim()) {
      output.push(closeList())
    } else {
      output.push(closeList() + `<p>${cite(line, messageIndex)}</p>`)
    }
  }
  output.push(closeList())
  return output.join('')
}

function cite(value: string, messageIndex: number): string {
  return value.replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, (_match, references) => references.split(',').map((value: string) => {
    const index = Number(value.trim())
    return `<sup class="cite-ref" data-message-index="${messageIndex}" data-chunk-index="${index}">[${index}]</sup>`
  }).join(''))
}
