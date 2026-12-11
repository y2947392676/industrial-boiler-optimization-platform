export const workspacePages=['overview','assistant','demo','data','forecast','optimize','control','experiments','events','tasks','settings'] as const
export type WorkspacePage=typeof workspacePages[number]
export type AuthMode='login'|'register'|'setup'
export type AppRoute={kind:'entry'}|{kind:'workspace';page:WorkspacePage;source?:string;event?:string}|{kind:'auth';mode:AuthMode;next:WorkspacePage}
export function workspacePage(value:unknown):WorkspacePage {
  if(value==='screen')return 'events'
  return workspacePages.includes(value as WorkspacePage)?value as WorkspacePage:'overview'
}
/** Only local, enumerated workspace destinations may survive authentication. */
export function parseRoute(hash:string):AppRoute {
  const [path,query='']=hash.replace(/^#/,'').split('?',2)
  const match=/^\/workspace\/(overview|assistant|screen|demo|data|forecast|optimize|control|experiments|events|tasks|settings)$/.exec(path)
  if(match){
    const params=new URLSearchParams(query),source=params.get('source'),event=params.get('event')
    return {kind:'workspace',page:workspacePage(match[1]),
      ...(source&&/^[a-z0-9][a-z0-9_-]{0,79}$/.test(source)?{source}:{}),
      ...(event&&/^(rule|forecast):[1-9]\d{0,18}$/.test(event)?{event}:{})}
  }
  if(['/login','/register','/setup'].includes(path))return {kind:'auth',mode:path.slice(1) as AuthMode,next:workspacePage(new URLSearchParams(query).get('next'))}
  return {kind:'entry'}
}
export function routeHash(route:Exclude<AppRoute,{kind:'entry'}>):string {
  if(route.kind==='workspace'){
    const query=new URLSearchParams();if(route.source)query.set('source',route.source);if(route.event)query.set('event',route.event)
    return `#/workspace/${route.page}${query.size?'?'+query:''}`
  }
  return `#/${route.mode}${route.next==='overview'?'':`?next=${route.next}`}`
}

/** Direct assistant entry; retired display links resolve to ordinary event pages. */
export type NavigationEntry='overview'|'events'|'assistant'|'data'|'control'|'experiments'|'settings'
export const navigationEntry:Record<WorkspacePage,NavigationEntry>={overview:'overview',events:'events',assistant:'assistant',demo:'data',data:'data',forecast:'data',optimize:'control',control:'control',experiments:'experiments',tasks:'experiments',settings:'settings'}
export const entryTabs:Partial<Record<NavigationEntry,WorkspacePage[]>>={data:['data','forecast'],control:['optimize','control'],experiments:['experiments','tasks']}
/** Where a navigation click lands when the user is not already inside that entry. */
export const entryLanding:Record<NavigationEntry,WorkspacePage>={overview:'overview',events:'events',assistant:'assistant',data:'data',control:'optimize',experiments:'experiments',settings:'settings'}
