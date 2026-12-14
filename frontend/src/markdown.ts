import MarkdownIt from 'markdown-it'
import DOMPurify from 'dompurify'
import hljs from 'highlight.js/lib/core'
import cpp from 'highlight.js/lib/languages/cpp'
import glsl from 'highlight.js/lib/languages/glsl'
import python from 'highlight.js/lib/languages/python'
import json from 'highlight.js/lib/languages/json'
import bash from 'highlight.js/lib/languages/bash'

for (const [name, language] of Object.entries({ cpp, glsl, python, json, bash })) {
  hljs.registerLanguage(name, language)
}
hljs.registerAliases(['c', 'c++'], { languageName: 'cpp' })

const md = new MarkdownIt({
  html: false, linkify: false, breaks: false,
  highlight(code, lang) {
    return lang && hljs.getLanguage(lang) ? hljs.highlight(code, { language: lang }).value : ''
  },
})
md.renderer.rules.text = (tokens, idx) => md.utils.escapeHtml(tokens[idx].content)
  .replace(/\[(\d+)\]/g, (_, n) => `<button class="citation" data-citation="${n}" aria-label="查看引用 ${n}">${n}</button>`)
const linkOpen = md.renderer.rules.link_open || ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options))
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer')
  return linkOpen(tokens, idx, options, env, self)
}

export function renderMarkdown(text: string): string {
  return DOMPurify.sanitize(md.render(text), { ADD_ATTR: ['target', 'data-citation'], ADD_TAGS: ['button'] })
}
