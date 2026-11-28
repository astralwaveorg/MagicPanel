// Run against an isolated Studio instance initialized with the fixture account below.
const assert=require('node:assert/strict'),{chromium}=require('playwright')
const origin=process.env.STUDIO_QA_ORIGIN
if(!origin||new URL(origin).hostname!=='127.0.0.1')throw Error('Use an isolated loopback fixture')
;(async()=>{const browser=await chromium.launch({channel:'chrome'})
try{
 const layoutErrors=[]
 for(const width of [320,390,768,1366]){
  console.log('Checking viewport '+width)
  const ctx=await browser.newContext({viewport:{width,height:850},permissions:['clipboard-read','clipboard-write']})
  const p=await ctx.newPage(),errors=[];p.setDefaultTimeout(7000);p.on('pageerror',e=>errors.push(e.message))
  const nav=async n=>{const menu=p.getByRole('navigation');const button=menu.getByRole('button',{name:n,exact:true});if(!await button.isVisible())await menu.getByRole('button',{name:'更多',exact:true}).click();await button.click()}
  const fits=async(stage)=>{const over=await p.evaluate(()=>Array.from(document.querySelectorAll('body *')).filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,4).map(e=>[e.tagName,e.className]));if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))layoutErrors.push('overflow: '+stage+' '+width+' '+JSON.stringify(over))}
  await p.goto(origin);await fits('login');await p.getByLabel('用户名').fill('review');await p.getByLabel('密码',{exact:true}).fill(process.env.STUDIO_QA_PASSWORD);await p.getByRole('button',{name:'登录',exact:true}).click()
  await p.getByRole('button',{name:'复制订阅地址'}).waitFor();await fits('subscription')
  await p.getByRole('button',{name:'二维码',exact:true}).click();await p.waitForFunction(()=>document.querySelector('.qr-dialog canvas')?.width===240);await p.keyboard.press('Escape')
  await p.getByRole('button',{name:'切换浅色模式'}).click()
  await nav('订阅转换');const form=p.getByRole('form',{name:'订阅转换'});await form.waitFor();await fits('converter')
  assert.equal(await form.getByRole('heading',{name:'新建转换'}).count(),0)
  const fields=form.locator('.converter-fields').first()
  const tops=await fields.locator('input,select').evaluateAll(els=>els.map(e=>Math.round(e.getBoundingClientRect().top)))
  assert.equal(tops.length,3)
  if(width>=1100)assert.equal(new Set(tops).size,1,'desktop conversion choices must share one row')
  if(width<=390)assert.equal(new Set(tops).size,3,'phone conversion choices must stack')
  await form.getByLabel('输出格式').selectOption('mixed');assert.equal(await form.getByLabel('分流模板').count(),0)
  await form.getByLabel('输出格式').selectOption('mihomo');await form.locator('summary').click();await fits('converter options');await form.locator('summary').click()
  if(process.env.STUDIO_QA_SHOTS){const dir=process.env.STUDIO_QA_SHOTS;await p.evaluate(()=>window.scrollTo(0,0));await p.screenshot({path:dir+'/converter-'+width+'.png'})}
  await nav('平台模板');await fits('templates')
  assert(await p.locator('.title').evaluate(e=>e.offsetHeight<120),'page heading too tall')
  await p.getByRole('button',{name:'新建模板',exact:true}).click();await p.getByRole('dialog',{name:'创建平台模板'}).waitFor();await fits('dialog');await p.keyboard.press('Escape')
  await p.locator('.platformcard').filter({hasText:'iOS'}).click();await p.getByRole('heading',{name:'iOS',exact:true}).waitFor();await fits('template detail')
  await p.getByRole('button',{name:'查看客户端规则'}).click()
  await p.getByLabel('查看平台').selectOption('platform-ios');await p.getByLabel('输出格式',{exact:true}).selectOption('shadowrocket');await p.getByLabel('查看线路').selectOption('mobile')
  await p.waitForFunction(()=>document.querySelector('.rules-code')?.textContent.includes('FINAL,'));await fits('client rules')
  await p.getByRole('button',{name:'编辑此客户端的专属规则'}).click();await p.getByRole('textbox',{name:'Shadowrocket 专属规则'}).fill('DST-PORT,99999,DIRECT')
  await p.getByRole('button',{name:'保存到草稿'}).click();await p.getByRole('alert').filter({hasText:'不受此格式支持'}).waitFor()
  await p.getByRole('button',{name:'取消',exact:true}).click()
  // Use an isolated remote response for visual and cancel flows; never commit to the public repo.
  const sample='payload:\n  - DOMAIN-SUFFIX,example.org\n',name='sample.yaml',sha='a'.repeat(40)
  await p.route('**/api/rule-repo',r=>r.fulfill({json:{repo:'fixture',branch:'main',files:[name]}}))
  await p.route('**/api/rule-repo/file?*',r=>r.fulfill({json:{name,sha,content:sample}}))
  await p.route('**/api/rule-repo/review',r=>r.fulfill({json:{digest:'test-digest',truncated:false,diff:'- old\n+ new'}}))
  await p.getByRole('button',{name:'仓库规则集',exact:true}).click()
  await p.getByRole('button',{name,exact:true}).click();await p.getByLabel('规则正文').fill(sample+'  - DOMAIN,example.net\n')
  await p.getByRole('button',{name:'预览提交差异'}).click();await p.getByRole('button',{name:'确认提交 GitHub'}).waitFor();assert(await p.getByRole('button',{name:'确认提交 GitHub'}).isDisabled())
  await fits('repository');await p.getByRole('button',{name:'取消',exact:true}).click()
  for(const tab of ['规则条目','规则资源']){
   await p.getByRole('button',{name:tab,exact:true}).click();await fits(tab)
  }
  await nav('节点与来源');await p.getByRole('button',{name:'客户端适配',exact:true}).click();await p.getByRole('heading',{name:'客户端节点适配'}).waitFor();await fits('native compatibility');await p.getByRole('button',{name:'订阅来源',exact:true}).click();await fits('sources');await nav('运行状态');await p.getByRole('heading',{name:'最近操作'}).waitFor();await fits('operations')
  await nav('线路方案');await p.getByRole('button',{name:'调整优先顺序'}).click();await p.getByRole('dialog').waitFor();await fits('ordering');await p.keyboard.press('Escape')
  await nav('发布记录');await fits('release');await p.getByRole('button',{name:'查看配置差异'}).click();await p.getByRole('dialog').waitFor();await p.keyboard.press('Escape')
  await p.getByRole('button',{name:'退出',exact:true}).click();await p.getByRole('button',{name:'登录',exact:true}).waitFor();assert.deepEqual(errors,[])
  await ctx.close();console.log(width+'px: finished all pages, rule formats, repo review, dialogs, keyboard and sign-out')
 }
 assert.equal(layoutErrors.length,0,layoutErrors.join('\n'))
}finally{await browser.close()}})().catch(e=>{console.error(e.message);if(process.env.CI)console.error('::error title=Studio browser::'+String(e.message).replace(/%/g,'%25').replace(/\n/g,'%0A').replace(/\r/g,'%0D'));process.exit(1)})
