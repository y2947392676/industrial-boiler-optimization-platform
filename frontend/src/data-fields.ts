import type { Locale } from './locales'

type LocalizedText = Record<Locale, string>

// Display names for the fields actually present in data/processed/*.json.
// Labels describe source signals without assigning undocumented physical units.
const fields: Record<string, LocalizedText> = {
  time: { ru: 'Время источника', en: 'Source timestamp', zh: '源数据时间' },
  time_s: { ru: 'Время симуляции', en: 'Elapsed simulation time', zh: '仿真经过时间' },
  segment_id: { ru: 'Номер непрерывного участка', en: 'Continuous segment ID', zh: '连续数据段编号' },
  steam_temperature_c: { ru: 'Температура пара на выходе', en: 'Outlet steam temperature', zh: '出口蒸汽温度' },
  steam_pressure: { ru: 'Давление пара на выходе', en: 'Outlet steam pressure', zh: '出口蒸汽压力' },
  drum_pressure: { ru: 'Давление в барабане', en: 'Drum pressure', zh: '汽包压力' },
  steam_flow: { ru: 'Расход основного пара', en: 'Main steam flow', zh: '主蒸汽流量' },
  primary_air_flow: { ru: 'Расход первичного воздуха', en: 'Primary air flow', zh: '一次风流量' },
  secondary_air_flow: { ru: 'Расход вторичного воздуха', en: 'Secondary air flow', zh: '二次风流量' },
  oxygen_left: { ru: 'Содержание O₂ слева', en: 'Flue-gas oxygen · left', zh: '烟气含氧量 · 左侧' },
  oxygen_right: { ru: 'Содержание O₂ справа', en: 'Flue-gas oxygen · right', zh: '烟气含氧量 · 右侧' },
  desuperheater_valve: { ru: 'Сигнал клапана впрыска', en: 'Desuperheater valve signal', zh: '减温水调节阀信号' },
  desuperheating_water_flow: { ru: 'Расход воды на впрыск', en: 'Desuperheating water flow', zh: '减温水流量' },
  fuel: { ru: 'Подача топлива · нормированная', en: 'Normalized fuel input', zh: '燃料输入 · 归一化' },
  air: { ru: 'Подача воздуха · нормированная', en: 'Normalized air input', zh: '空气输入 · 归一化' },
  level_ref: { ru: 'Задание уровня воды', en: 'Water-level setpoint', zh: '水位设定值' },
  load: { ru: 'Сигнал возмущения нагрузки', en: 'Load disturbance signal', zh: '负荷扰动信号' },
  pressure_psi: { ru: 'Давление пара', en: 'Steam pressure', zh: '蒸汽压力' },
  oxygen_pct: { ru: 'Содержание O₂ в дымовых газах', en: 'Flue-gas oxygen', zh: '烟气含氧量' },
  level: { ru: 'Сигнал уровня воды', en: 'Water-level response', zh: '水位响应信号' },
  steam_kg_s: { ru: 'Массовый расход пара', en: 'Steam mass flow', zh: '蒸汽质量流量' },
  steam_klb_h: { ru: 'Заданный расход технологического пара', en: 'Process-steam target flow', zh: '工艺蒸汽目标流量' },
}

const units: Record<string, LocalizedText> = {
  unknown: { ru: 'Единица не указана', en: 'Unit unspecified', zh: '单位未注明' },
  degC: { ru: '°C', en: '°C', zh: '°C' },
  s: { ru: 'с', en: 's', zh: '秒' },
  inch: { ru: 'дюйм', en: 'in', zh: '英寸' },
  'normalized 0-1': { ru: 'Нормировано · 0–1', en: 'Normalized · 0–1', zh: '归一化 · 0–1' },
  'source-local ISO-8601': {
    ru: 'Время источника · часовой пояс не указан',
    en: 'Source-local time · timezone unspecified',
    zh: '源本地时间 · 时区未注明',
  },
  identifier: { ru: 'Идентификатор · не измерение', en: 'Identifier · not a measurement', zh: '标识符 · 非测量值' },
  psi: { ru: 'psi', en: 'psi', zh: 'psi' },
  '%': { ru: '%', en: '%', zh: '%' },
  'kg/s': { ru: 'кг/с', en: 'kg/s', zh: 'kg/s' },
  'klb/h': { ru: 'klb/h', en: 'klb/h', zh: 'klb/h' },
}

const unknownUnit: LocalizedText = {
  ru: 'Единица не указана',
  en: 'Unit unspecified',
  zh: '单位未注明',
}

function language(locale: string): Locale {
  const tag = locale.toLowerCase().split(/[-_]/)[0]
  return tag === 'ru' || tag === 'zh' ? tag : 'en'
}

export function fieldLabel(key: string, locale: string): string {
  return fields[key]?.[language(locale)] ?? key
}

// Formatting only: values and physical units are never converted on language change.
// Preserve unfamiliar unit strings so their source meaning is not silently replaced.
export function formatFieldUnit(unit: unknown, locale: string): string {
  const lang = language(locale)
  if (typeof unit !== 'string' || !unit.trim()) return unknownUnit[lang]
  const sourceUnit = unit.trim()
  return units[sourceUnit]?.[lang] ?? sourceUnit
}
