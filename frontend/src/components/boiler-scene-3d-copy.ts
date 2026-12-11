export type SceneLocale = 'ru' | 'en' | 'zh'

export const sceneCopy = {
  ru: {
    detail: 'Модель выбранного котла', boiler: 'Котёл', loading: 'Загрузка 3D-модели…',
    unavailable: '3D недоступно', errorHint: 'Вернитесь к 2D-схеме, чтобы продолжить просмотр.',
    fallback: 'Открыть 2D-схему', reset: 'Исходный ракурс', zoomIn: 'Приблизить', zoomOut: 'Отдалить',
    rotateLeft: 'Повернуть влево', rotateRight: 'Повернуть вправо',
    interaction: 'Перетаскивание — вращение · колесо — масштаб',
    keyboard: 'Стрелки: вращение. Плюс и минус: масштаб. Home: исходный ракурс.',
    geometry: 'Условная геометрия · параметры из симуляции', load: 'Нагрузка', supply: 'Пар',
    limited: 'Мощность ограничена', available: 'Доступен', header: 'Общий коллектор',
  },
  en: {
    detail: 'Selected boiler model', boiler: 'Boiler', loading: 'Loading 3D model…',
    unavailable: '3D unavailable', errorHint: 'Return to the 2D process view to continue.',
    fallback: 'Open 2D view', reset: 'Reset view', zoomIn: 'Zoom in', zoomOut: 'Zoom out',
    rotateLeft: 'Rotate left', rotateRight: 'Rotate right',
    interaction: 'Drag to rotate · scroll to zoom',
    keyboard: 'Arrow keys rotate. Plus and minus zoom. Home resets the view.',
    geometry: 'Illustrative geometry · simulation values', load: 'Load', supply: 'Steam',
    limited: 'Capacity limited', available: 'Available', header: 'Shared header',
  },
  zh: {
    detail: '选中锅炉的三维模型', boiler: '锅炉', loading: '正在加载三维模型…',
    unavailable: '三维视图暂不可用', errorHint: '可切回二维工艺图继续查看。',
    fallback: '打开二维工艺图', reset: '重置视角', zoomIn: '放大', zoomOut: '缩小',
    rotateLeft: '向左旋转', rotateRight: '向右旋转',
    interaction: '拖动旋转 · 滚轮缩放',
    keyboard: '方向键旋转，加减键缩放，Home 键重置视角。',
    geometry: '结构示意 · 数值来自仿真', load: '负荷', supply: '产汽',
    limited: '容量受限', available: '可用', header: '公共母管',
  },
} satisfies Record<SceneLocale, Record<string, string>>
