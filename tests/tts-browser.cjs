'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');

// Exercise real MP3s. Source-only CI may cover legacy assets; an asset PR
// automatically exercises its published source-v2 manifest entries instead.
module.exports=async function(browser,base,out){
  const request=await browser.newContext({extraHTTPHeaders:{DNT:'1','Sec-GPC':'1'}});
  const response=await request.request.get(new URL('data/tts-manifest.json',base).href);
  assert(response.ok(),'Narration manifest is reachable');
  const manifest=await response.json();
  const latest=await (await request.request.get(new URL('data/latest.json',base).href)).json();
  const ids=new Set(latest.events.map(event=>event.event_id));
  const ready=Object.entries(manifest.items||{}).filter(([id,item])=>ids.has(id)&&item.status==='ready'&&/^audio\/\d{4}\/\d{2}\/[a-f0-9]{12}-[a-f0-9]{12,64}\.mp3$/.test(item.audio_path));
  const deep=ready.filter(([,item])=>item.text_version==='tts-source-v2').sort((a,b)=>b[1].duration_seconds-a[1].duration_seconds);
  const samples=deep.length>4?[...deep.slice(0,3),deep[deep.length-1]]:(deep.length?deep:ready.slice(0,1));
  assert(samples.length,'At least one actual narration asset is available');
  const result={status:'RUNNING',source_profile_samples:deep.length? samples.length:0,legacy_samples:deep.length?0:samples.length,checks:[]};
  const origin=new URL(base).origin;
  for(const viewport of [{width:320,height:720},{width:390,height:844},{width:1440,height:900}]){
    for(const [id,item] of samples){
      const context=await browser.newContext({viewport,colorScheme:viewport.width===390?'dark':'light',extraHTTPHeaders:{DNT:'1','Sec-GPC':'1'}});
      await context.addInitScript(()=>localStorage.setItem('dh_analytics_optout_v1','1'));
      await context.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
      const page=await context.newPage();let mediaRequests=0;
      page.on('request',request=>{if(/\.mp3(?:$|\?)/.test(request.url()))mediaRequests++;});
      const errors=[];page.on('pageerror',error=>errors.push(error.message));
      try{
        await page.goto(new URL(`e/${id}.html`,base).href,{waitUntil:'domcontentloaded'});
        await page.waitForTimeout(300);
        assert.equal(mediaRequests,0,'No audio request before a reader chooses to listen');
        const audio=page.locator('[data-tts-audio]');
        assert.equal(await audio.getAttribute('preload'),'none');
        const expected={full:'正文朗读',excerpt:'原文选读',summary:'摘要朗读'}[item.narration_mode]||'摘要朗读';
        assert.equal(await page.locator('[data-tts-player]').getAttribute('aria-label'),expected);
        const start=Date.now();await page.locator('[data-tts-open]').click();
        await page.waitForFunction(()=>{const a=document.querySelector('[data-tts-audio]');return !a.paused&&a.currentTime>.05;},null,{timeout:20000});
        const firstPlayMs=Date.now()-start;
        const duration=await audio.evaluate(a=>a.duration);
        assert(Math.abs(duration-Number(item.duration_seconds))<2,'Actual MP3 duration agrees with the manifest');
        await page.locator('[data-tts-progress]').scrollIntoViewIfNeeded();
        const slider=await page.locator('[data-tts-progress]').boundingBox();
        await page.locator('[data-tts-progress]').click({position:{x:slider.width*.72,y:slider.height/2}});
        await page.waitForFunction(()=>{const a=document.querySelector('[data-tts-audio]');return a.currentTime>a.duration*.65;},null,{timeout:10000});
        await page.locator('[data-tts-toggle]').click();
        assert(await audio.evaluate(a=>a.paused),'Pause works after a long seek');
        const pausedTime=await audio.evaluate(a=>a.currentTime);await page.waitForTimeout(200);
        assert(Math.abs(await audio.evaluate(a=>a.currentTime)-pausedTime)<.2);
        await page.locator('[data-tts-rate]').selectOption('1.5');
        assert.equal(await audio.evaluate(a=>a.playbackRate),1.5);
        assert.equal(await page.evaluate(()=>localStorage.getItem('datahot_tts_rate_v1')),'1.5');
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Player fits the mobile page');
        assert.equal(await page.locator('.tts-copy b').innerText(),expected,'Content identity remains visible after pause');
        await page.screenshot({path:path.join(out,`audio-${id}-${viewport.width}.png`)});
        await page.locator('[data-tts-toggle]').click();
        await page.waitForFunction(()=>!document.querySelector('[data-tts-audio]').paused);
        await page.locator('[data-tts-toggle]').click();
        if(viewport.width===390){
          let failedRequests=0,recoveredRequests=0;
          await page.route(new URL(item.audio_path,base).href,route=>{
            if(!failedRequests){failedRequests++;return route.fulfill({status:503,contentType:'text/plain',body:'Temporary service failure'});}
            recoveredRequests++;return route.continue();
          });
          await page.reload({waitUntil:'domcontentloaded'});
          await page.locator('[data-tts-open]').click();
          await page.waitForFunction(()=>!!document.querySelector('[data-tts-audio]').error);
          await page.waitForTimeout(500);
          assert.equal(await page.locator('[data-tts-toggle]').innerText(),'重试','A late pause event must not erase the visible network failure');
          // Network is now healthy. Only a reader click is allowed to recover:
          // never set src/load/play from the test to repair the product.
          await page.locator('[data-tts-open]').click();
          await page.waitForFunction(()=>{const a=document.querySelector('[data-tts-audio]');return !a.error&&!a.paused&&a.currentTime>.05;},null,{timeout:15000});
          assert.equal(failedRequests,1);assert(recoveredRequests>=1,'Reader retry sends a fresh request after the initial 503');
          await page.locator('[data-tts-toggle]').click();
          result.checks.push({id,check:'one 503 then healthy network; reader-only retry',failed_requests:failedRequests,recovered_requests:recoveredRequests,status:'PASS'});
        }
        const ranged=await request.request.get(new URL(item.audio_path,base).href,{headers:{Range:'bytes=0-1023'}});
        assert.equal(ranged.status(),206,'Actual audio endpoint supports byte ranges');
        assert.match(ranged.headers()['content-range']||'',/^bytes 0-1023\/\d+$/);
        assert.equal((await ranged.body()).length,1024);
        assert.deepEqual(errors,[]);
        result.checks.push({id,...viewport,mode:expected,duration_seconds:duration,first_play_ms:firstPlayMs,media_requests:mediaRequests,status:'PASS'});
      }finally{await context.close();}
    }
  }
  await request.close();result.status='PASS';
  await fs.writeFile(path.join(out,'tts-browser.json'),JSON.stringify(result,null,2));
  return result;
};
