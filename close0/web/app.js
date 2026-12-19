const $=s=>document.querySelector(s), content=$('#content'), modal=$('#modal')
const icons={
 home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 flag:'M12 8v5m0 3v.2M10.25 4.5 2.5 18A2 2 0 0 0 4 21h16a2 2 0 0 0 1.5-3L13.75 4.5a2 2 0 0 0-3.5 0Z',
 search:'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0M15.5 15.5 21 21',
 shield:'M12 3 4 6v6q1 6 8 9 7-3 8-9V6z M9 12l2 2 4-5',
 proof:'M5 3h10l4 4v14H5z M14 3v5h5 M9 12h6m-6 4h5',
 lock:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 15v2',
 calendar:'M4 5h16v16H4z M8 3v4 M16 3v4 M4 10h16',
 check:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M8 12l3 3 5-6',
 right:'M9 6l6 6-6 6',arrow:'M4 12h16m-6-6 6 6-6 6',back:'M20 12H4m6-6-6 6 6 6',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
 db:'M3 6c0-5 18-5 18 0s-18 5-18 0v12c0 5 18 5 18 0V6M3 12c0 5 18 5 18 0',
 play:'M6 4v16l13-8z',download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 close:'M5 5l14 14M19 5 5 19',refresh:'M19 10a8 8 0 1 0-1 7M20 4v6h-6',
}
const ico=(key,n=17)=>'<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" width="'+n+'" height="'+n+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[key]+'"/></svg>'
const esc=v=>String(v??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]))
const num=n=>Number(n).toLocaleString('en-IN')
const cash=(p,exact=false)=>p==null?'—':(p<0?'−':'')+'₹'+(Math.abs(p)/100).toLocaleString('en-IN',{minimumFractionDigits:exact?2:0,maximumFractionDigits:exact?2:0})
const pct=(a,b)=>b?(a*100/b).toFixed(1)+'%':'0%'
const date=(d,opts={day:'numeric',month:'short',year:'numeric'})=>d?new Date((d.length===7?d+'-01':d)+'T12:00:00').toLocaleDateString('en-GB',opts):'—'
const labels={CLOSED:'Closed',PENDING:'Pending',EXCEPTION:'Exceptions',NOT_COVERED:'Not covered'}
const providers={payu:'PayU',pinelab:'Pine Labs',razorpay_pos:'Razorpay POS',offlinecash:'Store cash',storecash:'Franchise cash',franchisecredit:'Franchise credit',cod:'Cash on delivery',medibuddy:'MediBuddy',visionsure:'Vision Sure',visithealth:'Visit Health',sc:'Store credit',payzero:'Zero value',cred:'CRED',phonepe:'PhonePe',easebuzz:'Easebuzz',razorpay:'Razorpay',plural:'Plural'}
const provider=p=>providers[p]||esc(p), badge=s=>`<span class="badge ${s}">${labels[s]||esc(s)}</span>`
const navs=[['home','Close'],['flag','Exceptions'],['search','Trace an order'],['shield','Attack it'],['proof','Proof']]
let env,S,period,mode='Month',page=0,selectedStatus='EXCEPTION',reason='',route='',offset=0,oid='',backPage=0,timer,draw=0
let historical=false,tests=[],running=false,lastRun='',sources=[]
const activeMonth=()=>period.slice(0,7)
const cutoff=()=>historical?S.history[activeMonth()].asof:S.asof
const historyNote=()=> 'Read-only · '+date(activeMonth(),{month:'long'})+' sales reconstructed from evidence dated through '+date(cutoff())+'.'
const keys=['sales','closed','pending','exceptions','uncovered'],titles=['Total sales','Closed','Pending','Exceptions','Not covered']
const dot=k=>`<i class="dot" style="background:var(--${k})"></i>`
const button=(act,title,cls='',attr='')=>`<button class="${cls}" data-act="${act}" ${attr}>${title}</button>`
const attr=v=>`data-val="${esc(v)}"`
const link=(a,l,v='')=>button(a,l,'link',attr(v))
const panel=(title,body,right='')=>`<article class="panel"><div class="between panelhead"><h2>${title}</h2>${right}</div>${body}</article>`
const table=(head,rows)=>`<div class="tablebox"><table><thead><tr>${head.map(x=>`<th class="${x.startsWith('>')?'right':''}">${x.replace(/^>/,'')}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`
const title=(name,sub='',tools='',extra='')=>`<div class="title"><div><div class="row"><h1>${name}</h1>${extra}</div>${sub?`<p class="sub">${sub}</p>`:''}</div><div class="tools">${tools}</div></div>`
const select=(id,options,value,cls='')=>`<select aria-label="${id}" id="${id}" class="${cls}">${options.map(([v,l])=>`<option value="${esc(v)}" ${value===v?'selected':''}>${esc(l)}</option>`).join('')}</select>`
async function api(name,args={},post=false){
 if(historical&&['overview','queue','examples','order','action'].includes(name))args={...args,view:'month-end',period}
 let res=await fetch('/api/'+name+(post?'':'?'+new URLSearchParams(args)),post?{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':env.token},body:JSON.stringify({...args,run:S.run})}:{})
 let data=await res.json()
 if(!res.ok)throw Error(data.error||'Request failed')
 return data
}
function toast(msg){clearTimeout(timer);$('#toast').textContent=msg;timer=setTimeout(()=>$('#toast').textContent='',5000)}
function picker(){
 let months=[...new Set(env.days.map(x=>x.day.slice(0,7)))].reverse()
 return `<div class="toggle">${['Day','Month'].map(m=>button('mode',m,mode===m?'on':'',attr(m))).join('')}</div><div class="picker">${ico('calendar')}${mode==='Month'?select('period',months.map(m=>[m,date(m,{month:'long',year:'numeric'})]),period):`<input aria-label="Day" id="period" type="date" value="${period}" min="${env.days[0].day}" max="${env.days.at(-1).day}">`}</div>`
}
function spark(values,key){
 if(values.length<2)return ''
 const min=Math.min(...values),range=Math.max(...values)-min||1
 const pts=values.map((v,i)=>[i*94/(values.length-1),25-(v-min)*21/range].join(',')).join(' ')
 let color=key==='sales'?'#85dec1':'var(--'+key+')'
 return `<svg class="spark" viewBox="0 0 94 29" preserveAspectRatio="none"><defs><linearGradient id="g${key}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".22"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs><polygon points="0,29 ${pts} 94,29" fill="url(#g${key})"/><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>`
}
function metrics(rows){
 let totals=Object.fromEntries([...keys,'n'].map(k=>[k,rows.reduce((s,r)=>s+r[k],0)]))
 return '<div class="metrics">'+keys.map((k,i)=>{
 let body=`<span>${dot(k)}${titles[i]}</span><strong title="${cash(totals[k],true)}">${cash(totals[k])}</strong><div class="foot"><small>${i?pct(totals[k],totals.sales)+' of sales':num(totals.n)+' orders'}</small>${spark(rows.map(r=>r[k]),k)}</div>`
 return i?button('status',body,'metric',attr(Object.keys(labels)[i-1])):`<div class="metric sales">${body}</div>`
 }).join('')+'</div>'
}
function chart(rows){
 const max=Math.max(...rows.map(x=>x.sales),1),step=10**Math.floor(Math.log10(max/4)),top=Math.ceil(max/4/step)*step*4
 const cell=690/rows.length,w=Math.min(35,cell*.68),base=214
 let svg=''
 for(let i=0;i<=4;i++){
 let y=base-i*50,val=top*i/4
 svg+=`<path d="M60 ${y}H750" stroke="#e6ebea" stroke-dasharray="${i?'3 4':'0'}"/><text x="50" y="${y+4}" text-anchor="end">${i?val>=10000000?'₹'+Number((val/10000000).toFixed(2))+'L':cash(val):'₹0'}</text>`
 }
 rows.forEach((r,i)=>{
 let x=60+(i+.5)*cell,y=base
 svg+=`<g class="bar" data-act="day" data-val="${r.day}" data-day="${r.day}" tabindex="0" aria-label="${date(r.day)} ${cash(r.sales)}"><rect x="${x-cell/2}" width="${cell}" height="218" fill="transparent"/>`
 keys.slice(1).forEach(k=>{let h=200*r[k]/top;y-=h;svg+=`<rect x="${x-w/2}" y="${y}" width="${w}" height="${Math.max(0,h)}" fill="var(--${k})" rx="1.3"/>`})
 svg+='</g>'
 if(rows.length<15||i%3===0)svg+=`<text text-anchor="middle" x="${x}" y="237">${date(r.day,{day:'2-digit',month:'short'})}</text>`
 })
 return `<article class="panel"><div class="between charthead"><h2>Daily breakdown</h2><div class="legend">${keys.slice(1).map((k,i)=>`<span>${dot(k)}${titles[i+1]}</span>`).join('')}</div></div><div class="chart"><svg viewBox="0 0 766 246">${svg}</svg><aside class="graph-tip" hidden></aside></div></article>`
}
function monthStrip(){
 const cards=Object.entries(S.history).map(([month,s])=>{
   const label=date(s.asof,{day:'numeric',month:'short'})
   return button('snapshotMonth',`<small>${label}</small><strong title="${cash(s.pending,true)}">${cash(s.pending)}</strong><small>${num(s.pending_tenders)} tenders</small>`,month===activeMonth()?'chosen':'',attr(month))
 }).join('')
 return `<div class="between"><h3>Pending at each month-end</h3>${link('historyCsv',ico('download',15)+' Compare CSV')}</div><div class="months">${cards}</div>`
}
async function overview(id){
 let rows=env.days.filter(x=>x.day.startsWith(period)),locked=env.locks.some(x=>period.startsWith(x)||x.startsWith(period))
 let data=await api('overview',{period})
 if(id!==draw)return
 let balanced=rows.every(r=>r.sales===r.closed+r.pending+r.exceptions+r.uncovered)
 let header=title(`${mode==='Month'?'Monthly':'Daily'} close`,historical?historyNote():'',picker()+(historical?'':button('lock',ico('lock')+(locked?'Locked':'Sign & lock'),'primary',locked?'disabled':'')),`<span class="badge ${balanced?'good':'bad'}">${ico('check',15)} ${balanced?'Balanced':'Review totals'}</span>`)
 let causes=`<article class="panel causes"><div class="between"><h2>${historical?'Why payments were pending':'Top exceptions'}</h2>${link('status','View all '+ico('arrow',15),historical?'PENDING':'EXCEPTION')}</div>${data.causes.slice(0,5).map(x=>button('cause',`<b>${esc(x.reason)}</b><small>${num(x.n)} tenders</small><span class="amount">${cash(x.total)} ${ico('right',14)}</span>`,'cause',attr(x.reason))).join('')||'<div class="empty">No matching tenders</div>'}</article>`
 let paths=panel('Payment routes',table(['Payment route','>Tenders','>Tender value','>Closed value','>Closed share','>Pending','>Exceptions'],data.paths.map(x=>`<tr><td>${link('route',provider(x.provider),x.provider+'|'+(historical&&x.pending?'PENDING':x.closed?'CLOSED':x.exceptions?'EXCEPTION':x.pending?'PENDING':'NOT_COVERED'))}</td><td class="right">${num(x.n)}</td><td class="right">${cash(x.total)}</td><td class="right">${cash(x.closed)}</td><td class="right"><span class="barline"><i style="width:${pct(x.closed,x.total)}"></i></span>${pct(x.closed,x.total)}</td><td class="right">${x.pending?link('route',num(x.pending),x.provider+'|PENDING'):'0'}</td><td class="right">${num(x.exceptions)}</td></tr>`).join('')),link('csv',ico('download',15)+' Export CSV'))
 content.innerHTML=header+(historical?monthStrip():'')+metrics(rows)+`<div class="split">${chart(mode==='Day'?env.days.filter(r=>r.day.startsWith(period.slice(0,7))):rows)}${causes}</div>`+paths+`<div class="sub pad">Sales use invoice totals. Routes show tender values. Balances are checked in paise before display rounding.</div>`
 document.querySelectorAll('.bar').forEach(el=>{
 let r=env.days.find(x=>x.day===el.dataset.day)
 el.onmouseenter=el.onfocus=()=>{let tip=$('.graph-tip');tip.innerHTML='<b>'+date(r.day)+'</b>'+keys.map((k,i)=>`<div>${titles[i]} <b>${cash(r[k])}</b></div>`).join('');tip.hidden=false;tip.style.top='0px';tip.style.left=Math.max(0,Math.min($('.chart').clientWidth-tip.offsetWidth,el.getBoundingClientRect().left-$('.chart').getBoundingClientRect().left+18))+'px'}
 el.onmouseleave=el.onblur=()=>$('.graph-tip').hidden=true
 el.onkeydown=e=>{if(e.key==='Enter')el.dispatchEvent(new MouseEvent('click',{bubbles:true}))}
 })
}
async function queue(id){
 let data=await api('queue',{period,status:selectedStatus,reason,provider:route,page:offset})
 if(id!==draw)return
 let listing=table(['Order','Date','Route','Reason',historical?'Expected':'Review','>Amount',''],data.items.map(t=>`<tr><td>${link('trace',esc(t.oid),t.oid)}</td><td>${date(t.day)}</td><td>${provider(t.provider)}</td><td>${esc(t.reason)}</td><td>${historical?date(t.due):`<span class="badge ${t.tier==='ASK'?'warn':''}">${esc(t.resolution||t.tier)}</span>`}</td><td class="right">${cash(t.amount,true)}</td><td>${link('trace','Inspect '+ico('right',15),t.oid)}</td></tr>`).join(''))
 content.innerHTML=title(historical?'Month-end tenders':'Exceptions',historical?historyNote():'Review tenders by value. Decisions stay in the sandbox.',picker())+
 `<div class="between pad"><div class="tabs">${Object.entries(labels).map(([k,l])=>button('status',l,selectedStatus===k?'on':'',attr(k))).join('')}</div><div class="tools">${select('reason',[['','All reasons'],...data.groups.map(x=>[x.reason,x.reason+' ('+num(x.n)+')'])],reason,'filter')}${route?button('clear',provider(route)+ico('close',14)):''}</div></div>`+
 panel(num(data.count)+' tenders',data.items.length?listing:'<div class="empty">No matching tenders</div>',`<div class="row">${button('prev',ico('back',15),'',offset?'':'disabled')}<small>Page ${offset+1} of ${Math.max(1,Math.ceil(data.count/30))}</small>${button('next',ico('arrow',15),'',(offset+1)*30>=data.count?'disabled':'')}</div>`)
}
const step=(name,detail,source='')=>`<div class="step"><h3>${esc(name)}</h3><p>${esc(detail)}</p><code>${esc(source)}</code></div>`
async function trace(id){
 let examples=await api('examples')
 let pre=title('Trace an order',historical?historyNote():'Follow each tender from the invoice to its bank evidence.',(historical?picker():'')+(backPage===1?link('back',ico('back')+' Back to queue'):''))
 pre+=`<div class="panel"><form id="lookup" class="search"><input required id="oid" aria-label="Order number" value="${esc(oid)}" placeholder="Enter an order number" autocomplete="off"><button class="primary">${ico('search')} Trace order</button></form><div class="actions"><small>Examples</small>${examples.map(x=>link('trace',esc(x.reason),x.oid)).join(' · ')}</div></div>`
 if(id!==draw)return
 content.innerHTML=pre
 if(!oid)return
 let data
 try{data=await api('order',{oid})}catch(e){if(id!==draw)return;content.innerHTML+=`<div class="notice warn">${esc(e.message)}</div>`;return}
 if(id!==draw)return
 let o=data.order
 if(!historical&&env.days.some(d=>d.day===o.day))period=mode==='Day'?o.day:o.day.slice(0,7)
 let details=`<div class="between pad"><h2>Order ${esc(o.oid)} · ${cash(o.gross,true)}</h2><div class="row">${esc(o.channel)} · ${date(o.day)} ${badge(o.status)}</div></div>`
 for(let t of data.tenders){
 let rev=t.review,mem=t.memory
 let doc=data.evidence.filter(x=>x.kind==='item'||x.kind==='OMS')
 let path=doc.map(x=>step(x.kind==='item'?'Invoice item '+x.ref:'OMS order '+o.oid,x.detail,x.file+' #'+x.line)).join('')
 path+=step(provider(t.provider)+' · '+cash(t.amount,true),t.mode+' · '+t.id,t.file?t.file+' #'+t.line:'Invoice-derived tender')
 path+=data.evidence.filter(x=>!doc.includes(x)).map(x=>step(x.kind+' · '+x.ref,x.detail,x.file+' #'+x.line)).join('')
 path+=data.settlements.filter(r=>r.provider===t.provider).map(r=>step((r.gross<0?'Refund':'Settlement')+' · '+r.txn,'Gross '+cash(r.gross,true)+' · Fee '+cash(r.fee,true)+' · Net '+cash(r.net,true)+' '+r.issue,r.file+' #'+r.line)).join('')
 path+=t.batch_info.map(b=>step('Batch · '+cash(b.amount,true),num(b.rows_n)+' rows · '+date(t.settled),b.id)).join('')
 path+=t.credits.map(b=>step((t.status==='CLOSED'?'Bank · ':'Bank candidate · ')+cash(b.amount,true),date(b.day)+' · '+b.narration,b.id)).join('')
 let controls=`<div class="gap"><div class="between"><h2>${esc(t.reason)}</h2>${badge(t.status)}</div><p>${esc(t.tier)} · ${t.due?'Expected '+date(t.due):'No due date recorded'}</p>`
 let matched=data.settlements.find(x=>x.txn===t.txn&&x.provider===t.provider)
 if(matched&&t.status!=='CLOSED'){
   let variance=matched.gross-t.amount,bankDiff=t.credits.length&&t.batch_info.length?t.credits[0].amount-t.batch_info[0].amount:null
   controls+='<div class="section gap"><h3>Amount check</h3><p>Tender '+cash(t.amount,true)+' · Source '+cash(matched.gross,true)+'<br>Difference '+cash(variance,true)+(bankDiff!=null?'<br>Bank less batch '+cash(bankDiff,true):'')+(t.mode!=='INSURANCE'&&t.expected!=null?'<br>Contract fee '+cash(t.expected,true)+' · Charged '+cash(t.fee,true):'')+'</p></div>'
 }
 if(rev)controls+=`<div class="section gap"><h3>Local investigation · ${esc(rev.verdict)}</h3>${rev.claim?`<code>${rev.claim.ids.map(esc).join(' · ')}</code><p>${esc(rev.claim.draft)}</p><small>Draft only · No messages sent</small>`:'<p>Evidence is insufficient.</p>'}</div>`
 if(mem)controls+=`<div class="notice">Similar case · ${esc(mem.scope)} · ${esc(mem.actor)} · ${esc(mem.ts.slice(0,10))}<br>${esc(mem.action)} — ${esc(mem.reason)}</div>`
 if(!historical&&t.status==='EXCEPTION')controls+=`<p>Record a review decision. Only verified evidence can release a posting.</p><div class="actions">${button('approve','Approve','primary',attr(t.id))}${button('reject','Reject','',attr(t.id))}</div>`
 if(!historical)controls+=`<div>${link('case','Save as regression case',t.id)}</div>`+t.actions.map(x=>`<small>${esc(x.action)} · ${esc(x.actor)} · ${esc(x.reason)}</small>`).join('')+'</div>'
 details+=`<div class="split">${panel('Evidence trail','<div class="timeline">'+path+'</div>') }<div class="panel" style="align-self:start">${controls}</div></div>`
 }
 content.innerHTML=pre+details
}
function showTests(){
 if(!tests.length||!$('#tests'))return
 const n=tests.filter(x=>x.blocked).length
 $('#tests').innerHTML=tests.map(x=>`<div class="between"><div>${esc(x.name)}<p class="sub">${esc(x.reason)}</p></div><span class="badge ${x.blocked?'good':'bad'}">${x.blocked?'Blocked':'Failed'}</span></div>`).join('')
 $('#tests').insertAdjacentHTML('afterbegin',`<div class="test-summary"><strong>${n} of ${tests.length} blocked</strong><p class="sub">Valid payment posted once in the isolated ledger.</p></div>`)
}
function runState(){
 if(!$('#running'))return
 $('#running').textContent=lastRun||'Up to 25 MB · CSV or MT940'
 $('#running').classList.toggle('failure',lastRun.startsWith('Run stopped'))
 for(const x of ['[data-act="rerun"]','#file','#upload'])$(x).disabled=running
}
function matchSource(){
 const upload=$('#upload')?.files[0]
 if(!upload||$('#file').value)return
 const matches=sources.filter(f=>f.split('/').at(-1)===upload.name)
 if(matches.length===1)$('#file').value=matches[0]
}
async function attack(id){
 content.innerHTML=title('Attack it','Run isolated challenges against the same guard used for the close.')+`<div class="two">${panel('Guard challenges',`<div class="gap" id="tests">${['Fake settlement','Altered amount','Reused bank line','Direct ledger write','Instruction in a bank narration','Direct status write'].map(n=>`<div class="between"><span>${n}</span><small>Ready</small></div>`).join('')}</div><div class="pad">${button('test',ico('play')+' Run all challenges','primary')}</div>`)}${panel('Rebuild from evidence',`<div class="gap"><p>Choose a source and supply its replacement, or rerun the current files. Uploads are applied to a separate local copy.</p><label>Source path<input id="file" list="paths" placeholder="Start typing a path"><datalist id="paths"></datalist></label><label>Replacement file<input id="upload" type="file" accept=".csv,.txt,.swt1"></label><div>${button('rerun',ico('refresh')+' Run close','primary')}</div><small id="running">Up to 25 MB · CSV or MT940</small></div>`)}</div>`
 showTests();runState()
 const files=await api('files')
 if(draw!==id)return
 sources=files;matchSource()
 if(draw===id)$('#paths').innerHTML=files.map(f=>`<option value="${esc(f)}">`).join('')
}
async function proof(id){
 let p=await api('proof')
 if(id!==draw)return
 let r=p.results.find(x=>x.blind)||p.results[0],k=S.orders/1000
 const stat=(n,v,s)=>`<article class="metric"><span>${n}</span><strong>${v}</strong><small>${s}</small></article>`
 content.innerHTML=title('Proof','Measured on the latest local run · '+esc(S.storage))+
 `<div class="metrics">${stat('Orders',num(S.orders),num(S.days)+' balanced days') }${stat('Closed automatically',pct(S.statuses.CLOSED,S.orders),num(S.statuses.CLOSED)+' orders') }${stat('Time per 1,000',(S.seconds/k).toFixed(3)+' s',S.seconds+' seconds total') }${stat('Model cost / 1,000','₹0','Local rules only') }${stat('Exception exposure',cash(p.risk),'Gross flagged tenders')}</div>`+
 (r?panel('Fault injection · '+(r.blind?'Blind':'Development')+' run',`<p>Seed ${r.seed} · ${r.month} · ${num(r.orders)} orders · ${r.seconds} s · ₹0 model cost · ${pct(r.automatic,r.orders)} automatically closed</p><div class="notice ${r.false_closes?'warn':''}">${r.found} / ${r.total} checks passed · ${r.false_closes} false closes · ${num(r.false_alarms)} other holds${r.unrelated_alarms!=null?' · '+num(r.unrelated_alarms)+' outside affected evidence':''} · ${r.balanced?'Balanced':'Unbalanced'}</div>`+table(['Fault','Expected','Observed','Reason','Result'],r.cases.map(c=>`<tr><td>${esc(c.fault)}</td><td>${badge(c.expected)}</td><td>${badge(c.status)}</td><td>${esc(c.reason)}</td><td>${c.found?'Pass':'Failed'}</td></tr>`).join(''))):'')+
 `<div class="two stack">${panel('Operations',`<div class="gap"><p>${num(S.postings)} bank postings · ${num(S.duplicates)} exact sales duplicates removed · ${num(S.gaps.length)} missing account statements</p><p>Average dispatch to bank · ${p.lag} days for verified tenders. Pre-dispatch deposits count as zero.</p><p>${pct(S.orders-p.humans,S.orders)} untouched by a reviewer (tender reviews relative to order volume). ${S.groups||0} exception groups. External model calls disabled.</p>${(S.alerts||[]).map(x=>`<div class="notice">${esc(x)}</div>`).join('')}<details><summary>Statement gaps & balance checks</summary><pre>${esc(JSON.stringify([...S.gaps,...S.errors],null,2))}</pre></details></div>`)}${panel('100 million orders · projection',`<div class="gap"><p>Assumes linear processing at this run’s rate. Excludes storage, retries and provider fees.</p><label>Parallel workers<input type="number" min="1" max="10000" id="workers" value="10"></label><label>Compute cost per worker-hour (₹)<input type="number" min="0" id="rate" value="20"></label><label>Review cost per exception (₹)<input type="number" min="0" id="reviewCost" value="10"></label><div id="projection"></div></div>`)}</div>`+
 `<div class="stack panel"><h2>Audit trail</h2><details><summary>Latest trace · last 50 steps</summary><pre>${esc(p.trace.map(x=>JSON.stringify(x)).join('\n'))}</pre></details><details><summary>Review and guard history</summary><pre>${esc(p.actions.map(x=>JSON.stringify(x)).join('\n')||'No actions recorded.')}</pre></details><details><summary>Saved regression checks</summary><pre>${esc(JSON.stringify(S.regressions||[],null,2))}</pre></details><details><summary>All evaluation runs</summary><pre>${esc(p.results.map(x=>[x.month,x.seed,x.found+'/'+x.total,'False closes '+x.false_closes,'Other holds '+x.false_alarms].join(' · ')).join('\n'))}</pre></details><details open><summary>Known limits</summary><p>Franchise receivables and wallet-only cash are outside bank coverage. The insurance feed provides gross credits. Commission settlement is separate. Shared statement damage can hold otherwise valid payments. Exposure is flagged value, not a loss estimate.</p></details></div>`
 project()
}
function project(){
 const hours=100000000*S.seconds/S.orders/3600
 const total=hours*Math.max(0,+$('#rate').value)+100000000*(S.statuses.EXCEPTION||0)/S.orders*Math.max(0,+$('#reviewCost').value)
 $('#projection').innerHTML=`<b class="big">${(hours/Math.max(1,+$('#workers').value)).toFixed(1)} hours</b><p>${cash(Math.round(total*100))} projected compute and review cost</p>`
}
async function render(){
 const id=++draw
 $('#nav').innerHTML=navs.map(([ic,name],i)=>button('nav',ico(ic,18)+name,page===i?'active':'',attr(i))).join('')
 env.days=historical?env.historyDays:env.currentDays
 if(!env.days.some(r=>r.day.startsWith(period))){mode='Month';period=env.days.at(-1).day.slice(0,7)}
 const switcher=page<3&&env.historyDays.length?`<div class="toggle snapshots" role="group" aria-label="Snapshot view">${['Current snapshot','Month-end'].map((l,i)=>button('view',ico(i?'calendar':'clock',15)+l,historical===!!i?'on':'',attr(i)+' aria-pressed="'+(historical===!!i)+'"')).join('')}</div>`:'<span>'+ico('db',14)+' Synthetic data, sandbox ledger</span>'
 $('#meta').innerHTML=switcher+'<span>'+ico('clock',14)+(historical&&page<3?' Month-end as of '+date(cutoff()):' Snapshot as of '+date(S.asof))+'</span>'
 try{await [overview,queue,trace,attack,proof][page](id)}catch(e){if(id===draw)content.innerHTML=`<div class="notice warn">${esc(e.message)}</div>`}
}
function navigate(n){if(n===2&&page!==2)backPage=page;page=n;scrollTo(0,0);render()}
async function init(){
 env=await api('init');S=env.summary
 env.currentDays=env.days;env.historyDays=Object.values(S.history||{}).flatMap(m=>m.days)
 if(!env.historyDays.length)historical=false
 running=env.progress.busy;lastRun=env.progress.message
 period=period||env.days.at(-1).day.slice(0,7)
 await render()
 if(env.progress.busy)watch()
}
function confirmAction(action,scope){
 let lock=action==='Lock',save=action==='Save case'
 modal.innerHTML=`<form class="gap" id="decision"><h2>${lock?'Sign & lock '+esc(scope):action}</h2><p>${lock?'Freeze this period. Reruns must preserve the signed amounts and evidence. Open exceptions remain visible.':save?'Check this tender against your expected status on every subsequent run.':'This records your decision and saves the pattern for future review. It cannot close a tender.'}</p>${save?select('expected',Object.entries(labels),'EXCEPTION'):''}<label>Your name<input id="actor" required maxlength="80"></label><label>Reason<textarea id="why" required maxlength="600"></textarea></label><div class="actions"><button type="button" data-act="cancel">Cancel</button><button class="primary">${lock?'Sign & lock':action}</button></div><small id="error"></small></form>`
 modal.showModal()
 $('#decision').onsubmit=async e=>{e.preventDefault()
 try{await api('action',{action,scope,actor:$('#actor').value,reason:$('#why').value,expected:$('#expected')?.value},true)
 modal.close();toast('Saved to the action log');await init()}catch(err){$('#error').textContent=err.message}}
}
async function watch(){
 try{
 const p=await api('progress')
 running=p.busy;lastRun=p.message;runState()
 if(p.busy){setTimeout(watch,1800);return}
 toast(p.message);await init()
 }catch(err){lastRun='Reconnecting to the local close…';runState();setTimeout(watch,3000)}
}
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-act]');if(!el)return
 const a=el.dataset.act,v=el.dataset.val
 try{
 if(a==='view'&&historical!==!!+v){historical=!!+v;reason=route='';offset=0;render()}
 if(a==='snapshotMonth'){mode='Month';period=v;offset=0;reason=route='';render()}
 if(a==='nav'){if(+v===1){selectedStatus='EXCEPTION';reason=route='';offset=0}if(+v===2){oid='';backPage=0}navigate(+v)}
 if(a==='mode'){mode=v;period=mode==='Month'?period.slice(0,7):env.days.filter(r=>r.day.startsWith(period.slice(0,7))).at(-1).day;reason='';offset=0;render()}
 if(a==='day'){mode='Day';period=v;render()}
 if(['cause','status','route'].includes(a)){selectedStatus=a==='status'?v:a==='route'?v.split('|')[1]:historical?'PENDING':'EXCEPTION';reason=a==='cause'?v:'';route=a==='route'?v.split('|')[0]:'';offset=0;navigate(1)}
 if(a==='clear'){route='';offset=0;render()}
 if(a==='prev'||a==='next'){offset+=a==='prev'?-1:1;render()}
 if(a==='trace'){oid=v;navigate(2)}
 if(a==='back')navigate(backPage)
 if(a==='lock')confirmAction('Lock',period)
 if(a==='cancel')modal.close()
 if(['case','approve','reject'].includes(a))confirmAction({case:'Save case',approve:'Approve',reject:'Reject'}[a],v)
 if(a==='test'){
 el.disabled=true
 try{tests=await api('attack',{},true);showTests()}finally{el.disabled=false}

 }
 if(a==='rerun'){
 let file=$('#file').value.trim(),upload=$('#upload').files[0],body={}
 if(file||upload){
 if(!file||!upload||!upload.size||upload.size>25000000)throw Error('Select the source and a non-empty replacement up to 25 MB')
 if(!sources.includes(file))throw Error('Choose an existing source path from the list')
 let content=await new Promise((resolve,reject)=>{let reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(upload)})
 body={file,content}
 }
 running=true;lastRun='Starting close…';runState()
 try{await api('rerun',body,true);watch()}catch(err){running=false;lastRun=err.message;runState();throw err}
 }
 if(a==='csv'||a==='historyCsv'){
 let csv='Day,Sales (paise),Closed,Pending,Exceptions,Not covered,Orders\n'+env.days.filter(x=>x.day.startsWith(period)).map(x=>[x.day,...keys.map(k=>x[k]),x.n].join(',')).join('\n')
 if(a==='historyCsv'){
   const summary=Object.entries(S.history).map(([m,s])=>{
     const now=env.currentDays.filter(d=>d.day.startsWith(m)).reduce((sum,d)=>sum+d.pending,0)
     return [s.asof,s.orders,s.statuses.PENDING||0,s.pending_tenders,(s.pending/100).toFixed(2),S.asof,(now/100).toFixed(2)].join(',')
   })
   csv=['Month end,Orders,Pending orders,Pending tenders,Month-end pending (INR),Current cutoff,Current pending (INR)',...summary].join('\n')
 }
 let u=URL.createObjectURL(new Blob([csv],{type:'text/csv'})),anchor=document.createElement('a');anchor.href=u;anchor.download=a==='historyCsv'?'month-end-comparison.csv':'close-'+(historical?'month-end-'+cutoff()+'-':'')+period+'.csv';anchor.click();setTimeout(()=>URL.revokeObjectURL(u),1000)
 }
 }catch(err){toast(err.message)}
})
document.addEventListener('submit',e=>{if(e.target.id==='lookup'){e.preventDefault();oid=$('#oid').value.trim();render()}})
document.addEventListener('change',e=>{
 if(e.target.id==='upload')matchSource()
 if(e.target.id==='period'){let v=e.target.value;if(!v||!env.days.some(d=>d.day.startsWith(v))){toast('No sales in this period');render();return}period=v;if(page===2)oid='';offset=0;route=reason='';render()}
 if(e.target.id==='reason'){reason=e.target.value;offset=0;render()}
})
document.addEventListener('input',e=>{if(['workers','rate','reviewCost'].includes(e.target.id))project()})
init().catch(e=>content.textContent=e.message)
