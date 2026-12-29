// Read only. A new recording is served from Pages until its verified copy lands.
import initial from './initial.json' with { type: 'json' }

const mp3 = /^\/audio\/\d{4}\/\d{2}\/([0-9a-f]{12}-[0-9a-f]{12,64}\.mp3)$/
const common = {'X-DataHot-Audio':'r2-v1','X-Content-Type-Options':'nosniff'}

async function inventory(store) {
  const catalog = await store.get('publication/catalog.json')
  if (!catalog) return new Response(null,{status:503})
  const published = new Map((await catalog.json()).map(row => [row.audio,row]))
  const files = {}
  let cursor
  do {
    const page = await store.list({prefix:'audio/',cursor,limit:1000})
    for (const obj of page.objects) {
      const row = published.get('/'+obj.key)
      if (!row || row.bytes !== obj.size || !/^[a-f0-9]{64}$/.test(row.sha256)) continue
      files[obj.key] = {bytes:obj.size,etag:obj.etag,sha256:row.sha256}
    }
    cursor = page.truncated ? page.cursor : undefined
  } while (cursor)
  return Response.json({files}, {headers:{...common,'Cache-Control':'no-store'}})
}

export function byteRange(value,size) {
  const m = /^bytes=(\d*)-(\d*)$/i.exec(value)
  if (!m || (!m[1] && !m[2])) return null
  const start = m[1] ? Number(m[1]) : Math.max(0,size-Number(m[2]))
  const end = m[1] && m[2] ? Math.min(Number(m[2]),size-1) : size-1
  return Number.isSafeInteger(start) && start<=end ? {offset:start,length:end-start+1} : null
}

// The immutable initial batch was fully read back before cutover. New
// offloads are approved by the Pages release that removed those exact bytes.
// Never let an unverified object hide the original, even on a Range request.
async function approved(path,meta,origin) {
  let pin = initial[path]
  if (!pin) {
    const receipt = new Request('https://datahot.xiahongbin.com/data/tts-mirrors.json')
    const response = await origin(receipt)
    if (!response?.ok || response.redirected) return false
    pin = (await response.json())[path]
  }
  return Array.isArray(pin) && pin[0] === meta.size && pin[1] === meta.etag
}

async function recording(req,store,key,path,origin) {
  const meta = await store.head(key)
  if (!meta || !(await approved(path,meta,origin))) return null
  const headers = {...common,'Content-Type':'audio/mpeg','Accept-Ranges':'bytes',
    'ETag':meta.httpEtag,'Content-Length':String(meta.size),'Cache-Control':'public, max-age=86400'}
  if (req.headers.get('If-None-Match') === meta.httpEtag) {
    delete headers['Content-Length']
    return new Response(null,{status:304,headers})
  }
  let range
  const validator = req.headers.get('If-Range')
  if (req.headers.has('Range') && (!validator || validator===meta.httpEtag)) {
    range = byteRange(req.headers.get('Range'),meta.size)
    if (!range) return new Response(null,{status:416,headers:{'Content-Range':'bytes */'+meta.size}})
    headers['Content-Range'] = 'bytes '+range.offset+'-'+(range.offset+range.length-1)+'/'+meta.size
    headers['Content-Length'] = String(range.length)
  }
  const opts = {onlyIf:{etagMatches:meta.etag}}
  if (range) opts.range = range
  const object = req.method==='HEAD' ? null : await store.get(key,opts)
  if (req.method!=='HEAD' && !object?.body) return null
  return new Response(object?.body ?? null,{status:range?206:200,headers})
}

export async function serve(req,env,origin=fetch) {
  const url = new URL(req.url)
  if (url.origin !== 'https://datahot.xiahongbin.com') return new Response(null,{status:404})
  if (!['HEAD','GET'].includes(req.method)) return new Response(null,{status:405})
  if (url.pathname === '/audio/_mirrors.json' && req.method==='GET') return inventory(env.RECORDINGS)
  const match = mp3.exec(url.pathname)
  if (match) {
    try {
      const response = await recording(req,env.RECORDINGS,'audio/'+match[1],url.pathname.slice(1),origin)
      if (response) return response
    } catch {
      // Keep all not-yet-offloaded recordings reachable during a storage incident.
    }
  }
  return origin(req)
}
export default {fetch:(req,env)=>serve(req,env)}
