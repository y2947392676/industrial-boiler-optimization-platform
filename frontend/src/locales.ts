export type Locale = 'ru' | 'en' | 'zh'

const en = {
  common: {
    teachingSimulation: 'Simulation',
    live: 'Simulation running',
    paused: 'Simulation paused',
  },
  scene: {
    title: 'Steam generation network',
    subtitle: 'Three boilers · one steam header',
    boiler: 'Boiler',
    selected: 'Selected',
    load: 'Load',
    pressure: 'Header pressure',
    steam: 'Steam output',
    demand: 'Steam demand',
    header: 'COMMON STEAM HEADER',
    feedwater: 'FEEDWATER',
    fuel: 'FUEL SUPPLY',
    running: 'Active',
    standby: 'Standby',
    selectBoiler: 'Select boiler',
    steamFlow: 'Steam flow',
    waterLevel: 'Water level',
    illustrativeAnimation: 'Flame and water level are illustrative animations',
    description: 'Interactive simulation of three boilers connected to a common steam header. Select a boiler to inspect its operating conditions.',
  },
}

export type MessageSchema = typeof en

export const messages: Record<Locale, MessageSchema> = {
  en,
  ru: {
    common: {
      teachingSimulation: 'Симуляция',
      live: 'Симуляция работает',
      paused: 'Симуляция приостановлена',
    },
    scene: {
      title: 'Система пароснабжения',
      subtitle: 'Три котла · общий паровой коллектор',
      boiler: 'Котёл',
      selected: 'Выбран',
      load: 'Нагрузка',
      pressure: 'Давление в коллекторе',
      steam: 'Выработка пара',
      demand: 'Потребность в паре',
      header: 'ОБЩИЙ ПАРОВОЙ КОЛЛЕКТОР',
      feedwater: 'ПИТАТЕЛЬНАЯ ВОДА',
      fuel: 'ПОДАЧА ТОПЛИВА',
      running: 'В работе',
      standby: 'Резерв',
      selectBoiler: 'Выбрать котёл',
      steamFlow: 'Поток пара',
      waterLevel: 'Уровень воды',
      illustrativeAnimation: 'Пламя и уровень воды показаны условно',
      description: 'Интерактивная интерактивная симуляция трёх котлов с общим паровым коллектором. Выберите котёл, чтобы посмотреть параметры его работы.',
    },
  },
  zh: {
    common: {
      teachingSimulation: '交互仿真',
      live: '仿真运行中',
      paused: '仿真已暂停',
    },
    scene: {
      title: '蒸汽生产网络',
      subtitle: '三台锅炉 · 共用蒸汽母管',
      boiler: '锅炉',
      selected: '已选择',
      load: '负荷',
      pressure: '母管压力',
      steam: '蒸汽产量',
      demand: '蒸汽需求',
      header: '共用蒸汽母管',
      feedwater: '给水',
      fuel: '燃料供应',
      running: '运行',
      standby: '备用',
      selectBoiler: '选择锅炉',
      steamFlow: '蒸汽流量',
      waterLevel: '水位',
      illustrativeAnimation: '炉焰和水位为示意动画',
      description: '三台锅炉与共用蒸汽母管的交互式交互仿真。选择锅炉以查看其运行工况。',
    },
  },
}
