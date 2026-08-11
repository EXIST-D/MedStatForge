<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

type Project = { id: string; name: string }
type Resource = { id: string; name: string; resource_type: string; created_at: string }
type Dataset = { id: string; name: string; profile: { rows: number; columns: number } }
type Plan = { id: string; research_question: string; status: string; dataset_id?: string }
type Run = { id: string; status: string; message: string; job_type: string; artifacts?: {path:string}[] }
const api = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
const projects = ref<Project[]>([]); const selected = ref<Project | null>(null)
const resources = ref<Resource[]>([]); const datasets = ref<Dataset[]>([]); const plans = ref<Plan[]>([])
const active = ref<'assistant'|'knowledge'|'data'|'plan'|'runs'>('assistant')
const notice = ref(''); const search = ref(''); const evidence = ref<{results:any[], retrieval_mode:string} | null>(null)
const projectName = ref(''); const researchQuestion = ref(''); const selectedDataset = ref(''); const latestRun = ref<Run | null>(null)

async function request(path: string, init?: RequestInit) { const r = await fetch(`${api}${path}`, {headers: {'Content-Type':'application/json', ...(init?.headers||{})}, ...init}); const data = await r.json(); if (!r.ok) throw new Error(data.detail || '请求失败'); return data }
async function loadProjects() { projects.value = (await request('/api/projects')).projects; if (!selected.value && projects.value[0]) await selectProject(projects.value[0]) }
async function selectProject(project: Project) { selected.value = project; [resources.value, datasets.value, plans.value] = await Promise.all([request(`/api/projects/${project.id}/resources`).then(x=>x.resources),request(`/api/projects/${project.id}/datasets`).then(x=>x.datasets),request(`/api/projects/${project.id}/plans`).then(x=>x.plans)]); evidence.value=null }
async function createProject() { if (!projectName.value.trim()) return; const p=await request('/api/projects',{method:'POST',body:JSON.stringify({name:projectName.value})}); projectName.value=''; await loadProjects(); await selectProject(p); notice.value='研究项目已创建。' }
async function uploadKnowledge(event: Event) { const file=(event.target as HTMLInputElement).files?.[0]; if(!file || !selected.value) return; const form=new FormData(); form.append('file',file); const r=await fetch(`${api}/api/projects/${selected.value.id}/resources/upload?resource_type=paper`,{method:'POST',body:form}); const data=await r.json(); if(!r.ok) throw new Error(data.detail); await selectProject(selected.value); notice.value=`已入库 ${data.name}，生成 ${data.chunk_count} 个章节块。` }
async function uploadData(event: Event) { const file=(event.target as HTMLInputElement).files?.[0]; if(!file || !selected.value) return; const content=await file.text(); await request(`/api/projects/${selected.value.id}/datasets/csv`,{method:'POST',body:JSON.stringify({name:file.name,content})}); await selectProject(selected.value); notice.value='数据已私有保存；只展示聚合盘点。' }
async function searchKnowledge() { if (!selected.value || !search.value.trim()) return; evidence.value=await request(`/api/projects/${selected.value.id}/knowledge/search?q=${encodeURIComponent(search.value)}`) }
async function createPlan() { if(!selected.value || !researchQuestion.value.trim()) return; const plan=await request(`/api/projects/${selected.value.id}/plans`,{method:'POST',body:JSON.stringify({research_question:researchQuestion.value,dataset_id:selectedDataset.value||null})}); researchQuestion.value=''; await selectProject(selected.value); notice.value=`方案草案 ${plan.id.slice(0,8)} 已创建。` }
async function recommend(plan: Plan) { const run=await request(`/api/plans/${plan.id}/recommend`,{method:'POST'}); latestRun.value=run; notice.value='已提交只读盘点与方法建议任务。' }
async function confirmAndRun(plan: Plan) { await request(`/api/plans/${plan.id}/confirm`,{method:'POST',body:JSON.stringify({confirmed_by:'local-researcher'})}); latestRun.value=await request(`/api/plans/${plan.id}/runs`,{method:'POST'}); await selectProject(selected.value!); notice.value='方案已确认，执行任务已进入队列。' }
const context = computed(()=> selected.value ? `${selected.value.name} · 私有工作区` : '尚未选择项目')
onMounted(loadProjects)
</script>

<template>
  <main class="shell">
    <aside><div class="brand"><span>MSF</span><div><strong>MedStatForge</strong><small>MED · STAT · FORGE</small></div></div>
      <p class="sidebar-label">研究档案</p><button v-for="p in projects" :key="p.id" class="project" :class="{selected:p.id===selected?.id}" @click="selectProject(p)">{{p.name}}</button>
      <form @submit.prevent="createProject"><input v-model="projectName" aria-label="新项目名称" placeholder="新研究项目"/><button class="text-button">＋ 建立档案</button></form>
      <nav><button v-for="item in [['assistant','研究助手'],['knowledge','知识库'],['data','数据盘点'],['plan','分析方案'],['runs','运行结果']]" :key="item[0]" :class="{active:active===item[0]}" @click="active=item[0] as any">{{item[1]}}</button></nav>
    </aside>
    <section class="workspace"><header><div><p class="eyebrow">PRIVATE RESEARCH WORKBENCH</p><h1>{{active==='assistant' ? '研究助手' : active==='knowledge' ? '知识库' : active==='data' ? '数据盘点' : active==='plan' ? '分析方案' : '运行结果'}}</h1><p>{{context}}</p></div><div class="badge">本地私有 · 审阅优先</div></header>
      <p v-if="notice" class="notice">{{notice}}</p>
      <section v-if="!selected" class="empty"><h2>先建立一个研究档案</h2><p>文献、代码、量表说明、数据和分析运行均被限制在项目边界内。</p></section>
      <template v-else>
        <section v-if="active==='assistant'" class="two-col"><article class="panel lead"><p class="eyebrow">NATURAL LANGUAGE → EVIDENCE → PLAN</p><h2>把研究问题锻造成可执行的分析</h2><textarea v-model="researchQuestion" placeholder="例如：请探索年龄、吸烟与术后并发症的关联；先给出可审阅的统计方案。"></textarea><label>关联数据集<select v-model="selectedDataset"><option value="">暂不指定</option><option v-for="d in datasets" :key="d.id" :value="d.id">{{d.name}} · {{d.profile.rows}} 行</option></select></label><button class="primary" @click="createPlan">创建可审阅方案</button></article><article class="panel"><p class="eyebrow">EVIDENCE SEARCH</p><h2>从私有知识库取证</h2><div class="search"><input v-model="search" @keyup.enter="searchKnowledge" placeholder="检索 statistical method…"/><button @click="searchKnowledge">检索</button></div><p v-if="evidence" class="muted">{{evidence.retrieval_mode === 'hybrid' ? 'Milvus + BM25 混合检索' : '词法降级检索（Milvus 未就绪）'}}</p><div v-for="hit in evidence?.results.slice(0,3)" :key="hit.chunk_id" class="evidence"><b>{{hit.resource_name}}</b><small>{{hit.citation.section}} · score {{hit.score.toFixed(3)}}</small><p>{{hit.excerpt}}</p></div></article></section>
        <section v-else-if="active==='knowledge'" class="panel"><div class="split"><div><p class="eyebrow">PRIVATE KNOWLEDGE</p><h2>文献、量表、代码与规范</h2></div><label class="upload">上传资源<input type="file" accept=".pdf,.docx,.xlsx,.txt,.md,.csv,.py,.r" @change="uploadKnowledge"/></label></div><div class="resource-grid"><article v-for="r in resources" :key="r.id" class="resource"><span>{{r.resource_type}}</span><h3>{{r.name}}</h3><p>已持久化 · 可章节检索 · 可生成 MethodProfile</p></article><p v-if="!resources.length" class="muted">尚未上传资源。</p></div></section>
        <section v-else-if="active==='data'" class="panel"><div class="split"><div><p class="eyebrow">READ-ONLY INVENTORY</p><h2>数据盘点，不泄露患者行</h2></div><label class="upload">上传 CSV<input type="file" accept=".csv" @change="uploadData"/></label></div><article v-for="d in datasets" :key="d.id" class="dataset"><h3>{{d.name}}</h3><b>{{d.profile.rows}}</b> 行 <b>{{d.profile.columns}}</b> 列 <p>变量级缺失汇总已经保存；原始数据不进入浏览器对话上下文。</p></article></section>
        <section v-else-if="active==='plan'" class="panel"><p class="eyebrow">HUMAN-IN-THE-LOOP GATE</p><h2>审阅与确认分析方案</h2><article v-for="p in plans" :key="p.id" class="plan"><div><span :class="['status',p.status]">{{p.status}}</span><h3>{{p.research_question}}</h3><p>{{p.dataset_id ? '已关联数据集' : '尚未关联数据集'}} · 未确认时 Worker 只能盘点和提出建议。</p></div><div><button @click="recommend(p)" :disabled="!p.dataset_id">盘点并建议</button><button class="primary" @click="confirmAndRun(p)">确认并执行</button></div></article><p v-if="!plans.length" class="muted">从“研究助手”创建首个方案。</p></section>
        <section v-else class="panel"><p class="eyebrow">AUDITABLE RUNS</p><h2>异步运行与产物</h2><article v-if="latestRun" class="run"><span :class="['status',latestRun.status]">{{latestRun.status}}</span><h3>{{latestRun.job_type}} · {{latestRun.id}}</h3><p>{{latestRun.message}}</p></article><p v-else class="muted">确认方案后，Redis Worker 的状态会显示在此处。</p></section>
      </template>
    </section>
  </main>
</template>
