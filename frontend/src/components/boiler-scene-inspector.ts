import type { OperationBoiler } from '../operations'
import type { SceneLocale } from './boiler-scene-3d-copy'
import type { MethodTopic } from './method-copy'

export type ScenePart = 'burner' | 'storage' | 'steam' | 'safety'
export const sceneParts: readonly ScenePart[] = ['burner', 'storage', 'steam', 'safety']

export interface SceneInspectorContext {
  boiler: Partial<OperationBoiler>
  previous: Partial<OperationBoiler> | null
  pressure: number | null
  pressureBounds: [number, number] | null
  pressureUnit: string
  production: number | null
  delivered: number | null
  demand: number | null
  shortfall: number | null
  ventedKg: number | null
}

export interface SceneInspectorMetric {
  key: string
  label: string
  value: number | null
  unit: string
  digits?: number
  signed?: boolean
}

export interface SceneInspectorResult {
  title: string
  description: string
  principle: string
  formula: string
  metrics: SceneInspectorMetric[]
  note: string
  method: MethodTopic
}

export interface SceneInspectorCopy {
  parts: Record<ScenePart, string>
  selectHint: string
  focus: string
  readings: string
  principle: string
  method: string
  minute: string
  paused: string
  playing: string
  unknown: string
  offline: string
  available: string
  limited: string
  eventJump: string
  events: string
  allEvents: string
  previousFrame: string
  nextFrame: string
  previousStep: string
  currentState: string
  stationEvents: string
  eventsUnknown: string
  shortfall: string
  pressureOutside: string
  nominal: string
  scope: string
  hotspot: string
  flowHint: string
}

export const inspectorCopy: Record<SceneLocale, SceneInspectorCopy> = {
  zh: {
    parts: { burner: '燃烧器', storage: '炉体与蓄热', steam: '蒸汽出口', safety: '压力与安全附件' },
    selectHint: '点选模型部件或编号标签，查看作用和当前读数。',
    focus: '聚焦部件', readings: '当前回放读数', principle: '怎样工作', method: '查看完整原理',
    minute: '分钟', paused: '已暂停', playing: '回放中', unknown: '未知', offline: '不可用',
    available: '未降额', limited: '容量受限', eventJump: '定位相关事件', events: '相关事件',
    allEvents: '查看全部事件', previousFrame: '较上一帧', shortfall: '全站供汽缺口',
    nextFrame: '下一帧', previousStep: '上一帧', currentState: '当前帧状态',
    stationEvents: '全站事件 · 点击定位', eventsUnknown: '当前事件记录缺失',
    pressureOutside: '母管压力越界', nominal: '当前无已记录异常',
    scope: '结构示意 · 仿真记录', hotspot: '选择部件',
    flowHint: '燃料供热 → 锅炉蓄热 → 产汽 → 公共母管',
  },
  en: {
    parts: { burner: 'Burner', storage: 'Boiler heat storage', steam: 'Steam outlet', safety: 'Pressure & safety fittings' },
    selectHint: 'Select a model part or tab to see its role and current readings.',
    focus: 'Focus on part', readings: 'Current replay readings', principle: 'How it works', method: 'Open model explanation',
    minute: 'min', paused: 'Paused', playing: 'Playing', unknown: 'Unknown', offline: 'Unavailable',
    available: 'Not derated', limited: 'Capacity limited', eventJump: 'Go to related event', events: 'Related events',
    allEvents: 'View all events', previousFrame: 'Since previous frame', shortfall: 'Plant steam shortfall',
    nextFrame: 'Next frame', previousStep: 'Previous frame', currentState: 'Current frame state',
    stationEvents: 'Plant events · select to seek', eventsUnknown: 'Current event record missing',
    pressureOutside: 'Header pressure outside limits', nominal: 'No event recorded now',
    scope: 'Illustrative geometry · simulation record', hotspot: 'Select part',
    flowHint: 'Fuel heat → stored boiler energy → steam → shared header',
  },
  ru: {
    parts: { burner: 'Горелка', storage: 'Тепло в котле', steam: 'Выход пара', safety: 'Давление и защита' },
    selectHint: 'Выберите узел на модели или вкладку, чтобы увидеть его роль и значения.',
    focus: 'Показать узел', readings: 'Значения в текущем кадре', principle: 'Принцип работы', method: 'Открыть описание модели',
    minute: 'мин', paused: 'Пауза', playing: 'Воспроизведение', unknown: 'Неизвестно', offline: 'Недоступен',
    available: 'Без снижения мощности', limited: 'Мощность ограничена', eventJump: 'К связанному событию', events: 'Связанные события',
    allEvents: 'Все события', previousFrame: 'От предыдущего кадра', shortfall: 'Недопоставка пара станцией',
    nextFrame: 'Следующий кадр', previousStep: 'Предыдущий кадр', currentState: 'Состояние в текущем кадре',
    stationEvents: 'События станции · нажмите для перехода', eventsUnknown: 'Нет записи событий текущего кадра',
    pressureOutside: 'Давление коллектора вне границ', nominal: 'Сейчас событий не зарегистрировано',
    scope: 'Условная геометрия · запись симуляции', hotspot: 'Выбрать узел',
    flowHint: 'Тепло топлива → запас тепла → пар → общий коллектор',
  },
}

interface PartText {
  description: string
  principle: string
  formula: string
  note: string
  labels: string[]
}

const partText: Record<SceneLocale, Record<ScenePart, PartText>> = {
  zh: {
    burner: {
      description: '把燃料转为热量，负荷指令决定供热强度。',
      principle: 'Qᵢₙ 是本步传给锅炉的热量，由燃料流量 F、低位热值 LHV、效率 η 和步长 Δt 计算，已扣除效率损失。',
      formula: 'Qᵢₙ = (F / 3600) × LHV × η × Δt',
      note: 'F：kg/h；LHV：MJ/kg；Δt：秒；Qᵢₙ：MJ。显示模型燃烧指令，未测量火焰、空燃比或燃烧温度。',
      labels: ['本炉燃料', '燃烧负荷指令', '本炉模型效率'],
    },
    storage: {
      description: '炉体储存热量，因此负荷改变后产汽不会立即同步。',
      principle: '输入热量一部分改变储热 E，另一部分供给产汽 mₛ；Δh 为水变成蒸汽所需的比焓增量。',
      formula: 'ΔE = Eₖ − Eₖ₋₁；mₛ × Δh = Qᵢₙ − ΔE',
      note: '储热变化只比较同一锅炉的相邻记录；缺少上一帧时不计算。没有水位或炉壁温度状态。',
      labels: ['本炉储热', '较上一帧储热变化', '本炉产汽'],
    },
    steam: {
      description: '本炉蒸汽进入公共母管，母管再向用户交付蒸汽。',
      principle: '产汽、交付和泄放共同改变母管库存 M，所以全站产汽量不必等于交付量。',
      formula: 'ΔM = m产汽 − m交付 − m泄放',
      note: '本炉产汽与全站交付是不同范围；供汽缺口按全站需求与交付记录显示，没有单炉交付分摊。',
      labels: ['本炉产汽', '全站实际交付', '全站供汽缺口'],
    },
    safety: {
      description: '用公共母管压力检查运行边界，并查看全站模型泄放。',
      principle: '当前过程模型以蒸汽库存 M、固定温度 T 和等效容积 V 计算母管绝对压力 p。',
      formula: 'p [bar(a)] = M × R × T / (V × 10⁵)',
      note: '上下界来自本记录。安全附件仅为结构示意：无单炉压力、阀位或故障诊断；泄放是全站本步质量。',
      labels: ['公共母管压力', '记录压力下界', '记录压力上界', '全站本步泄放'],
    },
  },
  en: {
    burner: {
      description: 'Converts fuel to heat; the firing command sets the heat input.',
      principle: 'Qᵢₙ is heat transferred to the boiler in this step, after efficiency losses. It uses fuel rate F, lower heating value LHV, efficiency η and step duration Δt.',
      formula: 'Qᵢₙ = (F / 3600) × LHV × η × Δt',
      note: 'F: kg/h; LHV: MJ/kg; Δt: seconds; Qᵢₙ: MJ. The firing command is modeled; flame, air–fuel ratio and combustion temperature are not measured.',
      labels: ['Boiler fuel rate', 'Firing command', 'Model efficiency'],
    },
    storage: {
      description: 'Stored heat delays the steam response after a load change.',
      principle: 'Incoming heat changes stored energy E and generates steam mₛ. Δh is the specific enthalpy rise from water to steam.',
      formula: 'ΔE = Eₖ − Eₖ₋₁; mₛ × Δh = Qᵢₙ − ΔE',
      note: 'The change compares adjacent records of the same boiler only; a missing previous frame remains unknown. Water level and wall temperature are not modeled.',
      labels: ['Boiler stored heat', 'Change since previous frame', 'Boiler steam produced'],
    },
    steam: {
      description: 'Steam enters the shared header before being delivered to users.',
      principle: 'Production, delivery and relief change header inventory M, so plant production need not equal delivery.',
      formula: 'ΔM = mproduced − mdelivered − mvented',
      note: 'Boiler production and plant delivery have different scopes. Shortfall uses plant demand and delivery records; delivery is not allocated to individual boilers.',
      labels: ['Boiler steam produced', 'Plant steam delivered', 'Plant steam shortfall'],
    },
    safety: {
      description: 'Check the shared header pressure against recorded limits and inspect plant relief discharge.',
      principle: 'The process model derives absolute header pressure p from steam inventory M, fixed temperature T and effective volume V.',
      formula: 'p [bar(a)] = M × R × T / (V × 10⁵)',
      note: 'Limits come from this record. Fittings are illustrative: no individual boiler pressure, valve position or fault diagnosis. Discharge is plant mass for this step.',
      labels: ['Shared header pressure', 'Recorded lower limit', 'Recorded upper limit', 'Plant discharge this step'],
    },
  },
  ru: {
    burner: {
      description: 'Превращает топливо в тепло; команда нагрузки задаёт тепловую мощность.',
      principle: 'Qᵢₙ — тепло, переданное котлу за шаг, с учётом потерь через КПД. Расчёт использует расход F, низшую теплоту сгорания LHV, КПД η и длительность шага Δt.',
      formula: 'Qᵢₙ = (F / 3600) × LHV × η × Δt',
      note: 'F: kg/h; LHV: MJ/kg; Δt: секунды; Qᵢₙ: MJ. Команда задана моделью; пламя, соотношение воздуха и топлива и температура горения не измеряются.',
      labels: ['Топливо котла', 'Команда нагрузки', 'КПД модели'],
    },
    storage: {
      description: 'Запас тепла задерживает отклик выработки пара на изменение нагрузки.',
      principle: 'Подведённое тепло изменяет запас энергии E и образует пар mₛ. Δh — прирост удельной энтальпии от воды к пару.',
      formula: 'ΔE = Eₖ − Eₖ₋₁; mₛ × Δh = Qᵢₙ − ΔE',
      note: 'Изменение считается только между соседними записями одного котла; без предыдущего кадра оно неизвестно. Уровень воды и температура стенки не моделируются.',
      labels: ['Запас тепла котла', 'Изменение за кадр', 'Выработка пара котлом'],
    },
    steam: {
      description: 'Пар котла поступает в общий коллектор, затем — потребителям.',
      principle: 'Выработка, поставка и сброс меняют запас пара M в коллекторе. Поэтому выработка станции может отличаться от поставки.',
      formula: 'ΔM = mвыработка − mпоставка − mсброс',
      note: 'Выработка относится к котлу, поставка и недопоставка — ко всей станции. Поставка по отдельным котлам не распределяется.',
      labels: ['Выработка пара котлом', 'Поставка всей станции', 'Недопоставка станции'],
    },
    safety: {
      description: 'Сравните давление общего коллектора с границами записи и проверьте модельный сброс станции.',
      principle: 'Модель вычисляет абсолютное давление p по запасу пара M, постоянной температуре T и эффективному объёму V.',
      formula: 'p [bar(a)] = M × R × T / (V × 10⁵)',
      note: 'Границы взяты из записи. Арматура показана условно: нет давления отдельного котла, положения клапана или диагностики отказов. Сброс — масса по станции за шаг.',
      labels: ['Давление коллектора', 'Нижняя граница записи', 'Верхняя граница записи', 'Сброс станции за шаг'],
    },
  },
}

const finite = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null
const percent = (value: unknown): number | null => {
  const numeric = finite(value)
  return numeric === null ? null : finite(numeric * 100)
}

/** Read-only presentation of recorded simulation values; never a sensor or controller. */
export function buildSceneInspector(part: ScenePart, context: SceneInspectorContext, locale: SceneLocale): SceneInspectorResult {
  const text = partText[locale][part]
  const boiler = context.boiler
  const metric = (key: string, index: number, value: unknown, unit: string, digits = 1, signed = false): SceneInspectorMetric => ({
    key, label: text.labels[index]!, value: finite(value), unit, digits, signed,
  })
  let metrics: SceneInspectorMetric[]
  if (part === 'burner') {
    metrics = [
      metric('fuel', 0, boiler.fuel, 'kg/h'),
      metric('load', 1, percent(boiler.load), '%'),
      metric('efficiency', 2, percent(boiler.efficiency), '%'),
    ]
  } else if (part === 'storage') {
    const current = finite(boiler.stored_heat_mj)
    const previous = typeof boiler.id === 'string' && boiler.id.trim() && context.previous?.id === boiler.id
      ? finite(context.previous.stored_heat_mj) : null
    const change = current !== null && previous !== null ? finite(current - previous) : null
    metrics = [
      metric('stored_heat_mj', 0, current, 'MJ'),
      metric('stored_heat_change_mj', 1, change, 'MJ', 1, true),
      metric('steam', 2, boiler.steam, 't/h'),
    ]
  } else if (part === 'steam') {
    metrics = [
      metric('steam', 0, boiler.steam, 't/h'),
      metric('delivered', 1, context.delivered, 't/h'),
      metric('shortfall', 2, context.shortfall, 't/h', 2),
    ]
  } else {
    const low = finite(context.pressureBounds?.[0]), high = finite(context.pressureBounds?.[1])
    const validBounds = low !== null && high !== null && low < high
    metrics = [
      metric('pressure', 0, context.pressure, context.pressureUnit, 2),
      metric('pressure_low', 1, validBounds ? low : null, context.pressureUnit, 2),
      metric('pressure_high', 2, validBounds ? high : null, context.pressureUnit, 2),
      metric('vented_kg', 3, context.ventedKg, 'kg', 3),
    ]
  }
  return {
    title: inspectorCopy[locale].parts[part], description: text.description,
    principle: text.principle, formula: text.formula, metrics, note: text.note, method: 'plant',
  }
}
