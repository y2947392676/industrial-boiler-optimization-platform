type IndustrialPointIdentity = {
  key?: string
  point_key?: string
  name?: string
  point_name?: string
  source_key?: string
  replay_of?: string | null
}

// Exact identities from the public-ingestion manifest, verified against the point API.
// Source-specific qualifiers must not replace generic field names or custom point names.
const zhejiangPoints: Record<string, { name: string; en: string; ru: string }> = {
  steam_temperature_c: { name: '出口蒸汽温度', en: 'Outlet steam temperature', ru: 'Температура пара на выходе' },
  steam_pressure: { name: '出口蒸汽压力', en: 'Outlet steam pressure', ru: 'Давление пара на выходе' },
  drum_pressure: { name: '左侧汽包压力', en: 'Left drum pressure', ru: 'Давление в левом барабане' },
  steam_flow: { name: '补偿后的主蒸汽流量', en: 'Compensated main steam flow', ru: 'Компенсированный расход главного пара' },
  primary_air_flow: { name: '一次风机出口流量', en: 'Primary-air fan outlet flow', ru: 'Расход на выходе вентилятора первичного воздуха' },
  secondary_air_flow: { name: '二次风机出口流量', en: 'Secondary-air fan outlet flow', ru: 'Расход на выходе вентилятора вторичного воздуха' },
  oxygen_left: { name: '省煤器入口左侧烟气氧量', en: 'Flue-gas oxygen at economizer inlet · left', ru: 'Кислород дымовых газов на входе в экономайзер · слева' },
  oxygen_right: { name: '省煤器入口右侧烟气氧量', en: 'Flue-gas oxygen at economizer inlet · right', ru: 'Кислород дымовых газов на входе в экономайзер · справа' },
  desuperheater_valve: { name: '一级减温器调节阀信号', en: 'First-stage desuperheater control-valve signal', ru: 'Сигнал регулирующего клапана первой ступени пароохладителя' },
  desuperheating_water_flow: { name: '一级减温水流量', en: 'First-stage desuperheating water flow', ru: 'Расход воды на первую ступень пароохладителя' },
}

export function industrialPointLabel(item: IndustrialPointIdentity, locale: string, sourceKey?: string, metadata?: Record<string, unknown>): string {
  const key = item?.point_key ?? item?.key
  const rawName = typeof item?.point_name === 'string' && item.point_name ? item.point_name
    : typeof item?.name === 'string' && item.name ? item.name : undefined
  const known = key ? zhejiangPoints[key] : undefined
  const language = locale.toLowerCase().split(/[-_]/)[0]
  if (((item?.source_key ?? sourceKey) === 'zhejiang_boiler_2025' || item?.replay_of === 'zhejiang_boiler_2025' || metadata?.replay_of === 'zhejiang_boiler_2025') && known && rawName === known.name) {
    if (language === 'en' || language === 'ru') return known[language]
  }
  return rawName ?? key ?? '—'
}

export function replaySourceLabel(item: any, locale: string): string | null {
  if (item?.nature !== 'replay' || item?.metadata?.replay_of !== 'zhejiang_boiler_2025') return null
  const language = locale.toLowerCase().split(/[-_]/)[0]
  const variant = item.metadata.variant
  const labels = language === 'zh' ? ['浙江锅炉 · 历史回放', '演示', '无注入', '故障评估']
    : language === 'ru' ? ['Котёл Чжэцзяна · архив', 'демо', 'без инъекций', 'оценка инъекций']
    : ['Zhejiang boiler · historical replay', 'demo', 'no injection', 'fault evaluation']
  return `${labels[0]} (${labels[variant === 'demo' ? 1 : variant === 'clean' ? 2 : 3]})`
}

export function replayNatureLabel(locale: string): string {
  return locale.startsWith('zh') ? '历史数据回放（模拟实时接入）'
    : locale.startsWith('ru') ? 'Воспроизведение архива (имитация потока)'
    : 'Historical replay (simulated live feed)'
}
