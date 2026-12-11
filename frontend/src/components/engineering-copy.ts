export type EngineeringLocale = 'zh' | 'en' | 'ru'

export interface EngineeringValidationReport {
  schema_version: 'engineering-validation-v1'
  status: 'ready' | 'partial' | 'failed' | 'missing' | 'stale'
  source_hashes_valid: boolean
  generated_at?: string
  default_unchanged?: boolean
  boundary?: {
    current_model?: string
    experimental_model?: string
    thermal_model?: string
    data_kind?: string
    field_validation?: boolean
  }
  checks?: Array<{
    id: string
    status: 'passed' | 'failed' | 'not_run'
    observed?: number | string | null
    limit?: number | string | null
    unit?: string
    note?: string
  }>
  comparisons?: Array<{
    case_id?: string
    scenario: string
    demand_scale?: number
    sensor_profile?: 'nominal' | 'degraded'
    seed?: number
    horizon?: number
    state_mode: 'truth' | 'estimated'
    controller: 'pi' | 'mpc_single' | 'mpc_three'
    status: 'completed' | 'failed'
    metrics?: Partial<Record<EngineeringMetric, number | null>>
    note?: string
  }>
  limitations?: string[]
  provenance?: {
    report_sha256?: { thermal: string | null; control: string | null }
    model_version?: string
    source_files?: Record<string, string>
  }
}

export type EngineeringMetric =
  | 'fuel_kg' | 'delivered_t' | 'unserved_t'
  | 'pressure_min_bar' | 'pressure_max_bar' | 'pressure_violations'
  | 'final_header_mass_kg' | 'final_stored_energy_mj' | 'stored_energy_change_mj'
  | 'pressure_estimate_mae_bar' | 'boiler_1_energy_mae_mj' | 'boiler_2_energy_mae_mj' | 'boiler_3_energy_mae_mj'
  | 'computation_ms' | 'solve_p95_ms' | 'fallback_steps' | 'solver_failure_steps' | 'sensor_stale_steps'

const en = {
  heading: 'Engineering validation',
  introduction: 'Inspect the physical checks and controller experiments behind the next model revision.',
  synthetic: 'Synthetic experiments',
  defaultUnchanged: 'The default replay model is unchanged.',
  advancedBoundary: 'These experiments use assumed equipment and sensor parameters. They have not been calibrated against a target factory.',
  controllerMode: 'Controller experiment',
  standardController: 'Current controller',
  measuredSequence: 'Measured states · three-block MPC',
  sensorProfile: 'Sensor profile',
  nominalSensor: 'Nominal simulated sensors',
  degradedSensor: 'Noise, delay and missing samples',
  settingsHint: 'Changes take effect on the next run.', measurementScope: 'Charts show the true simulation state. The controller uses estimates from timestamped measurements.',
  observedPressure: 'Estimated pressure before control', controlSample: 'Time used for control', sensorAge: 'Oldest valid measurement', fallbackCount: 'Steps holding inputs due to stale measurements', fresh: 'Fresh', noData: 'No data',
  relative: 'relative', count: 'count',
  reportStatus: 'Report status',
  ready: 'Report available', partial: 'Partial results', failed: 'Run failed', missing: 'No report available', stale: 'Evidence needs regeneration',
  unavailableNote: 'No verified numerical results are displayed. Generate the local engineering report to populate this view.',
  staleNote: 'The report format or source fingerprints do not match. Re-run validation before interpreting these results.',
  partialNote: 'Only completed checks and experiments are shown. Missing or failed results are left blank.',
  modelScope: 'Two separate experiments', currentModel: 'Current replay model', experimentModel: 'Controller comparison model', thermalModel: 'Isolated thermal model',
  boundaryNote: 'Controller comparisons use the current process model. The non-isothermal header is a separate physical prototype and does not supply these controller results.',
  thermalHeading: 'Steam properties & conservation',
  thermalHint: 'Property consistency, balance residuals and numerical step checks for the isolated header. Passing these checks is not field validation.',
  check: 'Check', result: 'Result', observed: 'Observed', acceptance: 'Acceptance criterion',
  passed: 'Passed', checkFailed: 'Not passed', not_run: 'Not run', completed: 'Completed',
  checkDetails: 'Check definitions and original notes', noChecks: 'No thermal checks were recorded.',
  controlHeading: 'Controllers under the same conditions',
  controlHint: 'Compare delivery, pressure and final stored energy together with fuel. These experiments do not establish a fuel-saving claim.',
  scenario: 'Scenario', demandScale: 'Demand multiplier', seed: 'Random seed', horizon: 'Run length', minute: 'min', stateMode: 'Controller state input', truth: 'True simulation states', estimated: 'Estimated from measurements',
  truthHint: 'Simulation states are directly available to the controller. This is an information-rich reference condition.',
  estimatedHint: 'The controller uses estimated states. Simulation truth is reserved for evaluating estimation errors.',
  noComparisons: 'No controller comparisons were recorded.',
  service: 'Delivery & fuel', inventory: 'Inventory & estimation', execution: 'Solver & measurements',
  metric: 'Metric', pi: 'PI reference', mpc_single: 'Single-block MPC', mpc_three: 'Three-block MPC',
  missingValue: 'Not recorded', groupNote: 'Only rows from this scenario and state-input group are compared. A dash means the metric was not recorded or the run did not complete.',
  energyNote: 'Stored energy refers to the energy inventory defined by the controller experiment, including the current model’s boiler storage. It is not the internal energy of the new header prototype.',
  estimatorNote: 'Estimation-error aggregation, sensor assumptions and timing definitions are recorded in the source report.',
  provenance: 'Sources & experiment conditions', generated: 'Generated', sourceFiles: 'Local evidence files', reportHash: 'Report SHA256', modelVersion: 'Model version', notes: 'Original report notes',
  checks: {
    official_saturation_temperature: 'Official saturation-temperature example',
    property_round_trip: 'Pressure / temperature round trip',
    closed_adiabatic: 'Closed, adiabatic state preservation',
    closed_heat_balance: 'Closed-system energy balance',
    adiabatic_blowdown_entropy: 'Specific entropy during adiabatic discharge',
    flow_mass_balance: 'Flowing-system mass balance',
    flow_energy_balance: 'Flowing-system energy balance',
    step_convergence_pressure: 'Pressure sensitivity to time step',
    step_convergence_delivery: 'Delivery sensitivity to time step',
    invalid_states_rejected: 'Invalid-state rejection',
    finite_flow_constraints: 'Finite relief-flow constraint',
  },
  metrics: {
    fuel_kg: 'Fuel consumed', delivered_t: 'Steam delivered', unserved_t: 'Unserved steam',
    pressure_min_bar: 'Minimum absolute pressure', pressure_max_bar: 'Maximum absolute pressure', pressure_violations: 'Pressure violations',
    final_header_mass_kg: 'Final header mass', final_stored_energy_mj: 'Final stored energy', stored_energy_change_mj: 'Stored energy change',
    pressure_estimate_mae_bar: 'Pressure estimate MAE', boiler_1_energy_mae_mj: 'B-01 stored-heat estimate MAE', boiler_2_energy_mae_mj: 'B-02 stored-heat estimate MAE', boiler_3_energy_mae_mj: 'B-03 stored-heat estimate MAE',
    computation_ms: 'Total computation time', solve_p95_ms: 'Solver time · 95th percentile', fallback_steps: 'Fallback steps', solver_failure_steps: 'Solver failures', sensor_stale_steps: 'Steps with stale readings',
  },
  scenarios: { steady: 'Steady demand', surge: 'Demand surge', derating: 'Boiler derating', overload: 'Overload' },
}

type Copy = { [K in keyof typeof en]: typeof en[K] extends string ? string : { [P in keyof typeof en[K]]: string } }

const zh: Copy = {
  heading: '工程验证', introduction: '查看下一轮模型改进所依据的物理检查与控制对照实验。',
  synthetic: '合成实验', defaultUnchanged: '当前默认回放模型保持不变。',
  advancedBoundary: '实验采用假设的设备和传感器参数，尚未用目标工厂数据标定。',
  controllerMode: '控制实验模式', standardController: '现有控制器', measuredSequence: '测量状态 · 三段 MPC',
  sensorProfile: '传感器配置', nominalSensor: '标称模拟传感器', degradedSensor: '噪声、延迟与丢样',
  settingsHint: '修改仅在下次运行生效。', measurementScope: '图上工况为仿真真值，控制器使用带时间戳测量的估计状态。',
  observedPressure: '控制前估计压力', controlSample: '控制采用的时刻', sensorAge: '最旧有效测量', fallbackCount: '测量过期保持步数', fresh: '有效且及时', noData: '暂无数据',
  relative: '相对值', count: '项',
  reportStatus: '报告状态', ready: '报告可用', partial: '部分结果', failed: '运行失败', missing: '暂无验证报告', stale: '需要重新生成依据',
  unavailableNote: '未展示未经核验的数值。运行本地工程验证后，这里会显示对应结果。',
  staleNote: '报告格式或来源指纹不匹配，重新运行验证后才能解读这些结果。',
  partialNote: '仅展示已完成的检查和实验；缺失或失败的结果保留为空。',
  modelScope: '两个独立实验', currentModel: '当前回放模型', experimentModel: '控制对照使用的模型', thermalModel: '隔离热力模型',
  boundaryNote: '控制对照仍使用现有过程模型。非等温母管是独立物理原型，并未用于这里的控制结果。',
  thermalHeading: '蒸汽物性与守恒', thermalHint: '针对隔离母管检查物性一致性、守恒残差和计算步长；通过这些检查不代表完成现场验证。',
  check: '检查项', result: '结果', observed: '观测值', acceptance: '验收条件', passed: '通过', checkFailed: '未通过', not_run: '未运行', completed: '已完成',
  checkDetails: '检查定义与原始说明', noChecks: '尚未记录热力检查。',
  controlHeading: '同条件控制器对照', controlHint: '燃料需要结合交付、压力与末态储能一起比较。这些实验尚不能证明节能效果。',
  scenario: '实验场景', demandScale: '需求倍率', seed: '随机种子', horizon: '运行时长', minute: '分钟', stateMode: '控制器状态输入', truth: '仿真真状态', estimated: '测量估计状态',
  truthHint: '控制器直接获得仿真状态，用于信息充分条件下的参考对照。',
  estimatedHint: '控制器使用估计状态，仿真真值仅用于评估估计误差。',
  noComparisons: '尚未记录控制器对照。', service: '交付与消耗', inventory: '库存与估计', execution: '求解与测量',
  metric: '指标', pi: 'PI 基线', mpc_single: '单块 MPC', mpc_three: '三段 MPC', missingValue: '未记录',
  groupNote: '只对比本场景、同一状态输入组的实验。横线表示未记录该指标或实验未完成。',
  energyNote: '储能遵循控制实验的库存定义，包含现有模型的锅炉储热；不等同于新母管原型的内能。',
  estimatorNote: '估计误差的聚合方式、传感器假设与耗时口径记录在源报告中。',
  provenance: '来源与实验条件', generated: '生成时间', sourceFiles: '本地依据文件', reportHash: '报告 SHA256', modelVersion: '模型版本', notes: '报告原文说明',
  checks: {
    official_saturation_temperature: '官方饱和温度示例', property_round_trip: '压力 / 温度往返反算',
    closed_adiabatic: '封闭绝热状态保持', closed_heat_balance: '封闭系统能量守恒',
    adiabatic_blowdown_entropy: '绝热泄放比熵保持',
    flow_mass_balance: '流动系统质量守恒', flow_energy_balance: '流动系统能量守恒',
    step_convergence_pressure: '压力对步长的敏感性', step_convergence_delivery: '交付量对步长的敏感性', invalid_states_rejected: '无效状态拒绝',
    finite_flow_constraints: '有限泄放流量约束',
  },
  metrics: {
    fuel_kg: '累计燃料', delivered_t: '累计交付蒸汽', unserved_t: '累计缺供蒸汽',
    pressure_min_bar: '最低绝对压力', pressure_max_bar: '最高绝对压力', pressure_violations: '压力越界次数',
    final_header_mass_kg: '末态母管质量', final_stored_energy_mj: '末态储能', stored_energy_change_mj: '储能变化',
    pressure_estimate_mae_bar: '压力估计 MAE', boiler_1_energy_mae_mj: 'B-01 储热估计 MAE', boiler_2_energy_mae_mj: 'B-02 储热估计 MAE', boiler_3_energy_mae_mj: 'B-03 储热估计 MAE',
    computation_ms: '累计计算耗时', solve_p95_ms: '求解耗时 · 95 分位', fallback_steps: '回退步数', solver_failure_steps: '求解失败步数', sensor_stale_steps: '读数过期步数',
  },
  scenarios: { steady: '平稳需求', surge: '需求突增', derating: '锅炉降额', overload: '过载需求' },
}

const ru: Copy = {
  heading: 'Инженерная проверка', introduction: 'Физические проверки и сравнение регуляторов для следующего этапа развития модели.',
  synthetic: 'Синтетические эксперименты', defaultUnchanged: 'Модель воспроизведения по умолчанию не изменена.',
  advancedBoundary: 'Параметры оборудования и датчиков заданы для эксперимента. Калибровка по данным целевого предприятия ещё не выполнена.',
  controllerMode: 'Режим эксперимента', standardController: 'Текущий регулятор', measuredSequence: 'Оценка состояния · MPC с тремя блоками',
  sensorProfile: 'Профиль датчиков', nominalSensor: 'Номинальные модельные датчики', degradedSensor: 'Шум, задержка и пропуски',
  settingsHint: 'Изменения действуют со следующего запуска.', measurementScope: 'Графики показывают истинное состояние модели. Регулятор использует оценки по измерениям с отметками времени.',
  observedPressure: 'Оценка давления перед управлением', controlSample: 'Момент, использованный для управления', sensorAge: 'Самое старое действительное измерение', fallbackCount: 'Шаги удержания при устаревших измерениях', fresh: 'Актуально', noData: 'Нет данных',
  relative: 'отн.', count: 'случаев',
  reportStatus: 'Статус отчёта', ready: 'Отчёт доступен', partial: 'Частичные результаты', failed: 'Ошибка расчёта', missing: 'Отчёт отсутствует', stale: 'Нужен новый расчёт',
  unavailableNote: 'Непроверенные численные результаты не отображаются. Запустите локальную инженерную проверку для формирования отчёта.',
  staleNote: 'Формат отчёта или контрольные суммы исходных файлов не совпадают. Повторите проверку перед интерпретацией результатов.',
  partialNote: 'Показаны только завершённые проверки и эксперименты. Отсутствующие и ошибочные результаты оставлены пустыми.',
  modelScope: 'Два отдельных эксперимента', currentModel: 'Текущая модель', experimentModel: 'Модель для сравнения регуляторов', thermalModel: 'Отдельная тепловая модель',
  boundaryNote: 'Регуляторы сравниваются на текущей модели процесса. Неизотермический коллектор — отдельный физический прототип, он не используется в этих результатах управления.',
  thermalHeading: 'Свойства пара и балансы', thermalHint: 'Согласованность свойств, невязки балансов и чувствительность к шагу для отдельной модели коллектора. Эти проверки не заменяют испытания на предприятии.',
  check: 'Проверка', result: 'Результат', observed: 'Получено', acceptance: 'Критерий', passed: 'Пройдено', checkFailed: 'Не пройдено', not_run: 'Не выполнено', completed: 'Завершено',
  checkDetails: 'Определения проверок и исходные примечания', noChecks: 'Тепловые проверки не записаны.',
  controlHeading: 'Регуляторы в одинаковых условиях', controlHint: 'Расход топлива следует оценивать вместе с поставкой пара, давлением и конечным запасом энергии. Экономия топлива этими экспериментами не доказана.',
  scenario: 'Сценарий', demandScale: 'Множитель потребности', seed: 'Случайное зерно', horizon: 'Длительность', minute: 'мин', stateMode: 'Состояние для регулятора', truth: 'Истинное состояние модели', estimated: 'Оценка по измерениям',
  truthHint: 'Регулятор напрямую получает состояние модели. Это эталонное сравнение при полной доступности информации.',
  estimatedHint: 'Регулятор использует оценку состояния. Истинное состояние служит только для оценки ошибки.',
  noComparisons: 'Сравнения регуляторов не записаны.', service: 'Поставка и топливо', inventory: 'Запасы и оценка', execution: 'Решатель и измерения',
  metric: 'Показатель', pi: 'PI · базовый', mpc_single: 'MPC · один блок', mpc_three: 'MPC · три блока', missingValue: 'Не записано',
  groupNote: 'Сравниваются только эксперименты одного сценария и одного источника состояния. Прочерк означает отсутствие показателя или незавершённый расчёт.',
  energyNote: 'Запас энергии определён в эксперименте управления и включает накопленное тепло котлов текущей модели. Это не внутренняя энергия нового прототипа коллектора.',
  estimatorNote: 'Способ усреднения ошибок, параметры датчиков и определения времени указаны в исходном отчёте.',
  provenance: 'Источники и условия', generated: 'Сформирован', sourceFiles: 'Локальные файлы результатов', reportHash: 'SHA256 отчёта', modelVersion: 'Версия модели', notes: 'Исходные примечания отчёта',
  checks: {
    official_saturation_temperature: 'Пример температуры насыщения', property_round_trip: 'Обратный расчёт давления / температуры',
    closed_adiabatic: 'Сохранение замкнутого адиабатического состояния', closed_heat_balance: 'Баланс энергии замкнутой системы',
    adiabatic_blowdown_entropy: 'Удельная энтропия при адиабатическом выпуске',
    flow_mass_balance: 'Баланс массы проточной системы', flow_energy_balance: 'Баланс энергии проточной системы',
    step_convergence_pressure: 'Чувствительность давления к шагу', step_convergence_delivery: 'Чувствительность поставки к шагу', invalid_states_rejected: 'Отклонение некорректных состояний',
    finite_flow_constraints: 'Ограничение расхода сброса',
  },
  metrics: {
    fuel_kg: 'Расход топлива', delivered_t: 'Поставленный пар', unserved_t: 'Дефицит пара',
    pressure_min_bar: 'Минимальное абсолютное давление', pressure_max_bar: 'Максимальное абсолютное давление', pressure_violations: 'Выходы давления за границы',
    final_header_mass_kg: 'Конечная масса в коллекторе', final_stored_energy_mj: 'Конечный запас энергии', stored_energy_change_mj: 'Изменение запаса энергии',
    pressure_estimate_mae_bar: 'MAE оценки давления', boiler_1_energy_mae_mj: 'B-01 · MAE оценки запаса тепла', boiler_2_energy_mae_mj: 'B-02 · MAE оценки запаса тепла', boiler_3_energy_mae_mj: 'B-03 · MAE оценки запаса тепла',
    computation_ms: 'Общее время расчёта', solve_p95_ms: 'Время решения · 95-й процентиль', fallback_steps: 'Шаги резервного режима', solver_failure_steps: 'Сбои решателя', sensor_stale_steps: 'Шаги с устаревшими показаниями',
  },
  scenarios: { steady: 'Плавная нагрузка', surge: 'Рост потребности', derating: 'Снижение мощности', overload: 'Перегрузка' },
}

export const engineeringCopy: Record<EngineeringLocale, Copy> = { en, zh, ru }
